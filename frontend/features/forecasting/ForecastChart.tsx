"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { niceTicks } from "@/features/analytics/TrendChart";
import { BENCHMARK_COLOR, PORTFOLIO_COLOR } from "@/features/portfolios/PerformanceChart";

/**
 * The input history followed by the forecast, as plain SVG.
 *
 * History is drawn in the neutral ink (it is the data, not a series). The model and one baseline
 * take the first two categorical slots, already validated together on the dark panel
 * (#338ced / #e76624: CVD ΔE 27.5, normal-vision ΔE 33.3, both ≥ 3:1); the baseline is also
 * dashed, so the pair never relies on colour alone. The model's empirical interval is a band of
 * the model hue. A divider marks where the forecast starts. One y-axis. A crosshair tooltip
 * follows the pointer and, with keyboard focus, the arrow keys; the table view lists every value.
 */

export const MODEL_COLOR = PORTFOLIO_COLOR;
export const BASELINE_COLOR = BENCHMARK_COLOR;
const HISTORY_COLOR = "var(--color-muted)";
const SURFACE = "var(--color-panel)";
const HEIGHT = 280;
const MARGIN = { top: 20, right: 24, bottom: 34, left: 72 };
const FALLBACK_WIDTH = 720;

export type ForecastChartPoint = {
  label: string;
  history: number | null;
  model: number | null;
  lower: number | null;
  upper: number | null;
  baseline: number | null;
  forecast: boolean;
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

function LegendLine({ color, dashed }: { color: string; dashed?: boolean }) {
  return (
    <svg aria-hidden width="22" height="8">
      <line
        x1="1"
        x2="21"
        y1="4"
        y2="4"
        stroke={color}
        strokeWidth={2}
        strokeDasharray={dashed ? "5 3" : undefined}
        strokeLinecap="round"
      />
    </svg>
  );
}

export function ForecastChart({
  points,
  modelName,
  baselineName,
  formatValue,
  label,
}: {
  points: readonly ForecastChartPoint[];
  modelName: string;
  baselineName: string | null;
  formatValue: (value: number) => string;
  label: string;
}) {
  const { ref, width } = useMeasuredWidth();
  const [active, setActive] = useState<number | null>(null);

  const values = points.flatMap((p) => [p.history, p.model, p.lower, p.upper, p.baseline]).filter((v): v is number => v !== null);
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const yMin = ticks[0]!;
  const yMax = ticks[ticks.length - 1]!;
  const plotWidth = Math.max(width - MARGIN.left - MARGIN.right, 80);
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const last = points.length - 1;
  const step = points.length > 1 ? plotWidth / last : 0;
  const x = (index: number) => MARGIN.left + (points.length > 1 ? index * step : plotWidth / 2);
  const y = (value: number) => MARGIN.top + plotHeight - ((value - yMin) / (yMax - yMin)) * plotHeight;
  const labelEvery = Math.max(1, Math.ceil(points.length / Math.max(1, Math.floor(plotWidth / 84))));
  const firstForecast = points.findIndex((p) => p.forecast);
  const nearRightEdge = firstForecast > 0 && MARGIN.left + plotWidth - (x(firstForecast - 1) + x(firstForecast)) / 2 < 70;

  const line = (pick: (p: ForecastChartPoint) => number | null) =>
    points
      .map((p, index) => [index, pick(p)] as const)
      .filter((pair): pair is readonly [number, number] => pair[1] !== null)
      .map(([index, value]) => `${x(index)},${y(value)}`)
      .join(" ");
  const banded = points.map((p, index) => [index, p] as const).filter(([, p]) => p.lower !== null && p.upper !== null);
  const band =
    banded.length > 1
      ? [
          ...banded.map(([index, p]) => `${x(index)},${y(p.upper!)}`),
          ...[...banded].reverse().map(([index, p]) => `${x(index)},${y(p.lower!)}`),
        ].join(" ")
      : null;
  const hasBand = banded.length > 0;
  const onePointForecast = points.filter((p) => p.forecast).length === 1;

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

  const activePoint = active === null ? null : points[active]!;
  const describe = (p: ForecastChartPoint) => {
    const parts = [p.label];
    if (p.history !== null) parts.push(`actual ${formatValue(p.history)}`);
    if (p.forecast && p.model !== null) {
      parts.push(`${modelName} ${formatValue(p.model)}`);
      if (p.lower !== null && p.upper !== null) parts.push(`80% interval ${formatValue(p.lower)} to ${formatValue(p.upper)}`);
    }
    if (p.forecast && p.baseline !== null && baselineName) parts.push(`${baselineName} ${formatValue(p.baseline)}`);
    return parts.join(", ");
  };
  const tooltipLeft = active === null ? 0 : Math.min(Math.max(x(active), 120), width - 120);

  return (
    <div className="space-y-3">
      <ul aria-label="Legend" className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted">
        <li className="inline-flex items-center gap-2">
          <LegendLine color={HISTORY_COLOR} />
          Actual (as of the run)
        </li>
        <li className="inline-flex items-center gap-2">
          <LegendLine color={MODEL_COLOR} />
          {modelName} (model)
        </li>
        {hasBand ? (
          <li className="inline-flex items-center gap-2">
            <svg aria-hidden width="22" height="10">
              <rect x="1" y="1" width="20" height="8" rx="2" fill={MODEL_COLOR} fillOpacity={0.22} />
            </svg>
            80% empirical interval
          </li>
        ) : null}
        {baselineName ? (
          <li className="inline-flex items-center gap-2">
            <LegendLine color={BASELINE_COLOR} dashed />
            {baselineName} (baseline)
          </li>
        ) : null}
      </ul>
      <div
        ref={ref}
        role="group"
        tabIndex={0}
        aria-label={`${label}. Use the left and right arrow keys to read each period; the table view lists every value.`}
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
              <text x={MARGIN.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" fill="var(--color-faint)" fontSize={11} className="tabular-nums">
                {formatValue(tick)}
              </text>
            </g>
          ))}
          {firstForecast > 0 ? (
            <g>
              <line
                x1={(x(firstForecast - 1) + x(firstForecast)) / 2}
                x2={(x(firstForecast - 1) + x(firstForecast)) / 2}
                y1={MARGIN.top - 4}
                y2={MARGIN.top + plotHeight}
                stroke="var(--color-line-strong)"
                strokeDasharray="2 3"
                shapeRendering="crispEdges"
              />
              <text
                x={(x(firstForecast - 1) + x(firstForecast)) / 2 + (nearRightEdge ? -6 : 6)}
                y={MARGIN.top - 6}
                textAnchor={nearRightEdge ? "end" : "start"}
                fill="var(--color-faint)"
                fontSize={11}
              >
                Forecast
              </text>
            </g>
          ) : null}
          {points.map((p, index) =>
            (index % labelEvery === 0 && last - index >= labelEvery) || index === last ? (
              <text
                key={p.label}
                x={x(index)}
                y={HEIGHT - 12}
                textAnchor={points.length === 1 ? "middle" : index === 0 ? "start" : index === last ? "end" : "middle"}
                fill="var(--color-faint)"
                fontSize={11}
              >
                {p.label}
              </text>
            ) : null,
          )}
          {band ? <polygon points={band} fill={MODEL_COLOR} fillOpacity={0.22} stroke="none" /> : null}
          {onePointForecast
            ? banded.map(([index, p]) => (
                <g key={`w${index}`} stroke={MODEL_COLOR} strokeWidth={2} strokeLinecap="round">
                  <line x1={x(index)} x2={x(index)} y1={y(p.lower!)} y2={y(p.upper!)} strokeOpacity={0.6} />
                  <line x1={x(index) - 6} x2={x(index) + 6} y1={y(p.lower!)} y2={y(p.lower!)} strokeOpacity={0.6} />
                  <line x1={x(index) - 6} x2={x(index) + 6} y1={y(p.upper!)} y2={y(p.upper!)} strokeOpacity={0.6} />
                </g>
              ))
            : null}
          {activePoint ? (
            <line x1={x(active!)} x2={x(active!)} y1={MARGIN.top} y2={MARGIN.top + plotHeight} stroke="var(--color-line-strong)" strokeWidth={1} shapeRendering="crispEdges" />
          ) : null}
          <polyline points={line((p) => p.history)} fill="none" stroke={HISTORY_COLOR} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {baselineName ? (
            <polyline
              points={line((p) => p.baseline)}
              fill="none"
              stroke={BASELINE_COLOR}
              strokeWidth={2}
              strokeDasharray="5 3"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ) : null}
          <polyline points={line((p) => p.model)} fill="none" stroke={MODEL_COLOR} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {points.map((p, index) =>
            p.forecast ? (
              <g key={`m${index}`}>
                {baselineName && p.baseline !== null ? (
                  <circle cx={x(index)} cy={y(p.baseline)} r={4} fill={BASELINE_COLOR} stroke={SURFACE} strokeWidth={2} />
                ) : null}
                {p.model !== null ? <circle cx={x(index)} cy={y(p.model)} r={4} fill={MODEL_COLOR} stroke={SURFACE} strokeWidth={2} /> : null}
              </g>
            ) : null,
          )}
          {activePoint && activePoint.history !== null ? (
            <circle cx={x(active!)} cy={y(activePoint.history)} r={5} fill={HISTORY_COLOR} stroke={SURFACE} strokeWidth={2} />
          ) : null}
          {activePoint && activePoint.forecast && activePoint.model !== null ? (
            <circle cx={x(active!)} cy={y(activePoint.model)} r={6} fill={MODEL_COLOR} stroke={SURFACE} strokeWidth={2} />
          ) : null}
        </svg>
        {activePoint ? (
          <div
            className="pointer-events-none absolute top-0 -translate-x-1/2 whitespace-nowrap rounded-sm border border-line-strong bg-raised px-3 py-2 text-xs shadow-sm"
            style={{ left: tooltipLeft }}
          >
            <p className="text-muted">
              {activePoint.label}
              {activePoint.forecast ? " (forecast)" : ""}
            </p>
            {activePoint.history !== null ? <p className="tabular-nums text-ink">Actual {formatValue(activePoint.history)}</p> : null}
            {activePoint.forecast && activePoint.model !== null ? (
              <p className="tabular-nums text-ink">
                {modelName} {formatValue(activePoint.model)}
              </p>
            ) : null}
            {activePoint.forecast && activePoint.lower !== null && activePoint.upper !== null ? (
              <p className="tabular-nums text-muted">
                80%: {formatValue(activePoint.lower)} to {formatValue(activePoint.upper)}
              </p>
            ) : null}
            {activePoint.forecast && baselineName && activePoint.baseline !== null ? (
              <p className="tabular-nums text-ink">
                {baselineName} {formatValue(activePoint.baseline)}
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
