"""Turn a forecast run, stock, open orders and supplier terms into a purchase plan."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.domain.allocation import AllocationResult, Candidate, exact_allocate, greedy_allocate
from app.domain.forecasting import ForecastResult
from app.domain.inventory import Inbound, SupplierTerms, first_shortage_date, project_inventory, settle_reservations, whole_units
from app.domain.planning import STALE_AFTER_DAYS, TOO_LATE, PlanItem, PlanLine, plan_item
from app.models import (
    BacktestFold, DemandObservation, ForecastPoint, ForecastRun, ImportBatch, ImportBatchStatus, InventoryPolicy, InventorySnapshot, Location,
    ModelSelection, PoLine, PurchaseOrder, RecommendationLine, RecommendationRun, Scenario, Sku, Supplier, SupplierItem, Tenant,
)
from app.packs import get_pack

Key = tuple[int, int]  # sku_id, location_id
MAX_ORDER_QTY, MAX_LINE_COST = 2_147_483_647, Decimal("9999999999.9999")
Planned = tuple[Key, PlanLine, dict[str, Any]]


class PlanRefused(Exception):
    """The plan cannot be made from this data. The message is shown to the user."""


def data_revision(db: Session, tenant_id: int) -> int:
    """How many imports were committed. A plan made at a lower number is out of date.

    The newest batch id would not do: an upload can wait while later ones are committed.
    """
    return db.scalar(select(func.count()).select_from(ImportBatch).where(
        ImportBatch.tenant_id == tenant_id, ImportBatch.status == ImportBatchStatus.committed)) or 0


def default_planning_date(db: Session, tenant_id: int, cutoff: date) -> date:
    """The first day the forecast covers, or the day of a newer stock snapshot."""
    newest = db.scalar(select(func.max(InventorySnapshot.as_of)).where(InventorySnapshot.tenant_id == tenant_id))
    first = cutoff + timedelta(days=1)
    return max(first, newest.astimezone(UTC).date()) if newest else first


def latest_snapshots(
    db: Session, tenant_id: int, on: date, *, sku_id: int | None = None, location_id: int | None = None,
) -> dict[Key, InventorySnapshot]:
    end = datetime.combine(on, time.min, UTC) + timedelta(days=1)
    query = select(InventorySnapshot).ext(distinct_on(InventorySnapshot.sku_id, InventorySnapshot.location_id)).where(
        InventorySnapshot.tenant_id == tenant_id, InventorySnapshot.as_of < end)
    if sku_id is not None:
        query = query.where(InventorySnapshot.sku_id == sku_id)
    if location_id is not None:
        query = query.where(InventorySnapshot.location_id == location_id)
    rows = db.scalars(query.order_by(InventorySnapshot.sku_id, InventorySnapshot.location_id, InventorySnapshot.as_of.desc()))
    return {(s.sku_id, s.location_id): s for s in rows}


def _inbound(
    db: Session, tenant_id: int, planning_date: date, delay: int, *, sku_id: int | None = None, location_id: int | None = None,
) -> dict[Key, list[Inbound]]:
    """Open orders. A delay moves the ones still expected; an overdue one stays overdue instead of gaining a date."""
    query = select(PoLine).join(PurchaseOrder, PurchaseOrder.id == PoLine.po_id).where(
        PurchaseOrder.tenant_id == tenant_id, PoLine.status == "open", PoLine.qty_open > 0)
    if sku_id is not None:
        query = query.where(PoLine.sku_id == sku_id)
    if location_id is not None:
        query = query.where(PoLine.location_id == location_id)
    found: dict[Key, list[Inbound]] = defaultdict(list)
    for line in db.scalars(query.order_by(PoLine.expected_arrival, PoLine.id)):
        arrival = line.expected_arrival
        if arrival >= planning_date:
            arrival += timedelta(days=delay)
        found[line.sku_id, line.location_id].append(Inbound(line.qty_open, arrival))
    return found


def preferred_suppliers(db: Session, tenant_id: int) -> dict[int, tuple[SupplierItem, str]]:
    """One supplier per SKU: the cheapest, then the fastest. Orders are not split between suppliers.

    A price in the currency of the workspace always comes first: amounts in different currencies cannot be compared.
    """
    home = select(Tenant.currency).where(Tenant.id == tenant_id).scalar_subquery()
    chosen: dict[int, tuple[SupplierItem, str]] = {}
    for item, code in db.execute(
        select(SupplierItem, Supplier.code).join(Supplier, Supplier.id == SupplierItem.supplier_id)
        .where(SupplierItem.tenant_id == tenant_id)
        .order_by(SupplierItem.sku_id, SupplierItem.currency != home, SupplierItem.unit_cost, SupplierItem.lead_time_days, Supplier.code)
    ):
        chosen.setdefault(item.sku_id, (item, code))
    return chosen


class Policies:
    """Review interval and buffer. The most specific saved policy wins; the industry pack is the fallback."""

    def __init__(self, db: Session, tenant: Tenant) -> None:
        rows = db.scalars(select(InventoryPolicy).where(InventoryPolicy.tenant_id == tenant.id))
        self.saved = {(p.sku_id, p.location_id): (p.review_interval_days, float(p.service_buffer_days)) for p in rows}
        pack = get_pack(tenant.industry_pack)
        self.fallback = (pack.review_interval_days, float(pack.service_buffer_days))

    def get(self, sku_id: int, location_id: int) -> tuple[int, float]:
        for scope in ((sku_id, location_id), (sku_id, None), (None, location_id), (None, None)):
            if scope in self.saved:
                return self.saved[scope]
        return self.fallback


def _withheld(sku_code: str, location_code: str, reason: str, flag: str) -> PlanLine:
    return PlanLine(sku_code=sku_code, location_code=location_code, status="withheld", order_qty=0, cost=None, currency=None,
                    position=None, target_stock=None, expected_shortage_date=None, days_of_cover=None, confidence="low",
                    reasons=[reason], flags=[flag])


def _too_large(line: PlanLine) -> bool:
    """More than the database columns hold. Only a typing error in the sales or the price leads here."""
    return line.order_qty > MAX_ORDER_QTY or (line.cost or 0) > MAX_LINE_COST


def _need(line: PlanLine) -> int:
    """Units short of the target before pack size and MOQ."""
    if line.target_stock is None or line.position is None:
        return 0
    return max(0, whole_units(line.target_stock) - line.position)


def _sold_since_count(db: Session, tenant_id: int, run_id: int, stock: dict[Key, InventorySnapshot], planning_date: date, uplift: Decimal) -> dict[Key, Decimal]:
    """Units sold after each stock count and before the planning date: recorded sales where there are any, else the forecast.

    The count is taken as the end of its day, as the first forecast day follows the last day of sales.
    """
    counted = {key: s.as_of.astimezone(UTC).date() for key, s in stock.items()}
    first = planning_date - timedelta(days=STALE_AFTER_DAYS)  # an older count is refused anyway
    days: dict[Key, dict[date, Decimal]] = defaultdict(dict)
    d = DemandObservation
    for sku_id, location_id, day, value in db.execute(
        select(ForecastPoint.sku_id, ForecastPoint.location_id, ForecastPoint.date, ForecastPoint.p50)
        .where(ForecastPoint.run_id == run_id, ForecastPoint.date.between(first, planning_date - timedelta(days=1)))):
        days[sku_id, location_id][day] = value * uplift
    for sku_id, location_id, day, quantity in db.execute(
        select(d.sku_id, d.location_id, d.date, d.quantity).where(d.tenant_id == tenant_id, d.date.between(first, planning_date - timedelta(days=1)))):
        days[sku_id, location_id][day] = Decimal(quantity)
    return {key: sum((v for day, v in days[key].items() if day > on), Decimal(0)) for key, on in counted.items() if key in days}


def _usable(snapshot: InventorySnapshot, sold: Decimal) -> tuple[int, int]:
    """Units on the shelf on the planning date before reservations, and how many were taken off for sales since the count."""
    shelf = max(0, snapshot.on_hand - snapshot.unusable)
    gone = min(whole_units(sold), max(0, shelf - snapshot.reserved))  # more than was free cannot have been sold
    return shelf - gone, gone


def _limit_to_capacity(line: PlanLine, item: SupplierItem) -> PlanLine:
    if line.status != "order" or item.capacity_qty is None or line.order_qty <= item.capacity_qty:
        return line
    qty = item.capacity_qty // item.pack_qty * item.pack_qty
    qty = qty if qty >= max(item.moq, 1) else 0
    reason = f"The supplier can deliver {item.capacity_qty} units per order, so {line.order_qty} was reduced to {qty}."
    return replace(line, order_qty=qty, cost=item.unit_cost * qty if qty else None, currency=item.currency if qty else None,
                   status="order" if qty else "no_order", reasons=[*line.reasons, reason], flags=[*line.flags, "capacity_limited"])


LONG_COVER_DAYS = 180  # the same limit as "more stock than needed" on the stock health page


def _warn_of_large_minimum(line: PlanLine, need: int, daily: float) -> PlanLine:
    """Point out an order that only the supplier's minimum or pack size makes this large. The quantity stays: a person decides."""
    left = (line.position or 0) + line.order_qty
    if line.status != "order" or line.order_qty <= need or left <= daily * LONG_COVER_DAYS:
        return line
    lasts = f"the stock would then last about {left / daily:,.0f} days" if daily else "no further sales are expected"
    reason = (f"Only {need} units are needed. The supplier's minimum or pack size makes it {line.order_qty}, and {lasts}. "
              "Check whether this order is worth it, or set it to 0.")
    return replace(line, reasons=[*line.reasons, reason], flags=[*line.flags, "large_minimum"])


