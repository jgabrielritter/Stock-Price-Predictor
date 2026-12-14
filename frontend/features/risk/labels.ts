export const WINDOWS = ["60", "126", "252", "504"] as const;
export type WindowOption = (typeof WINDOWS)[number];

export const WINDOW_LABELS: Record<WindowOption, string> = {
  "60": "60 days",
  "126": "6M",
  "252": "1Y",
  "504": "2Y",
};

export const WINDOW_TITLES: Record<WindowOption, string> = {
  "60": "The last 60 daily returns, the minimum for any measure",
  "126": "The last 126 daily returns, about six months",
  "252": "The last 252 daily returns, about one year",
  "504": "The last 504 daily returns, about two years",
};

const REASONS: Record<string, string> = {
  insufficient_data: "Not enough history",
  no_risk_free_rate: "No risk-free rate for this window",
  no_benchmark_prices: "No benchmark prices",
  currency_mismatch: "Currency mismatch",
  zero_variance: "Returns do not vary",
  no_transactions: "No transactions yet",
  missing_price: "A holding is missing prices",
  negative_cash: "Cash goes below zero",
  no_capital: "Value without a deposit",
  negative_capital: "Withdrawals exceed value",
  non_positive_value: "Portfolio value reaches zero",
  no_priced_holdings: "No priced holdings",
  unclassified_holdings: "Some holdings have no sector",
};

export function reasonLabel(reason: string | null | undefined): string {
  return REASONS[reason ?? ""] ?? "Unavailable";
}

export const STATEMENT = "Historical measures; not a forecast.";
