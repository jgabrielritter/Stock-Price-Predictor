/**
 * Pure mappings from company API values to display text. No values are computed here: every
 * number shown comes from the API unchanged.
 */

import type { Tone } from "@/components/ui/StatusIndicator";
import type { CompanySummary, NormalizedFact, StatementAvailability } from "@/lib/api/client";

import type { DisplayStatus } from "../system/status";

export const STATEMENT_LABELS: Record<StatementAvailability["statement"], string> = {
  income_statement: "Income statement",
  balance_sheet: "Balance sheet",
  cash_flow_statement: "Cash flow statement",
};

export const FREQUENCY_LABELS: Record<NormalizedFact["frequency"], string> = {
  annual: "Annual",
  quarterly: "Quarterly",
  year_to_date: "Year to date",
  point_in_time: "Point in time",
};

const DERIVATION_LABELS: Record<string, string> = {
  reported: "Reported",
  quarter_from_ytd_difference: "Derived: year-to-date difference",
  q4_from_annual_minus_ytd: "Derived: annual minus nine months",
  gross_profit_from_revenue_minus_cost: "Derived: revenue minus cost of revenue",
  free_cash_flow_from_ocf_minus_capex: "Derived: operating cash flow minus capex",
  ttm_sum_of_four_quarters: "Trailing twelve months: sum of four quarters",
};

export function derivationLabel(derivation: string): string {
  return DERIVATION_LABELS[derivation] ?? derivation.replaceAll("_", " ");
}

const OBSERVATION_STATUS: Record<NormalizedFact["validation_status"], DisplayStatus> = {
  valid: { tone: "ok", label: "Valid" },
  warning: { tone: "warn", label: "Warning" },
  invalid: { tone: "fail", label: "Invalid" },
};

export function observationStatus(status: NormalizedFact["validation_status"]): DisplayStatus {
  return OBSERVATION_STATUS[status];
}

const INGESTION_STATUS: Record<NonNullable<CompanySummary["last_ingestion_status"]>, DisplayStatus> =
  {
    succeeded: { tone: "ok", label: "Succeeded" },
    partial: { tone: "warn", label: "Partial" },
    failed: { tone: "fail", label: "Failed" },
  };

export function ingestionStatus(status: CompanySummary["last_ingestion_status"]): DisplayStatus {
  return status ? INGESTION_STATUS[status] : { tone: "planned", label: "Never ingested" };
}

const CHECK_TONE: Record<"passed" | "warning" | "failed", Tone> = {
  passed: "ok",
  warning: "warn",
  failed: "fail",
};

export function checkTone(status: "passed" | "warning" | "failed"): Tone {
  return CHECK_TONE[status];
}

/** "FY2024", "Q3 FY2024" or "Q3 FY2024 YTD". */
export function fiscalLabel(fact: Pick<NormalizedFact, "fiscal_year" | "fiscal_period" | "frequency">): string {
  const year = `FY${fact.fiscal_year}`;
  if (fact.fiscal_period === "FY") return year;
  return `${fact.fiscal_period} ${year}${fact.frequency === "year_to_date" ? " YTD" : ""}`;
}

/** "2023-10-01 to 2024-09-28", or "at 2024-09-28" for balance-sheet instants. */
export function periodLabel(fact: Pick<NormalizedFact, "period_start" | "period_end">): string {
  return fact.period_start ? `${fact.period_start} to ${fact.period_end}` : `at ${fact.period_end}`;
}

export function secCikUrl(cik: string): string {
  return `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}`;
}