def _listed(items: list[str]) -> str:
    return " and ".join([", ".join(items[:-1]), items[-1]] if len(items) > 1 else items)


Move = tuple[int, int, int]  # location it leaves, location it goes to, units


def _spare_stock_moves(planned: list[Planned], free: dict[Key, int], skip: Collection[Key] = ()) -> dict[int, list[Move]]:
    """For each SKU, moves from locations that hold more than their own target to locations that are short.

    Goods on their way do not count as spare. The line that runs short first is served first, and no unit is used twice.
    """
    spare: dict[int, dict[int, int]] = defaultdict(dict)
    for (sku_id, location_id), line, _ in planned:
        if line.target_stock is not None and (extra := free.get((sku_id, location_id), 0) - whole_units(line.target_stock)) > 0:
            spare[sku_id][location_id] = extra
    moves: dict[int, list[Move]] = defaultdict(list)
    for (sku_id, location_id), _, detail in sorted(
            planned, key=lambda x: (x[1].expected_shortage_date or date.max, -x[2]["need_units"], x[0])):
        need = 0 if (sku_id, location_id) in skip else detail["need_units"]
        for place, extra in sorted(spare[sku_id].items(), key=lambda x: (-x[1], x[0])):
            if need > 0 and extra > 0 and place != location_id:
                moved = min(need, extra)
                spare[sku_id][place] -= moved
                need -= moved
                moves[sku_id].append((place, location_id, moved))
    return moves


