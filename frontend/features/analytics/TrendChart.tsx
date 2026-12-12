"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

/**
 * A single-series line chart for one metric over time, drawn as plain SVG.
 *
 * Marks follow the project's chart specification: one series in the first categorical slot
 * (validated against the dark panel surface), a 2px line, 8px markers with a 2px surface ring,
 * hairline grid and no legend (one series, named by the heading above). Periods without a value
 * break the line rather than being interpolated, and are listed with their reason in the table
 * that accompanies the chart. A crosshair tooltip follows the pointer and, when the chart has
 * keyboard focus, the arrow keys.
 */

const SERIES_COLOR = "#338ced";
const SURFACE = "var(--color-panel)";
const HEIGHT = 220;
const MARGIN = { top: 16, right: 20, bottom: 34, left: 64 };
const FALLBACK_WIDTH = 640;

export type TrendPoint = {
  label: string;
  value: number | null;
  /** Text shown in the tooltip: the formatted value, or why there is none. */
  display: string;
};

function useMeasuredWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

/** Round tick values covering [min, max], always including zero. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  const low = Math.min(0, min);
  const high = Math.max(0, max);
  if (low === high) return [0, 1];
  const rough = (high - low) / count;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((factor) => factor * magnitude).find((candidate) => candidate >= rough) ?? rough;
  const start = Math.floor(low / step) * step;
  const ticks: number[] = [];
  for (let tick = start; tick <= high + step * 1e-9; tick += step) ticks.push(Number(tick.toPrecision(12)));
  if (ticks[ticks.length - 1]! < high) ticks.push(Number((ticks[ticks.length - 1]! + step).toPrecision(12)));
  return ticks;
}

/** Consecutive runs of points with values; a gap ends a run. */
function segments(points: readonly TrendPoint[]): number[][] {
  const runs: number[][] = [];
  let current: number[] = [];
  points.forEach((point, index) => {
    if (point.value === null) {
      if (current.length) runs.push(current);
      current = [];
    } else {
      current.push(index);
    }
  });
  if (current.length) runs.push(current);
  return runs;
}

export function TrendChart({
  title,
  points,
  formatTick,
}: {
  title: string;
  points: readonly TrendPoint[];
  formatTick: (value: number) => string;
}) {
  const { ref, width } = useMeasuredWidth();
  const [active, setActive] = useState<number | null>(null);
  const values = points.flatMap((point) => (point.value === null ? [] : [point.value]));

  if (values.length === 0) {
    return <p className="text-sm text-muted">No period has a value to plot.</p>;
  }

  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const yMin = ticks[0]!;
  const yMax = ticks[ticks.length - 1]!;
  const plotWidth = Math.max(width - MARGIN.left - MARGIN.right, 80);
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const step = points.length > 1 ? plotWidth / (points.length - 1) : 0;
  const x = (index: number) => MARGIN.left + (points.length > 1 ? index * step : plotWidth / 2);
  const y = (value: number) => MARGIN.top + plotHeight - ((value - yMin) / (yMax - yMin)) * plotHeight;
  const labelEvery = Math.max(1, Math.ceil(points.length / Math.max(1, Math.floor(plotWidth / 72))));

  const activePoint = active === null ? null : points[active];

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const position = event.clientX - bounds.left - MARGIN.left;
    const index = points.length > 1 ? Math.round(position / step) : 0;
    setActive(Math.min(points.length - 1, Math.max(0, index)));
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const last = points.length - 1;
    const moves: Record<string, number> = {
      ArrowLeft: Math.max(0, (active ?? 0) - 1),
      ArrowRight: Math.min(last, (active ?? -1) + 1),
      Home: 0,
      End: last,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setActive(next);
  }

  const tooltipLeft = active === null ? 0 : Math.min(Math.max(x(active), 90), width - 90);

  return (
    <div
      ref={ref}
      role="group"
      tabIndex={0}
      aria-label={`${title} trend chart. Use the left and right arrow keys to read each period; the table below lists every value.`}
      onKeyDown={onKeyDown}
      onFocus={() => setActive((current) => current ?? points.length - 1)}
      onBlur={() => setActive(null)}
      className="relative rounded-sm focus-visible:outline-2 focus-visible:outline-ok-soft"
    >
      <svg
        aria-hidden
        width={width}
        height={HEIGHT}
        className="block max-w-full touch-none select-none"
        onPointerMove={onPointerMove}
        onPointerLeave={() => setActive(null)}
      >
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={MARGIN.left}
              x2={MARGIN.left + plotWidth}
              y1={y(tick)}
              y2={y(tick)}
              stroke={tick === 0 ? "var(--color-line-strong)" : "var(--color-line)"}
              strokeWidth={1}
              shapeRendering="crispEdges"
            />
            <text
              x={MARGIN.left - 8}
              y={y(tick)}
              dy="0.32em"
              textAnchor="end"
              fill="var(--color-faint)"
              fontSize={11}
              className="tabular-nums"
            >
              {formatTick(tick)}
            </text>
          </g>
        ))}
        {points.map((point, index) =>
          index % labelEvery === 0 || index === points.length - 1 ? (
            <text
              key={point.label}
              x={x(index)}
              y={HEIGHT - 12}
              textAnchor={
                points.length === 1 ? "middle" : index === 0 ? "start" : index === points.length - 1 ? "end" : "middle"
              }
              fill="var(--color-faint)"
              fontSize={11}
            >
              {point.label}
            </text>
          ) : null,
        )}
        {activePoint ? (
          <line
            x1={x(active!)}
            x2={x(active!)}
            y1={MARGIN.top}
            y2={MARGIN.top + plotHeight}
            stroke="var(--color-line-strong)"
            strokeWidth={1}
            shapeRendering="crispEdges"
          />
        ) : null}
        {segments(points).map((run) => (
          <polyline
            key={run[0]}
            points={run.map((index) => `${x(index)},${y(points[index]!.value!)}`).join(" ")}
            fill="none"
            stroke={SERIES_COLOR}
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}
        {points.map((point, index) =>
          point.value === null ? null : (
            <circle
              key={point.label}
              cx={x(index)}
              cy={y(point.value)}
              r={index === active ? 5 : 4}
              fill={SERIES_COLOR}
              stroke={SURFACE}
              strokeWidth={2}
            />
          ),
        )}
      </svg>
      {activePoint ? (
        <div
          className="pointer-events-none absolute top-0 -translate-x-1/2 rounded-sm border border-line-strong bg-raised px-3 py-2 text-xs shadow-sm"
          style={{ left: tooltipLeft }}
        >
          <p className="text-muted">{activePoint.label}</p>
          <p className="font-medium tabular-nums text-ink">{activePoint.display}</p>
        </div>
      ) : null}
      <p aria-live="polite" className="sr-only">
        {activePoint ? `${activePoint.label}: ${activePoint.display}` : ""}
      </p>
    </div>
  );
}
