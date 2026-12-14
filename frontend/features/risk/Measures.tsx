"use client";

import { SourceBadge } from "@/features/portfolios/PricesPanel";
import type {
  BenchmarkRef,
  ConcentrationOut,
  ReturnMeasures,
  RiskFreeRef,
  RiskMeasure,
  RiskWarning,
  RiskWindow,
} from "@/lib/api/client";
import { formatCount, formatDate, formatPercent, parseDecimal } from "@/lib/format";

import { reasonLabel, STATEMENT } from "./labels";

type Tile = {
  label: string;
  value: string | null;
  note?: string;
  reason?: string | null;
  detail?: string | null;
  title?: string;
};

const fixed = (value: string | null | undefined, digits = 2) => {
  const number = parseDecimal(value);
  return number === null ? null : number.toFixed(digits);
};
const percent = (value: string | null | undefined, digits = 1) => {
  const number = parseDecimal(value);
  return number === null ? null : formatPercent(number, digits);
};

function measureTile(
  label: string,
  measure: RiskMeasure,
  format: (value: string | null | undefined) => string | null,
  title: string,
): Tile {
  return measure.status === "available"
    ? { label, value: format(measure.value), note: `${formatCount(measure.observations)} returns`, title }
    : { label, value: null, reason: measure.reason, detail: measure.detail, title };
}

export function MeasureGrid({ tiles, label }: { tiles: Tile[]; label: string }) {
  return (
    <dl
      aria-label={label}
      className="grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-2 lg:grid-cols-4"
    >
      {tiles.map((tile) => (
        <div key={tile.label} className="bg-panel px-4 py-3" title={tile.title}>
          <dt className="text-xs text-faint">{tile.label}</dt>
          {tile.value !== null ? (
            <dd className="mt-1 text-lg font-semibold tabular-nums text-ink">{tile.value}</dd>
          ) : (
            <dd className="mt-1 text-sm font-medium text-warn">Unavailable: {reasonLabel(tile.reason).toLowerCase()}</dd>
          )}
          {tile.note ? <dd className="text-xs text-faint">{tile.note}</dd> : null}
          {tile.value === null && tile.detail ? <dd className="mt-1 text-xs text-muted">{tile.detail}</dd> : null}
        </div>
      ))}
    </dl>
  );
}

export function ReturnMeasureGrid({ measures }: { measures: ReturnMeasures }) {
  const drawdown = measures.max_drawdown;
  const downside = measures.downside;
  const downsideTile = (label: string, value: string | null, note: string | undefined, title: string): Tile =>
    downside.status === "available"
      ? { label, value, note, title }
      : { label, value: null, reason: downside.reason, detail: downside.detail, title };
  const tiles: Tile[] = [
    measureTile("Volatility (annualized)", measures.volatility, (v) => percent(v, 1),
      "Sample standard deviation of daily log returns × √252"),
    drawdown.measure.status === "available"
      ? {
          label: "Maximum drawdown",
          value: percent(drawdown.measure.value, 1),
          note: drawdown.peak_date
            ? `${formatDate(drawdown.peak_date)} to ${formatDate(drawdown.trough_date)}${drawdown.recovered_on ? `, recovered ${formatDate(drawdown.recovered_on)}` : ", not recovered"}`
            : "No fall below a prior peak",
          title: "Largest fall from a running peak to a later low",
        }
      : measureTile("Maximum drawdown", drawdown.measure, () => null, ""),
    measureTile("Sharpe ratio", measures.sharpe, (v) => fixed(v, 2),
      "Annualized mean excess return over the risk-free rate / annualized std of excess returns"),
    measureTile("Beta", measures.beta, (v) => fixed(v, 2),
      "Covariance of excess returns with the benchmark's / variance of the benchmark's"),
    measureTile("Correlation with benchmark", measures.correlation, (v) => fixed(v, 2),
      "Pearson correlation of daily simple returns"),
    downsideTile("Worst day", percent(downside.worst_day, 2),
      downside.worst_day_date ? formatDate(downside.worst_day_date) : undefined,
      "Lowest daily simple return in the window"),
    downsideTile("Worst 21 days", percent(downside.worst_21_day, 1),
      downside.worst_21_day_end ? `Ending ${formatDate(downside.worst_21_day_end)}` : undefined,
      "Lowest return over 21 consecutive observations"),
    downsideTile("5% daily quantile", percent(downside.quantile_5, 2), "Historical, not a forecast",
      "5th percentile of daily simple returns (linear interpolation)"),
  ];
  return <MeasureGrid tiles={tiles} label="Risk measures" />;
}