def _point_to_spare_stock(planned: list[Planned], free: dict[Key, int], locations: dict[int, Location]) -> list[Planned]:
    """Name other locations with spare stock. Only a hint: no order changes."""
    moves = _spare_stock_moves(planned, free)
    result = []
    for key, line, detail in planned:
        found = [(source, units) for source, target, units in moves[key[0]] if target == key[1]]
        if found:
            covers = "all" if sum(units for _, units in found) == detail["need_units"] else "part"
            text = _listed([f"{units} from {locations[source].code}" for source, units in found])
            line = replace(line, flags=[*line.flags, "stock_elsewhere"], reasons=[
                *line.reasons, f"Other locations hold more than they need themselves. Moving {text} would cover {covers} of this need. "
                               "To plan such moves, fill in \"Days to move stock\" in a new plan."])
        result.append((key, line, detail))
    return result


def _plan_moves(planned: list[Planned], free: dict[Key, int], locations: dict[int, Location], arrival: date,
                line_for: Callable[..., tuple[PlanLine, dict[str, Any]]]) -> list[Planned]:
    """Plan the moves and calculate both ends again.

    A location that a move would not help is left out, and its share is offered to the next one that is short.
    """
    result = {key: (line, detail) for key, line, detail in planned}
    for sku_id in _spare_stock_moves(planned, free):  # one product at a time: a refused move concerns no other product
        own = [x for x in planned if x[0][0] == sku_id]
        no_use: set[Key] = set()
        while True:
            tried, dropped = _try_moves(own, _spare_stock_moves(own, free, no_use), locations, arrival, line_for)
            if not dropped:
                break
            no_use |= dropped
        result.update({key: (line, detail) for key, line, detail in tried})
    return [(key, *result[key]) for key, _, _ in planned]


