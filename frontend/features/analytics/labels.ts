/**
 * Pure mappings from analytics API values to display text. Nothing is calculated here: every
 * number comes from the API unchanged, and missing values are never shown as zero.
 */

import type { Tone } from "@/components/ui/StatusIndicator";
import type {
  AnalyticsView,
  DisplayFormat,
  MetricInputValue,
  MetricResult,
  StatementCell,
  StatementKey,
  StatementTable,
} from "@/lib/api/client";
import {
  MISSING,
  formatCurrencyCompact,
  formatExact,
  formatMultiple,
  formatPercent,
} from "@/lib/format";

export const VIEW_LABELS: Record<AnalyticsView, string> = {
  annual: "Annual",
  quarterly: "Quarterly",
  ttm: "Trailing twelve months",
};

export const VIEW_SHORT_LABELS: Record<AnalyticsView, string> = {
  annual: "Annual",
  quarterly: "Quarterly",
  ttm: "TTM",
};

export const VIEWS: readonly AnalyticsView[] = ["annual", "quarterly", "ttm"];

export const STATEMENT_KEYS: readonly StatementKey[] = [
  "income_statement",
  "balance_sheet",
  "cash_flow_statement",
];

export const METRIC_CATEGORY_LABELS: Record<string, string> = {
  profitability: "Profitability",
  liquidity: "Liquidity",
  leverage: "Leverage",
  efficiency: "Efficiency",
  growth: "Growth",
  cash_flow: "Cash flow",
};

export const METRIC_CATEGORY_ORDER = Object.keys(METRIC_CATEGORY_LABELS);

/** A metric value in its display format: 0.4033 → "40.3%", 1.5 → "1.50×", currency compact. */
export function formatMetricValue(
  value: number | null | undefined,
  format: DisplayFormat,
  currency: string | null,
): string {
  if (format === "percent") return formatPercent(value);
  if (format === "multiple") return formatMultiple(value);
  return currency ? formatCurrencyCompact(value, currency) : formatExact(value);
}

type UnitKind = StatementTable["rows"][number]["line_item"]["unit_kind"];

/** A statement value: currency compact, per-share with two decimals, shares whole. */
export function formatStatementValue(
  value: number | null | undefined,
  unitKind: UnitKind,
  currency: string | null,
): string {
  if (value === null || value === undefined) return MISSING;
  if (unitKind === "currency") return currency ? formatCurrencyCompact(value, currency) : formatExact(value);
  if (unitKind === "currency_per_share") {
    const amount = currency
      ? new Intl.NumberFormat("en-US", {
          style: "currency",
          currency,
          minimumFractionDigits: 2,
          maximumFractionDigits: 4,
        }).format(value)
      : formatExact(value);
    return `${amount}/share`;
  }
  return formatExact(value);
}

const CELL_STATUS: Record<Exclude<StatementCell["status"], "ok">, string> = {
  unavailable: "Not reported",
  invalid: "Conflicting values",
  other_currency: "Other currency",
  not_additive: "Not summable",
};

export function cellStatusLabel(status: StatementCell["status"]): string | null {
  return status === "ok" ? null : CELL_STATUS[status];
}

const LINE_ITEM_NAMES: Record<string, string> = {
  revenue: "revenue",
  cost_of_revenue: "cost of revenue",
  gross_profit: "gross profit",
  operating_income: "operating income",
  net_income: "net income",
  total_assets: "total assets",
  current_assets: "current assets",
  current_liabilities: "current liabilities",
  total_liabilities: "total liabilities",
  stockholders_equity: "equity attributable to parent",
  short_term_debt: "short-term debt",
  long_term_debt: "long-term debt",
  total_debt: "total debt",
  cash_and_equivalents: "cash and equivalents",
  short_term_investments: "short-term investments",
  receivables: "receivables",
  inventory: "inventory",
  operating_cash_flow: "operating cash flow",
  capital_expenditures: "capital expenditures",
  free_cash_flow: "free cash flow",
};

export function lineItemName(code: string): string {
  return LINE_ITEM_NAMES[code] ?? code.replaceAll("_", " ");
}

const REASONS: Record<string, string> = {
  zero_denominator: "The denominator is zero.",
  non_positive_revenue: "Revenue is zero or negative.",
  non_positive_average_assets: "Average total assets are zero or negative.",
  non_positive_average_equity: "Average equity is zero or negative.",
  non_positive_equity: "Equity is zero or negative.",
  non_positive_assets: "Total assets are zero or negative.",
  non_positive_average_inventory: "Average inventory is zero or negative.",
  non_positive_prior_period: "The prior-period value is zero or negative, so growth is not meaningful.",
  cost_of_revenue_not_reported: "This company does not report cost of revenue or gross profit.",
  unclassified_balance_sheet: "This company does not classify its balance sheet into current and non-current.",
  inventory_not_reported: "This company does not report inventory.",
  currency_mismatch: "An input is reported only in a currency other than the reporting currency.",
};

/** A plain-language reason for a missing or not meaningful metric value. */
export function reasonText(reason: string | null): string {
  if (!reason) return "";
  const [kind, item] = reason.split(":");
  if (item !== undefined) {
    const name = lineItemName(item);
    if (kind === "missing_input") return `Missing input: ${name}. See the inputs for the period it was needed for.`;
    if (kind === "invalid_input") return `Input has conflicting values in one filing: ${name}.`;
    if (kind === "not_additive") return `${name} cannot be summed over four quarters.`;
  }
  return REASONS[reason] ?? reason.replaceAll("_", " ");
}

const METRIC_STATUS: Record<Exclude<MetricResult["status"], "ok">, { tone: Tone; label: string }> = {
  unavailable: { tone: "planned", label: "Unavailable" },
  not_meaningful: { tone: "warn", label: "Not meaningful" },
  not_applicable: { tone: "planned", label: "Not applicable" },
};

export function metricStatus(status: MetricResult["status"]): { tone: Tone; label: string } | null {
  return status === "ok" ? null : METRIC_STATUS[status];
}

/** Short cell text for a metric result: its formatted value, or a status word. */
export function metricCellText(result: MetricResult, format: DisplayFormat, currency: string | null): string {
  if (result.status === "ok") return formatMetricValue(result.value, format, currency);
  return METRIC_STATUS[result.status].label;
}

export const INPUT_ROLE_LABELS: Record<MetricInputValue["role"], string> = {
  period: "For the period",
  period_end: "At period end",
  opening_balance: "Opening balance (one year earlier)",
  prior_period: "Comparable prior period",
};

export const INPUT_STATUS_LABELS: Record<MetricInputValue["status"], string> = {
  used: "Used",
  missing: "Missing",
  invalid: "Conflicting values",
  other_currency: "Other currency",
  not_reported: "Not reported (optional)",
  not_additive: "Not summable",
};

export function periodTitle(fiscalYear: number, fiscalPeriod: string): string {
  return fiscalPeriod === "FY" ? `FY${fiscalYear}` : `${fiscalPeriod} FY${fiscalYear}`;
}