export function ConcentrationGrid({ concentration, label }: { concentration: ConcentrationOut; label: string }) {
  const available = concentration.status === "available";
  const tile = (name: string, value: string | null, title: string, note?: string): Tile =>
    available
      ? { label: name, value, title, note }
      : { label: name, value: null, reason: concentration.reason, detail: concentration.detail, title };
  return (
    <MeasureGrid
      label={label}
      tiles={[
        tile("HHI", fixed(concentration.hhi, 3), "Herfindahl–Hirschman index: sum of squared weights"),
        tile("Effective number", fixed(concentration.effective_n, 1), "1 / HHI: equally weighted positions with the same concentration"),
        tile("Largest weight", percent(concentration.top_1, 1), "Weight of the largest position", concentration.top_1_name ?? undefined),
        tile("Top five", percent(concentration.top_5, 1), "Combined weight of the five largest"),
      ]}
    />
  );
}

export function RiskContext({
  window,
  benchmark,
  riskFree,
  basis,
}: {
  window: RiskWindow;
  benchmark: BenchmarkRef | null;
  riskFree: RiskFreeRef;
  basis?: string | null;
}) {
  const rate = parseDecimal(riskFree.mean_annual_percent);
  return (
    <div className="space-y-2 text-sm">
      <p className="font-medium text-ink">{STATEMENT}</p>
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-faint">Window</dt>
          <dd className="text-muted">
            {window.start ? `${formatDate(window.start)} to ${formatDate(window.end)}` : "No data"} ·{" "}
            {formatCount(window.observations)} of {formatCount(window.requested_observations)} daily returns
          </dd>
        </div>
        <div>
          <dt className="text-faint">Benchmark</dt>
          <dd className="text-muted">
            {benchmark ? (
              <>
                {benchmark.symbol}
                {benchmark.basis ? ` (${benchmark.basis === "adjusted_close" ? "adjusted close" : "close only"})` : ""}{" "}
                {benchmark.source ? (
                  <SourceBadge userProvided={benchmark.source.user_provided} name={benchmark.source.source_name} />
                ) : (
                  <span className="text-warn">no prices</span>
                )}
              </>
            ) : (
              "—"
            )}
          </dd>
        </div>
        <div>
          <dt className="text-faint">Risk-free rate</dt>
          <dd className="text-muted">
            {riskFree.series}
            {rate !== null ? ` · average ${rate.toFixed(2)}%` : ""}{" "}
            {riskFree.source ? (
              <SourceBadge userProvided={riskFree.source.user_provided} name={riskFree.source.attribution ?? riskFree.source.source_name} />
            ) : (
              <span className="text-warn">none stored</span>
            )}
          </dd>
        </div>
        {basis !== undefined ? (
          <div>
            <dt className="text-faint">Prices</dt>
            <dd className="text-muted">{basis === "adjusted_close" ? "Adjusted closes" : basis === "close" ? "Unadjusted closes" : "—"}</dd>
          </div>
        ) : null}
      </dl>
    </div>
  );
}

export function RiskWarnings({ warnings }: { warnings: RiskWarning[] }) {
  if (warnings.length === 0) return null;
  return (
    <ul aria-label="Risk warnings" className="space-y-1 rounded-sm border border-warn/40 bg-warn/5 px-4 py-3 text-sm text-muted">
      {warnings.map((warning) => (
        <li key={warning.code}>{warning.message}</li>
      ))}
    </ul>
  );
}