def _try_moves(planned: list[Planned], wanted: dict[int, list[Move]], locations: dict[int, Location], arrival: date,
               line_for: Callable[..., tuple[PlanLine, dict[str, Any]]]) -> tuple[list[Planned], set[Key]]:
    """The plan with these moves, and the locations whose order they would not make smaller. Those keep their line."""
    dropped: set[Key] = set()
    result = {key: (line, detail) for key, line, detail in planned}
    leaving: dict[Key, list[tuple[int, int]]] = defaultdict(list)
    for sku_id, moves in wanted.items():
        for target in dict.fromkeys(move[1] for move in moves):
            key = sku_id, target
            coming = [(source, units) for source, to, units in moves if to == target]
            old = result[key][0]
            line, detail = line_for(key, coming=[Inbound(units, arrival) for _, units in coming])
            if line.order_qty >= old.order_qty and (old.order_qty or detail["need_units"] >= result[key][1]["need_units"]):
                dropped.add(key)
                continue  # too late, or the supplier's minimum asks for as much as before
            text = _listed([f"{units} from {locations[source].code}" for source, units in coming])
            saves = f" The order falls from {old.order_qty} to {line.order_qty}." if old.order_qty else ""
            line = replace(line, flags=[*line.flags, "stock_move_in"], reasons=[f"Move {text}, to arrive on {arrival}.{saves}", *line.reasons])
            result[key] = line, detail | {"moves_in": [{"location_code": locations[source].code, "units": units} for source, units in coming]}
            for source, units in coming:
                leaving[sku_id, source].append((target, units))
    for key, going in leaving.items():
        total = sum(units for _, units in going)
        line, detail = line_for(key, leaving=total)
        text = _listed([f"{units} to {locations[target].code}" for target, units in going])
        line = replace(line, flags=[*line.flags, "stock_move_out"], reasons=[f"Move {text}. This location keeps its own target stock.", *line.reasons])
        result[key] = line, detail | {"moves_out": [{"location_code": locations[target].code, "units": units} for target, units in going]}
    return [(key, *result[key]) for key, _, _ in planned], dropped


def _without_stale_advice(line: PlanLine) -> PlanLine:
    """Advice about the arrival of an order makes no sense once a limit has cut the order to nothing."""
    return line if line.order_qty else replace(line, reasons=[r for r in line.reasons if TOO_LATE not in r])


def _result(result: AllocationResult) -> dict[str, Any]:
    return {"status": result.status, "cost": str(result.total_cost), "unmet_units": result.unmet_units, "objective": result.objective}


