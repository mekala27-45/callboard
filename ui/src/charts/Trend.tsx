import { useId } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Figure, Status } from "../api/types";
import {
  formatCompact,
  formatDay,
  formatDayShort,
  formatValue,
  tickDigits,
} from "../lib/format";
import { Lamp, STATUS_LAMP } from "../ui/Lamp";
import { TableWrap } from "../ui/TableWrap";

export interface TrendPoint {
  day: string;
  figure: Figure;
}

export interface TrendSeries {
  key: string;
  name: string;
  /** The slot in the series palette. A series keeps its slot wherever it is drawn. */
  slot: 1 | 2;
  points: TrendPoint[];
}

/** How far a status is from verified. A row of several figures shows the weakest one. */
const RANK: Record<Status, number> = { verified: 0, stale: 1, unverified: 2, mismatch: 3 };

export function weakest(statuses: Status[]): Status {
  return [...statuses].sort((a, b) => RANK[b] - RANK[a])[0] ?? "unverified";
}

interface Row {
  day: string;
  [key: string]: string | number | null;
}

/** One row per day. A day with no value keeps a null, and the line breaks there. */
export function trendRows(series: TrendSeries[]): Row[] {
  const rows = new Map<string, Row>();
  for (const one of series) {
    for (const point of one.points) {
      const row = rows.get(point.day) ?? { day: point.day };
      row[one.key] = point.figure.value;
      row[`${one.key}:status`] = point.figure.status;
      row[`${one.key}:reason`] = point.figure.reason;
      rows.set(point.day, row);
    }
  }
  return [...rows.values()].sort((a, b) => a.day.localeCompare(b.day));
}

interface DotProps {
  cx?: number;
  cy?: number;
  index?: number;
  payload?: Row;
}

/**
 * Only a day that is not verified gets a mark, so exceptions stand out on a quiet line.
 * The mark is hollow, in the shape of its lamp. A verified day is just the line.
 */
function statusDot(key: string, slot: number) {
  return function StatusDot({ cx, cy, index, payload }: DotProps) {
    const status = payload?.[`${key}:status`] as Status | undefined;
    const empty = <g key={`${key}-${index}`} />;
    if (cx === undefined || cy === undefined || payload?.[key] === null) return empty;
    if (status === undefined || status === "verified") return empty;
    if (status === "mismatch") {
      return (
        <path
          key={`${key}-${index}`}
          d={`M${cx} ${cy - 6} ${cx + 6} ${cy} ${cx} ${cy + 6} ${cx - 6} ${cy}Z`}
          fill="var(--card)"
          stroke="var(--mismatch)"
          strokeWidth={2}
        />
      );
    }
    return (
      <circle
        key={`${key}-${index}`}
        cx={cx}
        cy={cy}
        r={4.5}
        fill="var(--card)"
        stroke={`var(--series-${slot})`}
        strokeWidth={2}
        strokeDasharray={status === "stale" ? "2 2" : undefined}
      />
    );
  };
}

interface TipProps {
  active?: boolean;
  label?: string | number;
  payload?: readonly { payload?: Row }[];
  series: TrendSeries[];
  unit: Figure["unit"];
}

