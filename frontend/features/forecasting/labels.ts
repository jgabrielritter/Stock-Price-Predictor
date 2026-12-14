import type { ForecastTarget, ForecastVerdict } from "@/lib/api/client";
import { formatCurrencyCompact, formatSignedPercent } from "@/lib/format";

export const TARGETS = ["revenue", "net_income", "log_return"] as const satisfies readonly ForecastTarget[];

export const TARGET_LABELS: Record<ForecastTarget, string> = {
  revenue: "Revenue",
  net_income: "Net income",
  log_return: "Return",
};

export const TARGET_TITLES: Record<ForecastTarget, string> = {
  revenue: "Quarterly revenue of a company, from its SEC filings",
  net_income: "Quarterly net income of a company, from its SEC filings",
  log_return: "The log return of a security over a number of trading days",
};

export const SERIES_LABELS: Record<string, string> = {
  holt_winters: "Holt-Winters",
  ridge_seasonal_lags: "Ridge on seasonal lags",
  seasonal_naive: "Seasonal naive",
  seasonal_naive_drift: "Seasonal naive with drift",
  ridge_momentum: "Ridge on momentum",
  zero_return: "Zero return (random walk)",
  historical_mean: "Historical mean",
};

export function seriesLabel(name: string): string {
  return SERIES_LABELS[name] ?? name;
}

export const VERDICT_LABELS: Record<ForecastVerdict, string> = {
  beats_baselines: "Beats its baselines",
  does_not_beat_baseline: "Does not beat a baseline",
  not_enough_evaluation: "Not enough evaluation",
};

export const VERDICT_TONES: Record<ForecastVerdict, "ok" | "warn"> = {
  beats_baselines: "ok",
  does_not_beat_baseline: "warn",
  not_enough_evaluation: "warn",
};

/** USD for fundamentals; a log return as a signed percent (0.0123 → "+1.23%"). */
export function valueFormatter(target: ForecastTarget): (value: number | null | undefined) => string {
  return target === "log_return" ? (value) => formatSignedPercent(value, 2) : (value) => formatCurrencyCompact(value);
}

export function horizonLabel(horizon: number, unit: "quarters" | "trading_days"): string {
  if (unit === "quarters") return horizon === 1 ? "1 quarter" : `${horizon} quarters`;
  return `${horizon} trading days`;
}
