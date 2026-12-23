import { useDeferredValue, useState } from "react";
import { Link } from "react-router-dom";

import { Badge, DataTable, DateInput, EmptyState, Field, LoadState, Pager, Panel, Stat } from "../components/ui";
import type { Column } from "../components/ui";
import { formatDate, formatQty } from "../format";
import { useApi } from "../hooks/useApi";
import { useSignal } from "../signal";

interface StockRow {
  sku_id: number;
  sku_code: string;
  sku_name: string;
  unit: string;
  location_id: number;
  location_code: string;
  on_hand: number;
  reserved: number;
  unusable: number;
  usable: number;
  open_inbound_qty: number;
  overdue_inbound_qty: number;
  next_arrival: string | null;
  snapshot_date: string;
  snapshot_age_days: number;
  is_stale: boolean;
}

interface StockPage {
  as_of: string | null;
  total: number;
  stale_total: number;
  stale_after_days: number;
  items: StockRow[];
}

interface LocationPage {
  items: { id: number; code: string; name: string }[];
}

const PAGE_SIZE = 50;

const COLUMNS: Column<StockRow>[] = [
  { key: "sku_code", header: "SKU" },
  { key: "sku_name", header: "Name" },
  { key: "location_code", header: "Location" },
  { key: "unit", header: "Unit" },
  { key: "on_hand", header: "On hand", align: "right", format: formatQty },
  { key: "reserved", header: "Reserved", align: "right", format: formatQty },
  { key: "usable", header: "Usable", align: "right", format: formatQty },
  { key: "open_inbound_qty", header: "Inbound", align: "right", format: formatQty },
  { key: "next_arrival", header: "Next arrival", format: (day) => (day ? formatDate(day) : "None") },
  {
    key: "overdue_inbound_qty",
    header: "Overdue inbound",
    align: "right",
    cell: (row) => (row.overdue_inbound_qty ? <Badge tone="warn">{formatQty(row.overdue_inbound_qty)}</Badge> : "0"),
  },
  {
    key: "snapshot_date",
    header: "Counted on",
    cell: (row) => (
      <>
        {formatDate(row.snapshot_date)} {row.is_stale ? <Badge tone="warn">{row.snapshot_age_days} days old</Badge> : null}
      </>
    ),
  },
];

export default function Inventory() {
  const [search, setSearch] = useState("");
  const [location, setLocation] = useState("");
  const [asOf, setAsOf] = useState("");
  const [offset, setOffset] = useState(0);
  const q = useDeferredValue(search.trim());

  const locations = useApi<LocationPage>("/locations");
  const stock = useApi<StockPage>("/inventory", { q, location_id: location, as_of: asOf, limit: PAGE_SIZE, offset });
  const { data } = stock;
  const filtered = q !== "" || location !== "" || asOf !== "";

  /** Every filter change starts again at the first page. */
  function change(set: (value: string) => void) {
    return (event: { target: { value: string } }) => {
      set(event.target.value);
      setOffset(0);
    };
  }

  useSignal(data ? data.total - data.stale_total : null, data?.total, "stock counts are fresh");

  return (
    <div className="stack">
      <div className="toolbar" role="search">
        <Field label="Search SKU or name">
          <input className="input" type="search" value={search} onChange={change(setSearch)} />
        </Field>
        <Field label="Location">
          <select className="input" value={location} onChange={change(setLocation)}>
            <option value="">All locations</option>
            {locations.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.code} · {item.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Stock as of">
          <DateInput value={asOf} onChange={change(setAsOf)} />
        </Field>
      </div>

      {locations.error ? <LoadState loading={false} error={locations.error} onRetry={locations.reload} /> : null}
      <LoadState loading={stock.loading && !data} error={stock.error} onRetry={stock.reload} />

      {data?.stale_total ? (
        <div className="notice notice-warn" role="status">
          <p>
            {formatQty(data.stale_total)} of {formatQty(data.total)} stock counts are more than {data.stale_after_days} days older than{" "}
            {formatDate(data.as_of)}. The planner will not order from them. <Link to="/import">Import newer stock</Link>
          </p>
        </div>
      ) : null}

      {data && data.total > 0 ? (
        <>
          <div className="stats">
            <Stat label="SKU and location pairs" value={formatQty(data.total)} note={`Latest count on or before ${formatDate(data.as_of)}`} />
            <Stat label="Stale counts" value={formatQty(data.stale_total)} note={`Older than ${data.stale_after_days} days`} />
          </div>
          <Panel title="Stock position">
            <DataTable label="Stock by SKU and location" columns={COLUMNS} data={data.items} rowKey={(row) => `${row.sku_id}-${row.location_id}`} />
            <Pager total={data.total} offset={offset} pageSize={PAGE_SIZE} onMove={setOffset} />
          </Panel>
        </>
      ) : null}

      {data?.total === 0 ? (
        filtered ? (
          <EmptyState title="No stock matches these filters" description="Change the search, location or date." />
        ) : (
          <EmptyState
            title="No stock has been imported"
            description="Import a stock count to see what is on hand and what is on its way."
            action={
              <Link className="btn btn-primary" to="/import">
                Import stock
              </Link>
            }
          />
        )
      ) : null}
    </div>
  );
}