function Tip({ active, label, payload, series, unit }: TipProps) {
  const row = payload?.[0]?.payload;
  if (!active || row === undefined || label === undefined) return null;
  return (
    <div className="tip">
      <p className="tip__day">{formatDay(String(label))}</p>
      {series.map((one) => {
        const value = row[one.key];
        const status = (row[`${one.key}:status`] ?? "unverified") as Status;
        return (
          <div key={one.key} className="tip__row">
            <span className={`tip__key tip__key--${one.slot}`} aria-hidden="true" />
            <span className="tip__value mono">
              {typeof value === "number" ? formatValue(value, unit) : "no data"}
            </span>
            <span className="tip__name">{one.name}</span>
            <Lamp kind={STATUS_LAMP[status]} />
            {status !== "verified" && (
              <span className="tip__reason">{String(row[`${one.key}:reason`] ?? "")}</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

interface EndLabelProps {
  x?: number | string;
  y?: number | string;
  index?: number;
}

interface TrendProps {
  title: string;
  /** Says the unit, the time zone, and gross or net where money is drawn. */
  note: string;
  unit: Figure["unit"];
  series: TrendSeries[];
  /** A flow starts at zero. A level, such as followers, is drawn around its own range. */
  fromZero?: boolean;
}

export function Trend({ title, note, unit, series, fromZero = true }: TrendProps) {
  const titleId = useId();
  const rows = trendRows(series);
  const many = series.length > 1;
  const last = rows.length - 1;
  const values = rows.flatMap((row) =>
    series.map((one) => row[one.key]).filter((value) => typeof value === "number"),
  );
  const digits = fromZero ? 1 : tickDigits(Math.min(...values), Math.max(...values));

  return (
    <figure className={`trend${many ? " trend--wide" : ""}`} aria-labelledby={titleId}>
      <figcaption>
        <h3 id={titleId}>{title}</h3>
        <p className="muted">{note}</p>
        {many && (
          <ul className="trend__legend">
            {series.map((one) => (
              <li key={one.key}>
                <span className={`tip__key tip__key--${one.slot}`} aria-hidden="true" />
                {one.name}
              </li>
            ))}
          </ul>
        )}
      </figcaption>
      {rows.length === 0 ? (
        <p className="state state--empty">No day in this period has a figure yet.</p>
      ) : (
        <div className="trend__plot">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={rows} margin={{ top: 8, right: many ? 44 : 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis
                dataKey="day"
                tickFormatter={(day: string) => formatDayShort(day)}
                tick={{ fill: "var(--muted)", fontSize: 12 }}
                tickLine={false}
                axisLine={{ stroke: "var(--line)" }}
                interval="preserveStartEnd"
                minTickGap={28}
              />
              <YAxis
                width={56}
                domain={fromZero ? [0, "auto"] : ["auto", "auto"]}
                tickFormatter={(value: number) => formatCompact(value, unit, digits)}
                tick={{ fill: "var(--muted)", fontSize: 12 }}
                tickLine={false}
                axisLine={false}
                tickCount={4}
              />
              <Tooltip
                cursor={{ stroke: "var(--control)", strokeWidth: 1 }}
                isAnimationActive={false}
                content={(props) => (
                  <Tip
                    active={props.active}
                    label={props.label}
                    payload={props.payload as TipProps["payload"]}
                    series={series}
                    unit={unit}
                  />
                )}
              />
              {series.map((one) => (
                <Line
                  key={one.key}
                  type="linear"
                  dataKey={one.key}
                  name={one.name}
                  stroke={`var(--series-${one.slot})`}
                  strokeWidth={2}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  connectNulls={false}
                  isAnimationActive={false}
                  dot={statusDot(one.key, one.slot)}
                  activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }}
                  label={
                    many
                      ? ({ x, y, index }: EndLabelProps) =>
                          index === last && typeof x === "number" && typeof y === "number" ? (
                            <text
                              x={x + 8}
                              y={y}
                              dy={4}
                              fontSize={12}
                              fill="var(--muted)"
                            >
                              {one.name}
                            </text>
                          ) : (
                            <g />
                          )
                      : undefined
                  }
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      <details className="trend__table">
        <summary>Show as a table</summary>
        <TableWrap label={`${title}, as a table`}>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Day</th>
                {series.map((one) => (
                  <th key={one.key} scope="col" className="num">
                    {one.name}
                  </th>
                ))}
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const worst = weakest(
                  series.map((one) => (row[`${one.key}:status`] ?? "unverified") as Status),
                );
                return (
                  <tr key={row.day}>
                    <th scope="row">{formatDay(row.day)}</th>
                    {series.map((one) => {
                      const value = row[one.key];
                      return (
                        <td key={one.key} className="num mono">
                          {typeof value === "number" ? formatValue(value, unit) : "no data"}
                        </td>
                      );
                    })}
                    <td>
                      <Lamp kind={STATUS_LAMP[worst]} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableWrap>
      </details>
    </figure>
  );
}
