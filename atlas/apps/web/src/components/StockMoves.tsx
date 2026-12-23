import type { Plan, PlanLine } from "../api/types";
import { addDays, count, formatDate, formatQty } from "../format";
import { DataTable, Panel } from "./ui";
import type { Column } from "./ui";

interface Move {
  key: string;
  sku_code: string;
  sku_name: string;
  from: string;
  to: string;
  units: string;
}

const COLUMNS: Column<Move>[] = [
  { key: "sku_code", header: "SKU" },
  { key: "sku_name", header: "Name" },
  { key: "from", header: "From" },
  { key: "to", header: "To" },
  { key: "units", header: "Move", align: "right" },
];

/** The stock moves of a plan that was made with them. Nothing is shown for other plans. */
export function StockMoves({ plan, lines }: { plan: Plan; lines: PlanLine[] }) {
  const days = plan.params.move_days;
  if (days === null) return null;
  const moves = lines.flatMap((line) =>
    line.moves_in.map((move) => ({
      key: `${line.id}-${move.location_code}`,
      sku_code: line.sku_code,
      sku_name: line.sku_name,
      from: move.location_code,
      to: line.location_code,
      units: `${formatQty(move.units)} ${line.unit}`,
    })),
  );
  return (
    <Panel title="Stock moves">
      <p className="field-hint">
        {moves.length > 0
          ? `${count(moves.length, "move")} to arrive by ${formatDate(addDays(plan.planning_date, days))}. The orders below already take this into account. ATLAS moves nothing itself, and the cost of a move is not included.`
          : "No move would make an order smaller."}
      </p>
      {moves.length > 0 ? <DataTable label="Moves in this plan" columns={COLUMNS} data={moves} rowKey={(move) => move.key} /> : null}
    </Panel>
  );
}
