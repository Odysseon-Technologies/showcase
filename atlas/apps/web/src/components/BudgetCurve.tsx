import { useId, useState } from "react";

import type { Decimal } from "../api/types";
import { formatMoney, formatPercent, formatQty } from "../format";
import { noteFor } from "../notes";
import { useAction } from "../hooks/useAction";
import { useApi } from "../hooks/useApi";
import { Button, LoadState, Panel, TableWrap } from "./ui";

interface Point {
  budget: Decimal;
  cost: Decimal;
  covered_units: number;
  covered_urgent_units: number;
  exact: boolean;
}

interface Curve {
  currency: string;
  needed_units: number;
  urgent_units: number;
  full_cost: Decimal;
  points: Point[];
}

const W = 880;
const H = 260;
const PAD = { top: 16, right: 16, bottom: 34, left: 56 };

const x = (share: number) => PAD.left + share * (W - PAD.left - PAD.right);
const y = (share: number) => H - PAD.bottom - share * (H - PAD.top - PAD.bottom);
const share = (part: number, whole: number) => (whole > 0 ? part / whole : null);

function Chart({ curve, chosen, onChoose }: { curve: Curve; chosen: number; onChoose: (index: number) => void }) {
  const titleId = useId();
  const full = Number(curve.full_cost);
  const lines = [
    { name: "All needed units", tone: "primary", whole: curve.needed_units, value: (p: Point) => p.covered_units },
    { name: "Units with a shortage expected", tone: "secondary", whole: curve.urgent_units, value: (p: Point) => p.covered_urgent_units },
  ].filter((line) => line.whole > 0);
  const at = (point: Point) => x(Number(point.budget) / full);

  return (
    <figure className="chart" aria-labelledby={titleId}>
      <figcaption>
        <strong id={titleId}>Need covered at each budget</strong>
        <span className="chart-unit">share of units</span>
        <ul className="legend">
          {lines.map((line) => (
            <li key={line.name}>
              <span className={`key key-${line.tone}`} aria-hidden="true" />
              {line.name}
            </li>
          ))}
        </ul>
      </figcaption>
      <div className="chart-scroll">
        <div className="chart-plot">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Share of needed units covered at each budget. The table below has the same values.">
            {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
              <g key={tick}>
                <line className="grid" x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} />
                <text className="tick" x={PAD.left - 8} y={y(tick) + 4} textAnchor="end">
                  {formatPercent(tick, 0)}
                </text>
                <text className="tick" x={x(tick)} y={H - 10} textAnchor={tick === 0 ? "start" : tick === 1 ? "end" : "middle"}>
                  {formatMoney(Math.round(full * tick), curve.currency).replace(/\.00$/, "")}
                </text>
              </g>
            ))}
            <line className="crosshair" x1={at(curve.points[chosen])} x2={at(curve.points[chosen])} y1={PAD.top} y2={H - PAD.bottom} />
            {lines.map((line) => (
              <g key={line.name}>
                <path
                  className={`line line-${line.tone}`}
                  d={`M${[`${x(0)},${y(0)}`, ...curve.points.map((p) => `${at(p).toFixed(1)},${y(line.value(p) / line.whole).toFixed(1)}`)].join("L")}`}
                />
                {curve.points.map((p, i) => (
                  <circle
                    key={p.budget}
                    className={`dot dot-${line.tone}${i === chosen ? " dot-active" : ""}`}
                    cx={at(p)}
                    cy={y(line.value(p) / line.whole)}
                    r={i === chosen ? 5.5 : 4}
                  />
                ))}
              </g>
            ))}
            {curve.points.map((p, i) => (
              <rect
                key={p.budget}
                className="hit"
                x={at(p) - x(0.05) + x(0)}
                y={0}
                width={x(0.1) - x(0)}
                height={H - PAD.bottom}
                onClick={() => onChoose(i)}
              />
            ))}
          </svg>
        </div>
      </div>
      <details>
        <summary>Show values as a table</summary>
        <TableWrap label="Values of the chart" className="chart-table">
          <table className="table">
            <thead>
              <tr>
                {["Budget", "Order cost", "Units covered", "Units with a shortage expected, covered"].map((header) => (
                  <th key={header} scope="col" className="num">
                    {header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {curve.points.map((p) => (
                <tr key={p.budget}>
                  <td className="num">{formatMoney(p.budget, curve.currency)}</td>
                  <td className="num">{formatMoney(p.cost, curve.currency)}</td>
                  <td className="num">{formatQty(p.covered_units)}</td>
                  <td className="num">{formatQty(p.covered_urgent_units)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </details>
    </figure>
  );
}

/**
 * What a plan would cover with less money. Loaded only when asked, because the search is heavy on large plans.
 * `onUse` makes a real plan with the budget it receives; leave it out for people who cannot make one.
 */
export function BudgetCurve({ planId, onUse }: { planId: number; onUse?: (budget: string) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState(4);
  const { data: curve, loading, error, reload } = useApi<Curve>(open ? `/recommendation-runs/${planId}/budget-curve` : null);
  const make = useAction();
  const point = curve?.points[chosen];

  if (!open) {
    return (
      <div>
        <Button variant="secondary" onClick={() => setOpen(true)}>
          Compare budgets
        </Button>
      </div>
    );
  }
  return (
    <Panel
      title="Compare budgets"
      actions={
        <Button variant="ghost" onClick={() => setOpen(false)}>
          Close
        </Button>
      }
    >
      <LoadState loading={loading && !curve} error={error} onRetry={reload} />
      {curve && !point ? <p className="field-hint">{curve.needed_units > 0 ? "The suggested orders cost nothing" : "This plan suggests no orders"}, so there is nothing to compare.</p> : null}
      {curve && point ? (
        <>
          <label className="field">
            <span className="field-label">
              <span data-note={noteFor("Budget")}>Budget</span>
            </span>
            <input
              className="slider"
              type="range"
              min={0}
              max={curve.points.length - 1}
              value={chosen}
              aria-valuetext={formatMoney(point.budget, curve.currency)}
              onChange={(event) => setChosen(Number(event.target.value))}
            />
          </label>
          <p role="status">
            With <strong>{formatMoney(point.budget, curve.currency)}</strong> the plan covers{" "}
            <strong>{formatPercent(share(point.covered_units, curve.needed_units))}</strong> of the needed units
            {curve.urgent_units > 0 ? (
              <>
                {" "}
                and <strong>{formatPercent(share(point.covered_urgent_units, curve.urgent_units))}</strong> of the units where a shortage is expected
              </>
            ) : null}
            . The orders cost {formatMoney(point.cost, curve.currency)}.
          </p>
          <Chart curve={curve} chosen={chosen} onChoose={setChosen} />
          <p className="field-hint">
            Units with a shortage expected count double when money is short. Changes made by hand are not included.
            {curve.points.some((p) => !p.exact) ? " This plan is too large for a full search at every budget, so a better split may exist." : ""}
          </p>
          {onUse ? (
            <div>
              <Button disabled={make.busy} onClick={() => void make.run(() => onUse(String(point.budget)))}>
                {make.busy ? "Calculating…" : `Make a plan with ${formatMoney(point.budget, curve.currency)}`}
              </Button>
            </div>
          ) : null}
          {make.error ? (
            <div className="notice notice-err" role="alert">
              <p>{make.error}</p>
            </div>
          ) : null}
        </>
      ) : null}
    </Panel>
  );
}