def create_run(db: Session, tenant: Tenant, scenario: Scenario, user_id: int | None) -> RecommendationRun:
    """Make a draft plan for a stored scenario. The forecast run is read, never changed. The caller commits."""
    forecast_run = db.get(ForecastRun, scenario.forecast_run_id)
    assert forecast_run is not None and forecast_run.tenant_id == tenant.id == scenario.tenant_id
    revision = data_revision(db, tenant.id)  # before the data: an import that arrives in between makes the plan out of date
    params = scenario.params
    uplift = 1 + Decimal(str(params["demand_uplift_pct"])) / 100  # exact: a rounding error of a float can add a whole unit
    delay = params["supplier_delay_days"]
    budget = None if params["budget"] is None else Decimal(params["budget"])
    planning_date = (date.fromisoformat(params["planning_date"]) if params["planning_date"]
                     else default_planning_date(db, tenant.id, forecast_run.cutoff))
    last = forecast_run.cutoff + timedelta(days=forecast_run.horizon)
    if not forecast_run.cutoff < planning_date <= last:
        raise PlanRefused(f"The forecast covers {forecast_run.cutoff + timedelta(days=1)} to {last}, not the planning date "
                          f"{planning_date}. Run a newer forecast or choose another date.")

    skus = {s.id: s for s in db.scalars(select(Sku).where(Sku.tenant_id == tenant.id))}
    locations = {x.id: x for x in db.scalars(select(Location).where(Location.tenant_id == tenant.id))}
    selections = {(m.sku_id, m.location_id): m for m in db.scalars(select(ModelSelection).where(ModelSelection.run_id == forecast_run.id))}
    points: dict[Key, list[float]] = defaultdict(list)
    for p in db.execute(
        select(ForecastPoint.sku_id, ForecastPoint.location_id, ForecastPoint.p50)
        .where(ForecastPoint.run_id == forecast_run.id, ForecastPoint.date >= planning_date).order_by(ForecastPoint.date)
    ):
        points[p.sku_id, p.location_id].append(float(p.p50 * uplift))
    missed = func.sum(func.abs(func.coalesce(BacktestFold.bias * BacktestFold.actual, BacktestFold.mae * BacktestFold.days)))  # no sales, no bias
    errors = {(r.sku_id, r.location_id): float(r.error) for r in db.execute(
        select(BacktestFold.sku_id, BacktestFold.location_id, (missed / func.nullif(func.sum(BacktestFold.actual), 0)).label("error"))
        .join(ModelSelection, (ModelSelection.run_id == BacktestFold.run_id) & (ModelSelection.sku_id == BacktestFold.sku_id)
              & (ModelSelection.location_id == BacktestFold.location_id) & (ModelSelection.model == BacktestFold.model))
        .where(BacktestFold.run_id == forecast_run.id).group_by(BacktestFold.sku_id, BacktestFold.location_id)) if r.error is not None}
    stock = latest_snapshots(db, tenant.id, planning_date)
    sold = _sold_since_count(db, tenant.id, forecast_run.id, stock, planning_date, uplift)
    inbound = _inbound(db, tenant.id, planning_date, delay)
    suppliers = preferred_suppliers(db, tenant.id)
    policies = Policies(db, tenant)

    free: dict[Key, int] = {}  # on the shelf and not reserved

    def line_for(key: Key, coming: Sequence[Inbound] = (), leaving: int = 0) -> tuple[PlanLine, dict[str, Any]]:
        sku_id, location_id = key
        names = skus[sku_id].code, locations[location_id].code
        selection, snapshot, supplier = selections.get(key), stock.get(key), suppliers.get(sku_id)
        review, buffer = policies.get(sku_id, location_id)
        if params["service_buffer_days"] is not None:
            buffer = params["service_buffer_days"]
        detail: dict[str, Any] = {"review_interval_days": review, "service_buffer_days": buffer}
        if supplier:
            item, code = supplier
            detail |= {"supplier_code": code, "lead_time_days": item.lead_time_days + delay, "pack_qty": item.pack_qty,
                       "moq": item.moq, "capacity_qty": item.capacity_qty}
        if selection is None:
            line = _withheld(*names, "This forecast run has no forecast for this SKU and location.", "no_forecast")
        elif snapshot is None:
            line = _withheld(*names, f"There is no stock snapshot on or before {planning_date}.", "no_snapshot")
        else:
            shelf, gone = _usable(snapshot, sold.get(key, Decimal(0)))
            shelf -= leaving
            detail["sold_since_count"] = gone
            if not coming and not leaving:  # what is there before any move
                free[key] = shelf - snapshot.reserved
            line = plan_item(
                PlanItem(
                    sku_code=names[0], location_code=names[1], on_hand=shelf, sold_since_count=gone,
                    reserved=snapshot.reserved, inbound=[*inbound.get(key, []), *coming],
                    terms=SupplierTerms(item.lead_time_days + delay, review, item.pack_qty, item.moq, item.unit_cost, item.currency)
                    if supplier else None,
                    forecast=ForecastResult(selection.model or "", len(points[key]), planning_date, points[key],
                                            selection.status, selection.reason),
                    forecast_error=errors.get(key), snapshot_date=snapshot.as_of.astimezone(UTC).date(), planning_date=planning_date,
                ),
                service_buffer_days=buffer,
            )
            detail["snapshot_date"] = snapshot.as_of.astimezone(UTC).date().isoformat()
            if line.status == "withheld" and not line.flags:
                line = replace(line, flags=["no_supplier" if not supplier else "insufficient_history"])
            if supplier:
                line = _limit_to_capacity(line, item)
            if selection.model == "recent_level" and line.status != "withheld":
                line = replace(line, reasons=[*line.reasons, selection.reason], flags=[*line.flags, "sudden_change"])
            if _too_large(line):
                line = _withheld(*names, "The order would be larger than ATLAS can store. Check the sales and the unit cost of this SKU.", "too_large")
        detail["need_units"] = _need(line)
        detail["qty_before_budget"] = line.order_qty
        return line, detail

    keys = sorted(selections.keys() | stock.keys(), key=lambda k: (skus[k[0]].code, locations[k[1]].code))
    planned: list[Planned] = [(key, *line_for(key)) for key in keys]
    if params.get("move_days") is not None:
        planned = _plan_moves(planned, free, locations, planning_date + timedelta(days=params["move_days"]), line_for)

    summary: dict[str, Any] = {
        "params": params, "data_revision": revision, "currency": tenant.currency,
        "cost_before_budget": str(sum((x.cost for _, x, _ in planned if x.cost and x.currency == tenant.currency), Decimal(0))),
        "allocation": None,
    }
    if budget is not None:
        planned, summary["allocation"] = _fit_budget(planned, suppliers, budget, tenant.currency)
    pace = {key: sum(p) / len(p) for key, p in points.items() if p}
    planned = [(key, _warn_of_large_minimum(_without_stale_advice(line), detail["need_units"], pace.get(key, 0.0)), detail)
               for key, line, detail in planned]
    if params.get("move_days") is None:
        planned = _point_to_spare_stock(planned, free, locations)

    run = RecommendationRun(tenant_id=tenant.id, forecast_run_id=forecast_run.id, scenario=summary, revision=1,
                            planning_date=planning_date, scenario_id=scenario.id, created_by_user_id=user_id)
    db.add(run)
    db.flush()
    for (sku_id, location_id), line, detail in planned:
        supplier = suppliers.get(sku_id)
        withheld = line.status == "withheld"
        db.add(RecommendationLine(
            run_id=run.id, sku_id=sku_id, location_id=location_id, supplier_id=supplier[0].supplier_id if supplier else None,
            suggested_qty=line.order_qty, order_qty=line.order_qty, unit_cost=supplier[0].unit_cost if supplier else None,
            cost=None if withheld else (line.cost or Decimal(0)), currency=supplier[0].currency if supplier else None,
            position=line.position, target_stock=line.target_stock,
            days_of_cover=None if line.days_of_cover is None else round(Decimal(str(line.days_of_cover)), 2),
            expected_shortage_date=line.expected_shortage_date, confidence=line.confidence, flags=line.flags,
            reasons={"text": line.reasons, **detail}, status=line.status,
        ))
    return run


