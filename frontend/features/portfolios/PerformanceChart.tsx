"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { niceTicks } from "@/features/analytics/TrendChart";

/**
 * Cumulative return of the portfolio and its benchmark, as plain SVG.
 *
 * Two series in the first two categorical slots, stepped for the dark panel and validated
 * together against it (#338ced / #e76624: CVD ΔE 27.5, normal-vision ΔE 33.3, both ≥ 3:1). The
 * benchmark line is also dashed, so the pair never relies on colour alone; a legend names both
 * and each line is labelled at its end. One y-axis (percent since the start). Days without a
 * benchmark value break that line instead of being interpolated. A crosshair tooltip follows the
 * pointer and, with keyboard focus, the arrow keys; the table view lists every day.
 */

export const PORTFOLIO_COLOR = "#338ced";
export const BENCHMARK_COLOR = "#e76624";
const SURFACE = "var(--color-panel)";
const HEIGHT = 260;
const MARGIN = { top: 16, right: 96, bottom: 34, left: 60 };
const FALLBACK_WIDTH = 720;
const LABEL_GAP = 14;

export type PerformanceChartPoint = {
  date: string;
  portfolio: number;
  benchmark: number | null;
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

function runs(values: readonly (number | null)[]): number[][] {
  const result: number[][] = [];
  let current: number[] = [];
  values.forEach((value, index) => {
    if (value === null) {
      if (current.length) result.push(current);
      current = [];
    } else {
      current.push(index);
    }
  });
  if (current.length) result.push(current);
  return result;
}

export function PerformanceChart({
  points,
  benchmarkName,
  formatValue,
}: {
  points: readonly PerformanceChartPoint[];
  benchmarkName: string | null;
  formatValue: (value: number) => string;
}) {
  const { ref, width } = useMeasuredWidth();
  const [active, setActive] = useState<number | null>(null);

  const benchmarkValues = points.map((point) => point.benchmark);
  const hasBenchmark = benchmarkName !== null && benchmarkValues.some((value) => value !== null);
  const all = [
    ...points.map((point) => point.portfolio),
    ...(hasBenchmark ? benchmarkValues.filter((value): value is number => value !== null) : []),
  ];
  const ticks = niceTicks(Math.min(...all), Math.max(...all));
  const yMin = ticks[0]!;
  const yMax = ticks[ticks.length - 1]!;
  const plotWidth = Math.max(width - MARGIN.left - MARGIN.right, 80);
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const step = points.length > 1 ? plotWidth / (points.length - 1) : 0;
  const x = (index: number) => MARGIN.left + (points.length > 1 ? index * step : plotWidth / 2);
  const y = (value: number) => MARGIN.top + plotHeight - ((value - yMin) / (yMax - yMin)) * plotHeight;
  const labelEvery = Math.max(1, Math.ceil(points.length / Math.max(1, Math.floor(plotWidth / 90))));
  const last = points.length - 1;

  // End labels: nudge apart when the two lines finish close together.
  const portfolioEnd = y(points[last]!.portfolio);
  const lastBenchmark = [...benchmarkValues].reverse().find((value) => value !== null) ?? null;
  const benchmarkEnd = hasBenchmark && lastBenchmark !== null ? y(lastBenchmark) : null;
  let portfolioLabelY = portfolioEnd;
  let benchmarkLabelY = benchmarkEnd;
  if (benchmarkLabelY !== null && Math.abs(portfolioLabelY - benchmarkLabelY) < LABEL_GAP) {
    const middle = (portfolioLabelY + benchmarkLabelY) / 2;
    const upper = portfolioLabelY <= benchmarkLabelY;
    portfolioLabelY = middle + (upper ? -LABEL_GAP / 2 : LABEL_GAP / 2);
    benchmarkLabelY = middle + (upper ? LABEL_GAP / 2 : -LABEL_GAP / 2);
  }

  const activePoint = active === null ? null : points[active];

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const position = event.clientX - bounds.left - MARGIN.left;
    const index = points.length > 1 ? Math.round(position / step) : 0;
    setActive(Math.min(last, Math.max(0, index)));
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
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

  const describe = (point: PerformanceChartPoint) =>
    `${point.date}: portfolio ${formatValue(point.portfolio)}` +
    (hasBenchmark
      ? `, ${benchmarkName} ${point.benchmark === null ? "no price" : formatValue(point.benchmark)}`
      : "");

  const tooltipLeft = active === null ? 0 : Math.min(Math.max(x(active), 100), width - 100);

  return (
    <div className="space-y-3">
      <ul aria-label="Legend" className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted">
        <li className="inline-flex items-center gap-2">
          <svg aria-hidden width="22" height="8">
            <line x1="1" x2="21" y1="4" y2="4" stroke={PORTFOLIO_COLOR} strokeWidth={2} strokeLinecap="round" />
          </svg>
          Portfolio (time-weighted)
        </li>
        {hasBenchmark ? (
          <li className="inline-flex items-center gap-2">
            <svg aria-hidden width="22" height="8">
              <line
                x1="1"
                x2="21"
                y1="4"
                y2="4"
                stroke={BENCHMARK_COLOR}
                strokeWidth={2}
                strokeDasharray="5 3"
                strokeLinecap="round"
              />
            </svg>
            {benchmarkName} (benchmark)
          </li>
        ) : null}
      </ul>
      <div
        ref={ref}
        role="group"
        tabIndex={0}
        aria-label="Cumulative return chart. Use the left and right arrow keys to read each day; the table view lists every value."
        onKeyDown={onKeyDown}
        onFocus={() => setActive((current) => current ?? last)}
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
                {formatValue(tick)}
              </text>
            </g>
          ))}
          {points.map((point, index) =>
            index % labelEvery === 0 || index === last ? (
              <text
                key={point.date}
                x={x(index)}
                y={HEIGHT - 12}
                textAnchor={points.length === 1 ? "middle" : index === 0 ? "start" : index === last ? "end" : "middle"}
                fill="var(--color-faint)"
                fontSize={11}
              >
                {point.date}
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
          {hasBenchmark
            ? runs(benchmarkValues).map((run) => (
                <polyline
                  key={`b${run[0]}`}
                  points={run.map((index) => `${x(index)},${y(benchmarkValues[index]!)}`).join(" ")}
                  fill="none"
                  stroke={BENCHMARK_COLOR}
                  strokeWidth={2}
                  strokeDasharray="5 3"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              ))
            : null}
          <polyline
            points={points.map((point, index) => `${x(index)},${y(point.portfolio)}`).join(" ")}
            fill="none"
            stroke={PORTFOLIO_COLOR}
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
          <text x={x(last) + 8} y={portfolioLabelY} dy="0.32em" fill="var(--color-ink)" fontSize={12}>
            Portfolio
          </text>
          {hasBenchmark && benchmarkLabelY !== null ? (
            <text x={x(last) + 8} y={benchmarkLabelY} dy="0.32em" fill="var(--color-ink)" fontSize={12}>
              {benchmarkName}
            </text>
          ) : null}
          {activePoint ? (
            <>
              <circle
                cx={x(active!)}
                cy={y(activePoint.portfolio)}
                r={5}
                fill={PORTFOLIO_COLOR}
                stroke={SURFACE}
                strokeWidth={2}
              />
              {hasBenchmark && activePoint.benchmark !== null ? (
                <circle
                  cx={x(active!)}
                  cy={y(activePoint.benchmark)}
                  r={5}
                  fill={BENCHMARK_COLOR}
                  stroke={SURFACE}
                  strokeWidth={2}
                />
              ) : null}
            </>
          ) : null}
        </svg>
        {activePoint ? (
          <div
            className="pointer-events-none absolute top-0 -translate-x-1/2 rounded-sm border border-line-strong bg-raised px-3 py-2 text-xs shadow-sm"
            style={{ left: tooltipLeft }}
          >
            <p className="text-muted">{activePoint.date}</p>
            <p className="tabular-nums text-ink">Portfolio {formatValue(activePoint.portfolio)}</p>
            {hasBenchmark ? (
              <p className="tabular-nums text-ink">
                {benchmarkName}{" "}
                {activePoint.benchmark === null ? "no price" : formatValue(activePoint.benchmark)}
              </p>
            ) : null}
          </div>
        ) : null}
        <p aria-live="polite" className="sr-only">
          {activePoint ? describe(activePoint) : ""}
        </p>
      </div>
    </div>
  );
}
