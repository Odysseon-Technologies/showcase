import { useState } from "react";
import { Link } from "react-router-dom";

import type { Decimal } from "../api/types";
import { DataTable, EmptyState, Field, LoadState, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { count, formatDate, formatMoney, formatPercent, formatQty } from "../format";
import { useApi } from "../hooks/useApi";
import { useSignal } from "../signal";

interface Line {
  sku_code: string;
  sku_name: string;
  unit: string;
  location_code: string;
  units: number;
  value: Decimal | null;
}

interface StockLine extends Line {
  last_sale: string | null;
  days_of_cover: number | null;
}

interface LateLine extends Line {
  po_number: string;
  line_number: number;
  expected_arrival: string;
  days_late: number;
}

interface StockoutLine {
  sku_code: string;
  sku_name: string;
  location_code: string;
  stockout_days: number;
  recorded_days: number;
}

interface SupplierLine {
  supplier_code: string;
  supplier_name: string;
  skus: number;
  only_source_skus: number;
  share: number;
  only_source_share: number;
}

interface Group<T> {
  value: Decimal | null;
  total: number;
  without_price: number;
  items: T[];
}

interface Report {
  as_of: string;
  counted_on: string;
  sales_from: string | null;
  sales_to: string | null;
  older_sales: { location_code: string; sales_to: string }[];
  days: number;
  max_cover_days: number;
  currency: string;
  positions: number;
  not_judged: number;
  unsold: Group<StockLine>;
  excess: Group<StockLine>;
  late_orders: Group<LateLine>;
  stockouts: { days: number; recorded_days: number; total: number; items: StockoutLine[] };
  suppliers: { total: number; skus_without_price: number; only_source_share: number | null; items: SupplierLine[] };
}

const WINDOWS = [60, 90, 180, 365];
const COVERS = [60, 90, 180, 365];

/** `total` counts every line; the table holds the largest ones. */
function Shown({ items, total }: { items: unknown[]; total: number }) {
  return items.length < total ? (
    <p className="field-hint">
      The largest {formatQty(items.length)} of {count(total, "line")}. The totals above cover all of them.
    </p>
  ) : null;
}

const unpriced = (count: number) => (count > 0 ? ` ${formatQty(count)} without a price are left out of the value.` : "");

function Figures({ report }: { report: Report }) {
  const { currency, unsold, excess, late_orders: late, stockouts, suppliers } = report;
  const money = (value: Decimal | null) => formatMoney(value, currency);
  const key = (row: { sku_code: string; location_code: string }) => JSON.stringify([row.sku_code, row.location_code]);
  const quantity = (row: { units: number; unit: string }) => `${formatQty(row.units)} ${row.unit}`; // grams and pieces must not look alike
  const stock = (last: Column<StockLine>): Column<StockLine>[] => [
    { key: "sku_code", header: "SKU" },
    { key: "sku_name", header: "Name" },
    { key: "location_code", header: "Location" },
    { key: "units", header: "Quantity", align: "right", cell: quantity },
    { key: "value", header: "Value", align: "right", format: money },
    last,
  ];
  const lateColumns: Column<LateLine>[] = [
    { key: "po_number", header: "Purchase order", cell: (row) => `${row.po_number} / ${row.line_number}` },
    { key: "sku_code", header: "SKU" },
    { key: "location_code", header: "Location" },
    { key: "units", header: "Still open", align: "right", cell: quantity },
    { key: "value", header: "Value", align: "right", format: money },
    { key: "expected_arrival", header: "Expected", format: formatDate },
    { key: "days_late", header: "Days late", align: "right", format: formatQty },
  ];
  const stockoutColumns: Column<StockoutLine>[] = [
    { key: "sku_code", header: "SKU" },
    { key: "sku_name", header: "Name" },
    { key: "location_code", header: "Location" },
    { key: "stockout_days", header: "Days without stock", align: "right", format: formatQty, bar: (row) => ({ share: row.stockout_days / row.recorded_days }) },
    { key: "recorded_days", header: "Recorded days", align: "right", format: formatQty },
  ];
  const supplierColumns: Column<SupplierLine>[] = [
    { key: "supplier_code", header: "Supplier" },
    { key: "supplier_name", header: "Name" },
    { key: "skus", header: "SKUs sold", align: "right", format: formatQty },
    { key: "share", header: "Share of cost", align: "right", format: (value) => formatPercent(value), bar: (row) => ({ share: Number(row.share) }) },
    { key: "only_source_skus", header: "SKUs with no other supplier", align: "right", format: formatQty },
    { key: "only_source_share", header: "Their share of cost", align: "right", format: (value) => formatPercent(value), bar: (row) => ({ share: Number(row.only_source_share) }) },
  ];

  return (
    <>
      <p className="field-hint">
        Stock counted up to {formatDate(report.counted_on)}.{" "}
        {report.sales_to ? `Sales from ${formatDate(report.sales_from)} to ${formatDate(report.sales_to)}. ` : ""}Values use the price of the preferred
        supplier.
      </p>
      {report.sales_to === null ? (
        <div className="notice notice-warn" role="status">
          <p>
            No sales are recorded here up to {formatDate(report.as_of)}, so the stock cannot be judged. <Link to="/import">Import sales</Link>
          </p>
        </div>
      ) : report.not_judged > 0 ? (
        <div className="notice notice-warn" role="status">
          <p>
            {formatQty(report.not_judged)} of {formatQty(report.positions)} stock positions are not judged: their sales history is too short, or they were out
            of stock for most of this period.
          </p>
        </div>
      ) : null}

      {report.older_sales.length > 0 ? (
        <div className="notice" role="status">
          <p>
            Sales of some locations end earlier: {report.older_sales.map((item) => `${item.location_code} on ${formatDate(item.sales_to)}`).join(", ")}. Their
            stock is judged on the {report.days} days before that.
          </p>
        </div>
      ) : null}

      <div className="stats">
        <Stat
          label="Stock without a sale"
          value={money(report.sales_to ? unsold.value : null)}
          note={report.sales_to ? `${count(unsold.total, "position")}.${unpriced(unsold.without_price)}` : "Not known without sales"}
        />
        <Stat
          label={`Stock above ${report.max_cover_days} days of sales`}
          value={money(report.sales_to ? excess.value : null)}
          note={report.sales_to ? `${count(excess.total, "position")}.${unpriced(excess.without_price)}` : "Not known without sales"}
        />
        <Stat label="Late purchase orders" value={money(late.value)} note={`${count(late.total, "line")}.${unpriced(late.without_price)}`} />
        <Stat
          label="Share of days without stock"
          value={stockouts.recorded_days > 0 ? formatPercent(stockouts.days / stockouts.recorded_days) : formatPercent(null)}
          note={`${formatQty(stockouts.days)} of ${count(stockouts.recorded_days, "recorded day")} at ${count(stockouts.total, "position")}`}
        />
        <Stat
          label="Sold goods with only one supplier"
          value={formatPercent(suppliers.only_source_share)}
          note={`Share of the purchase cost of what was sold.${suppliers.skus_without_price > 0 ? ` ${formatQty(suppliers.skus_without_price)} SKUs without a price are left out.` : ""}`}
        />
      </div>

      {unsold.total > 0 ? (
        <Panel title="Stock without a sale">
          <DataTable
            label="Stock without a sale"
            columns={stock({ key: "last_sale", header: "Last sale", format: (day) => (day ? formatDate(day) : "None recorded") })}
            data={unsold.items}
            rowKey={key}
          />
          <Shown items={unsold.items} total={unsold.total} />
        </Panel>
      ) : null}
      {excess.total > 0 ? (
        <Panel title="More stock than needed">
          <p className="field-hint">Only the units above {report.max_cover_days} days of sales at the recent pace are counted.</p>
          <DataTable
            label="More stock than needed"
            columns={stock({ key: "days_of_cover", header: "Days it will last", align: "right", format: formatQty })}
            data={excess.items}
            rowKey={key}
          />
          <Shown items={excess.items} total={excess.total} />
        </Panel>
      ) : null}
      {late.total > 0 ? (
        <Panel title="Late purchase orders">
          <p className="field-hint">Ask the supplier for a new date, or close the order in your purchasing system and import it again.</p>
          <DataTable label="Late orders by line" columns={lateColumns} data={late.items} rowKey={(row) => JSON.stringify([row.po_number, row.line_number])} />
          <Shown items={late.items} total={late.total} />
        </Panel>
      ) : null}
      {stockouts.total > 0 ? (
        <Panel title="Days without stock">
          <p className="field-hint">Sales on these days understate demand, so the forecast does not learn from them.</p>
          <DataTable label="Days without stock by SKU and location" columns={stockoutColumns} data={stockouts.items} rowKey={key} />
          <Shown items={stockouts.items} total={stockouts.total} />
        </Panel>
      ) : null}
      {suppliers.total > 0 ? (
        <Panel title="Supplier dependence">
          <DataTable label="Share by supplier" columns={supplierColumns} data={suppliers.items} rowKey={(row) => row.supplier_code} />
          <Shown items={suppliers.items} total={suppliers.total} />
        </Panel>
      ) : null}
    </>
  );
}

export default function StockHealth() {
  const [location, setLocation] = useState("");
  const [days, setDays] = useState("90");
  const [cover, setCover] = useState("180");
  const locations = useApi<{ items: { id: number; code: string; name: string }[] }>("/locations");
  const { data, loading, error, reload } = useApi<Report>("/operations/stock-health", { location_id: location, days, max_cover_days: cover });
  useSignal(data ? data.stockouts.recorded_days - data.stockouts.days : null, data?.stockouts.recorded_days, "recorded days had stock");

  if (!data && !loading && !error) {
    return (
      <EmptyState
        title="No stock has been imported"
        description="Import a stock count and sales to see which stock does not sell. A forecast is not needed."
        action={
          <Link className="btn btn-primary" to="/import">
            Import data
          </Link>
        }
      />
    );
  }
  return (
    <div className="stack">
      <div className="toolbar">
        <Field label="Location">
          <select className="input" value={location} onChange={(event) => setLocation(event.target.value)}>
            <option value="">All locations</option>
            {locations.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.code} · {item.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Sales period">
          <select className="input" value={days} onChange={(event) => setDays(event.target.value)}>
            {WINDOWS.map((value) => (
              <option key={value} value={value}>
                Last {value} days
              </option>
            ))}
          </select>
        </Field>
        <Field label="Enough stock for">
          <select className="input" value={cover} onChange={(event) => setCover(event.target.value)}>
            {COVERS.map((value) => (
              <option key={value} value={value}>
                {value} days
              </option>
            ))}
          </select>
        </Field>
      </div>
      {locations.error ? <LoadState loading={false} error={locations.error} onRetry={locations.reload} /> : null}
      <LoadState loading={loading && !data} error={error} onRetry={reload} />
      {data ? <Figures report={data} /> : null}
    </div>
  );
}