def line_projection(db: Session, tenant_id: int, run: RecommendationRun, line: RecommendationLine) -> dict[str, Any]:
    """Daily stock projection with and without the line's order, using only the inputs the plan was made from."""
    if run.scenario.get("data_revision") != data_revision(db, tenant_id):
        raise PlanRefused("New data was imported after this plan was made, so daily stock cannot be projected from it.")
    params = run.scenario.get("params")
    if not isinstance(params, dict):
        raise PlanRefused("This plan is missing its settings, so daily stock cannot be projected.")
    planning_date = run.planning_date
    if planning_date is None:
        raise PlanRefused("This plan has no planning date, so daily stock cannot be projected.")
    forecast_run = db.scalar(select(ForecastRun).where(ForecastRun.id == run.forecast_run_id, ForecastRun.tenant_id == tenant_id))
    if forecast_run is None:
        raise PlanRefused("The forecast for this plan is missing, so daily stock cannot be projected.")
    forecast_end = forecast_run.cutoff + timedelta(days=forecast_run.horizon)
    if not forecast_run.cutoff < planning_date <= forecast_end:
        raise PlanRefused("The planning date falls outside the forecast range, so daily stock cannot be projected.")

    # Reasons keep the exact lead time and snapshot date recorded when the plan was made.
    lead_time_days = line.reasons.get("lead_time_days")
    if not isinstance(lead_time_days, int) or lead_time_days < 0:
        raise PlanRefused("This line has no supplier lead time, so daily stock cannot be projected.")
    snapshot_date = line.reasons.get("snapshot_date")
    if not snapshot_date:
        raise PlanRefused("This line has no stock snapshot from when the plan was made, so daily stock cannot be projected.")
    snapshot = latest_snapshots(db, tenant_id, planning_date, sku_id=line.sku_id, location_id=line.location_id).get(
        (line.sku_id, line.location_id)
    )
    if snapshot is None or snapshot.as_of.astimezone(UTC).date().isoformat() != snapshot_date:
        raise PlanRefused("The stock snapshot this plan was made from is missing, so daily stock cannot be projected.")

    forecast_rows = db.execute(
        select(ForecastPoint.date, ForecastPoint.p50)
        .where(
            ForecastPoint.run_id == forecast_run.id,
            ForecastPoint.sku_id == line.sku_id,
            ForecastPoint.location_id == line.location_id,
            ForecastPoint.date >= planning_date,
            ForecastPoint.date <= forecast_end,
        )
        .order_by(ForecastPoint.date)
    ).all()
    expected_dates = [planning_date + timedelta(days=i) for i in range((forecast_end - planning_date).days + 1)]
    if [row.date for row in forecast_rows] != expected_dates:
        raise PlanRefused("The forecast for this line is missing, so daily stock cannot be projected.")

    uplift = Decimal(1) + Decimal(str(params.get("demand_uplift_pct", 0))) / Decimal(100)
    daily_demand = [row.p50 * uplift for row in forecast_rows]
    delay = int(params.get("supplier_delay_days", 0))
    inbound = _inbound(db, tenant_id, planning_date, delay, sku_id=line.sku_id, location_id=line.location_id).get(
        (line.sku_id, line.location_id), []
    )
    # Overdue open orders have no confirmed arrival date and are not counted as supply.
    inbound_due = [inc for inc in inbound if inc.arrival >= planning_date]
    if moved := sum(move["units"] for move in line.reasons.get("moves_in", [])):
        inbound_due.append(Inbound(moved, planning_date + timedelta(days=params["move_days"])))
    # Plans from before 0.6.0 did not take these sales off, and their figures stay as they were approved.
    free = max(0, snapshot.on_hand - snapshot.unusable) - int(line.reasons.get("sold_since_count", 0)) - snapshot.reserved
    free -= sum(move["units"] for move in line.reasons.get("moves_out", []))

    start_available, arrivals = settle_reservations(free, inbound_due)
    without_order = project_inventory(start_available, daily_demand, arrivals, planning_date)
    # The plan looks for a shortage only in the days this order must cover; the forecast can be longer or shorter.
    protection_end = planning_date + timedelta(days=lead_time_days + line.reasons["review_interval_days"] - 1)
    order_arrival = planning_date + timedelta(days=lead_time_days)
    with_inbound = [*inbound_due, Inbound(line.order_qty, order_arrival)] if line.order_qty > 0 else inbound_due
    _, arrivals = settle_reservations(free, with_inbound)
    with_order = project_inventory(start_available, daily_demand, arrivals, planning_date)

    return {
        "run_id": run.id,
        "line_id": line.id,
        "planning_date": planning_date,
        "forecast_end": forecast_end,
        "protection_end": protection_end,
        "start_available": start_available,
        "order_qty": line.order_qty,
        "lead_time_days": lead_time_days,
        "order_arrival_date": order_arrival,
        "first_shortage_date": first_shortage_date(without_order),
        "days": [
            {
                "date": day_without.date,
                "demand": day_without.demand,
                "inbound": day_without.arrivals,
                "stock_without_order": day_without.closing,
                "stock_with_order": day_with.closing,
            }
            for day_without, day_with in zip(without_order, with_order)
        ],
    }


