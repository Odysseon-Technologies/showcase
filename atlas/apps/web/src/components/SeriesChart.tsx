import { useId, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";

import { formatDate, formatQty } from "../format";
import { TableWrap } from "./ui";

export type SeriesTone = "actual" | "primary" | "secondary";

export interface ChartSeries {
  name: string;
  tone: SeriesTone;
  /** One value per date; null leaves a gap, because a missing day is not zero. */
  values: ReadonlyArray<number | null>;
}

export interface ChartBand {
  name: string;
  lower: ReadonlyArray<number | null>;
  upper: ReadonlyArray<number | null>;
}

export interface SeriesChartProps {
  title: string;
  unit: string;
  dates: ReadonlyArray<string>;
  series: ReadonlyArray<ChartSeries>;
  /** Pass only intervals returned by the API. */
  band?: ChartBand;
  /** Days to mark on the date axis, such as stockouts. */
  marks?: { name: string; dates: ReadonlySet<string> };
}

const W = 880;
const H = 300;
const PAD = { top: 16, right: 16, bottom: 34 };

/** Smallest 1, 2 or 5 times a power of ten that covers `max` in four steps. */
function niceStep(max: number): number {
  const raw = Math.max(max, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  return ([1, 2, 5, 10].find((m) => m * power >= raw) ?? 10) * power;
}

type Point = [x: number, y: number];

function runs(values: ReadonlyArray<number | null>, x: (i: number) => number, y: (v: number) => number): Point[][] {
  const out: Point[][] = [[]];
  values.forEach((value, i) => {
    if (value === null) out.push([]);
    else out[out.length - 1].push([x(i), y(value)]);
  });
  return out.filter((run) => run.length > 0);
}

const line = (points: Point[]) => points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L");

export function SeriesChart({ title, unit, dates, series, band, marks }: SeriesChartProps) {
  const [active, setActive] = useState<number | null>(null);
  const titleId = useId();

  const all = [...series.flatMap((s) => s.values), ...(band?.upper ?? [])].filter((v): v is number => v !== null);
  if (dates.length === 0 || all.length === 0) return <p className="chart-empty">No observations in this range.</p>;

  const step = niceStep(Math.max(...all));
  const top = Math.max(step, Math.ceil(Math.max(...all) / step) * step);
  const last = dates.length - 1;
  const yTicks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  // Room for the longest label at the larger text of a dialog, so that no digit is cut off.
  const left = Math.max(56, 14 + 12 * Math.max(...yTicks.map((tick) => formatQty(tick, 1).length)));
  const x = (i: number) => left + (last === 0 ? 0.5 : i / last) * (W - left - PAD.right);
  const y = (v: number) => H - PAD.bottom - (v / top) * (H - PAD.top - PAD.bottom);
  const xTicks = [...new Set([0, 1 / 3, 2 / 3, 1].map((share) => Math.round(share * last)))];

  const bandPaths = band
    ? runs(
        band.upper.map((v, i) => (v === null || (band.lower[i] ?? null) === null ? null : i)),
        (i) => i,
        (i) => i,
      ).map((run) => {
        const at = run.map(([i]) => i);
        const upper = at.map((i): Point => [x(i), y(band.upper[i]!)]);
        const lower = at.map((i): Point => [x(i), y(band.lower[i]!)]).reverse();
        return `M${line([...upper, ...lower])}Z`;
      })
    : [];

  function point(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const share = (((event.clientX - box.left) / box.width) * W - left) / (W - left - PAD.right);
    setActive(Math.min(last, Math.max(0, Math.round(share * last))));
  }

  function key(event: KeyboardEvent<SVGSVGElement>) {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (move === undefined) return;
    event.preventDefault();
    setActive((current) => Math.min(last, Math.max(0, (current ?? (move > 0 ? -1 : last + 1)) + move)));
  }

  const show = (value: number | null | undefined) => formatQty(value, 1);
  const range = (i: number) =>
    band && (band.lower[i] ?? null) !== null ? `${show(band.lower[i])} to ${show(band.upper[i])}` : "N/A";

  return (
    <figure className="chart" aria-labelledby={titleId}>
      <figcaption>
        <strong id={titleId}>{title}</strong>
        <span className="chart-unit">{unit}</span>
        {series.length > 1 || band ? (
          <ul className="legend">
            {series.map((s) => (
              <li key={s.name}>
                <span className={`key key-${s.tone}`} aria-hidden="true" />
                {s.name}
              </li>
            ))}
            {band ? (
              <li>
                <span className="key key-band" aria-hidden="true" />
                {band.name}
              </li>
            ) : null}
            {marks && marks.dates.size > 0 ? (
              <li>
                <span className="key key-mark" aria-hidden="true" />
                {marks.name}
              </li>
            ) : null}
          </ul>
        ) : null}
      </figcaption>

      <div className="chart-scroll">
        <div className="chart-plot">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label={`${title}, ${unit}, ${formatDate(dates[0])} to ${formatDate(dates[last])}. Use the left and right arrow keys to read values.`}
            tabIndex={0}
            onPointerMove={point}
            onPointerLeave={() => setActive(null)}
            onBlur={() => setActive(null)}
            onKeyDown={key}
          >
            {yTicks.map((tick) => (
              <g key={tick}>
                <line className="grid" x1={left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} />
                <text className="tick" x={left - 8} y={y(tick) + 4} textAnchor="end">
                  {show(tick)}
                </text>
              </g>
            ))}
            {xTicks.map((i) => (
              <text
                key={i}
                className="tick"
                x={x(i)}
                y={H - 10}
                textAnchor={last === 0 ? "middle" : i === 0 ? "start" : i === last ? "end" : "middle"}
              >
                {formatDate(dates[i])}
              </text>
            ))}
            {bandPaths.map((d) => (
              <path key={d} className="range" d={d} />
            ))}
            {active !== null ? (
              <line className="crosshair" x1={x(active)} x2={x(active)} y1={PAD.top} y2={H - PAD.bottom} />
            ) : null}
            {series.map((s) =>
              runs(s.values, x, y).map((run) =>
                run.length === 1 ? (
                  <circle key={`${s.name}${run[0][0]}`} className={`dot dot-${s.tone}`} cx={run[0][0]} cy={run[0][1]} r={2.5} />
                ) : (
                  <path key={`${s.name}${run[0][0]}`} className={`line line-${s.tone}`} d={`M${line(run)}`} />
                ),
              ),
            )}
            {marks
              ? dates.map((day, i) =>
                  marks.dates.has(day) ? <path key={day} className="mark" d={`M${x(i).toFixed(1)},${H - PAD.bottom - 9}l4.5,8h-9z`} /> : null,
                )
              : null}
            {active !== null
              ? series.map((s) => {
                  const value = s.values[active] ?? null;
                  return value === null ? null : (
                    <circle key={s.name} className={`dot dot-${s.tone} dot-active`} cx={x(active)} cy={y(value)} r={4.5} />
                  );
                })
              : null}
          </svg>
          {active !== null ? (
            <div
              className="tooltip"
              role="status"
              style={x(active) > W / 2 ? { right: `${100 - (x(active) / W) * 100 + 1.5}%` } : { left: `${(x(active) / W) * 100 + 1.5}%` }}
            >
              <p>{formatDate(dates[active])}</p>
              {marks?.dates.has(dates[active]) ? <p>{marks.name}</p> : null}
              {series.map((s) => (
                <p key={s.name}>
                  <span className={`key key-${s.tone}`} aria-hidden="true" />
                  <strong>{show(s.values[active])}</strong> {s.name}
                </p>
              ))}
              {band ? (
                <p>
                  <span className="key key-band" aria-hidden="true" />
                  <strong>{range(active)}</strong> {band.name}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      <details>
        <summary>Show values as a table</summary>
        <TableWrap label="Values of the chart" className="chart-table">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Date</th>
                {series.map((s) => (
                  <th key={s.name} scope="col" className="num">
                    {s.name}
                  </th>
                ))}
                {band ? (
                  <th scope="col" className="num">
                    {band.name}
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {dates.map((date, i) => (
                <tr key={date}>
                  <td>{formatDate(date)}</td>
                  {series.map((s) => (
                    <td key={s.name} className="num">
                      {show(s.values[i])}
                    </td>
                  ))}
                  {band ? <td className="num">{range(i)}</td> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </details>
    </figure>
  );
}
