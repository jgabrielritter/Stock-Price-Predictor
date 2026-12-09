/**
 * Display formatting. Every number shown in the UI goes through these functions so units,
 * negatives and missing values are rendered consistently. Missing values render as an em dash
 * and are never shown as zero.
 */

export const MISSING = "—";
const LOCALE = "en-US";

type Maybe<T> = T | null | undefined;

const isMissing = (value: Maybe<number>): value is null | undefined =>
  value === null || value === undefined || Number.isNaN(value);

export function formatCount(value: Maybe<number>): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 0 }).format(value);
}

/** Ratios are stored as decimal fractions: 0.253 → "25.3%". */
export function formatPercent(value: Maybe<number>, fractionDigits = 1): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "percent",
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
    signDisplay: "negative",
  }).format(value);
}

/** Multiples such as a current ratio: 1.5 → "1.50×". */
export function formatMultiple(value: Maybe<number>, fractionDigits = 2): string {
  if (isMissing(value)) return MISSING;
  return `${value.toFixed(fractionDigits)}×`;
}

/** Currency with compact magnitudes and two decimals: 1_234_500_000 → "$1.23B", -2_500_000 → "-$2.50M". */
export function formatCurrencyCompact(value: Maybe<number>, currency = "USD"): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatMilliseconds(value: Maybe<number>): string {
  if (isMissing(value)) return MISSING;
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ms`;
}

/** Timestamps are shown in UTC so every viewer sees the same value as the API and exports. */
export function formatDateTime(iso: Maybe<string>): string {
  if (!iso) return MISSING;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return MISSING;
  return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}