def _candidate(key: str, need: int, wanted: int, pack: int, moq: int, unit_cost: Decimal, urgent: bool) -> Candidate:
    need = min(need, wanted)  # a supplier limit can sit below the need; more than that can never be bought
    return Candidate(key=key, raw_qty=need, pack_qty=pack, moq=-(-moq // pack) * pack, unit_cost=unit_cost,
                     shortage_units_if_zero=need, priority=2 if urgent else 1)


CURVE_STEPS = 10
CURVE_WORK = 300_000  # combinations tried per budget: about 3 seconds for the curve of a plan with 500 orders


def budget_curve(lines: Iterable[RecommendationLine]) -> dict[str, Any]:
    """What a plan covers at 10%, 20% ... 100% of its full cost. Uses the stored quantities from before any budget or change by hand."""
    candidates, full_cost, urgent = [], Decimal(0), 0
    for line in lines:
        info = line.reasons
        if not info["qty_before_budget"] or line.unit_cost is None:
            continue
        candidate = _candidate(str(line.id), info["need_units"], info["qty_before_budget"], info["pack_qty"], info["moq"], line.unit_cost,
                               line.expected_shortage_date is not None)
        candidates.append(candidate)
        full_cost += line.unit_cost * info["qty_before_budget"]
        urgent += candidate.raw_qty if candidate.priority == 2 else 0
    needed = sum(c.raw_qty for c in candidates)
    points = []
    best: AllocationResult | None = None
    for step in range(1, CURVE_STEPS + 1) if full_cost else ():
        budget = (full_cost * step / CURVE_STEPS).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
        result = exact_allocate(candidates, budget, max_work=CURVE_WORK)
        if best is not None and best.objective < result.objective:  # only after a cut search: more money can always buy the smaller plan
            result = replace(best, status="limit_reached")
        best = result
        urgent_left = result.objective - result.unmet_units  # these units count twice in the objective
        points.append({"budget": budget, "cost": result.total_cost, "covered_units": needed - result.unmet_units,
                       "covered_urgent_units": urgent - urgent_left, "exact": result.status == "optimal"})
    return {"needed_units": needed, "urgent_units": urgent, "full_cost": full_cost, "points": points}


def _fit_budget(
    planned: list[Planned], suppliers: dict[int, tuple[SupplierItem, str]], budget: Decimal, currency: str,
) -> tuple[list[Planned], dict[str, Any]]:
    """Choose quantities that leave the fewest units short within the budget. Lines with a projected shortage count double.

    Orders in another currency keep their quantity and stay outside the budget, because no exchange rate is assumed.
    """
    orders = {f"{k[0]}:{k[1]}": (k, line, detail) for k, line, detail in planned if line.status == "order" and line.currency == currency}
    candidates = []
    for name, (key, line, detail) in orders.items():
        item = suppliers[key[0]][0]
        candidates.append(_candidate(name, detail["need_units"], line.order_qty, item.pack_qty, item.moq, item.unit_cost,
                                     line.expected_shortage_date is not None))
    chosen, greedy = exact_allocate(candidates, budget), greedy_allocate(candidates, budget)

    result = []
    for key, line, detail in planned:
        qty = chosen.lines.get(f"{key[0]}:{key[1]}")
        if line.status == "order" and qty is not None and qty != line.order_qty:
            result.append((key, replace(
                line, order_qty=qty, cost=suppliers[key[0]][0].unit_cost * qty, status="order" if qty else "no_order",
                reasons=[*line.reasons, f"The budget changed this order from {line.order_qty} to {qty} units."],
                flags=[*line.flags, "budget_limited"]), detail))
        elif line.status == "order" and qty is None:
            reason = f"This order is priced in {line.currency}, so the budget in {currency} does not count or limit it."
            result.append((key, replace(line, reasons=[*line.reasons, reason], flags=[*line.flags, "outside_budget"]), detail))
        else:
            result.append((key, line, detail))
    return result, {"budget": str(budget), "needed_units": sum(c.raw_qty for c in candidates),
                    "chosen": _result(chosen), "greedy": _result(greedy)}
