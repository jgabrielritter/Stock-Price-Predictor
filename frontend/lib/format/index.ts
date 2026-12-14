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
    // Both bounds are explicit: engines differ on the default minimum for compact notation.
    minimumFractionDigits: 2,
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

/** Calendar date as published (YYYY-MM-DD); never shifted by time zone. */
export function formatDate(iso: Maybe<string>): string {
  if (!iso) return MISSING;
  return /^\d{4}-\d{2}-\d{2}/.test(iso) ? iso.slice(0, 10) : MISSING;
}

/** Duration in seconds: 0.42 → "0.4 s", 75 → "1 min 15 s". */
export function formatSeconds(value: Maybe<number>): string {
  if (isMissing(value)) return MISSING;
  if (value < 60) return `${value < 10 ? value.toFixed(1) : Math.round(value)} s`;
  const minutes = Math.floor(value / 60);
  return `${minutes} min ${Math.round(value - minutes * 60)} s`;
}

/** Exact value with grouping and no rounding beyond what the number carries. */
export function formatExact(value: Maybe<number>): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 10 }).format(value);
}

/**
 * A reported value in its own unit. Currency amounts are compact ("$421.5M"), per-share amounts
 * keep two decimals ("$1.24/share"), share counts are whole numbers. Unknown units are shown
 * exactly, followed by the unit. Missing values are never shown as zero.
 */
export function formatFactValue(value: Maybe<number>, unit: string): string {
  if (isMissing(value)) return MISSING;
  if (/^[A-Z]{3}$/.test(unit)) return formatCurrencyCompact(value, unit);
  const perShare = /^([A-Z]{3})\/shares$/.exec(unit);
  if (perShare) {
    const amount = new Intl.NumberFormat(LOCALE, {
      style: "currency",
      currency: perShare[1],
      minimumFractionDigits: 2,
      maximumFractionDigits: 4,
    }).format(value);
    return `${amount}/share`;
  }
  if (unit === "shares") return `${formatCount(value)} shares`;
  return `${formatExact(value)} ${unit}`;
}

/**
 * The API sends money, quantities and returns as exact decimal strings. Convert one for display
 * only; arithmetic stays on the server. Missing or malformed values stay missing.
 */
export function parseDecimal(value: Maybe<string>): number | null {
  if (value === null || value === undefined || value.trim() === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/** Money with two decimals and grouping: 9290 → "$9,290.00", -4 → "-$4.00". */
export function formatMoney(value: Maybe<number>, currency = "USD"): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

/** Gains and losses always carry a sign: 47.5 → "+$47.50", -51 → "-$51.00", 0 → "$0.00". */
export function formatSignedMoney(value: Maybe<number>, currency = "USD"): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  }).format(value);
}

/** Returns with a sign: 0.0945 → "+9.45%". */
export function formatSignedPercent(value: Maybe<number>, fractionDigits = 2): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "percent",
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
    signDisplay: "exceptZero",
  }).format(value);
}

/** Share quantities keep up to eight decimals, without trailing zeros: "10.00000000" → "10". */
export function formatQuantity(value: Maybe<number>): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 8 }).format(value);
}

/** A unit price as stored, with at least two decimals: 108.9 → "$108.90", 0.123456 → "$0.123456". */
export function formatPrice(value: Maybe<number>, currency = "USD"): string {
  if (isMissing(value)) return MISSING;
  return new Intl.NumberFormat(LOCALE, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  }).format(value);
}
