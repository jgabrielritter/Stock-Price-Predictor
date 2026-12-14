import { describe, expect, it } from "vitest";

import {
  MISSING,
  formatCount,
  formatCurrencyCompact,
  formatDateTime,
  formatMilliseconds,
  formatMultiple,
  formatMoney,
  formatPercent,
  formatPrice,
  formatQuantity,
  formatSignedMoney,
  formatSignedPercent,
  parseDecimal,
} from "@/lib/format";

describe("formatters", () => {
  it("never render missing values as zero", () => {
    for (const format of [formatCount, formatPercent, formatMultiple, formatCurrencyCompact, formatMilliseconds]) {
      expect(format(null)).toBe(MISSING);
      expect(format(undefined)).toBe(MISSING);
      expect(format(Number.NaN)).toBe(MISSING);
    }
    expect(formatDateTime(null)).toBe(MISSING);
    expect(formatDateTime("not a date")).toBe(MISSING);
  });

  it("format ratios stored as fractions", () => {
    expect(formatPercent(0.253)).toBe("25.3%");
    expect(formatPercent(-0.05)).toBe("-5.0%");
    expect(formatMultiple(1.5)).toBe("1.50×");
  });

  it("format counts, currency and durations", () => {
    expect(formatCount(1234567)).toBe("1,234,567");
    expect(formatCurrencyCompact(1_234_500_000)).toBe("$1.23B");
    expect(formatCurrencyCompact(-2_500_000)).toBe("-$2.50M");
    expect(formatMilliseconds(2.345)).toBe("2.3 ms");
    expect(formatMilliseconds(57.4)).toBe("57 ms");
  });

  it("show timestamps in UTC", () => {
    expect(formatDateTime("2026-12-09T20:26:53.311Z")).toBe("2026-12-09 20:26 UTC");
    expect(formatDateTime("2026-12-09T15:00:00-05:00")).toBe("2026-12-09 20:00 UTC");
  });
});

describe("portfolio formatters", () => {
  it("parse exact decimal strings for display only, keeping missing values missing", () => {
    expect(parseDecimal("10495.000000")).toBe(10495);
    expect(parseDecimal("-0.0005")).toBe(-0.0005);
    expect(parseDecimal(null)).toBeNull();
    expect(parseDecimal("")).toBeNull();
    expect(parseDecimal("abc")).toBeNull();
  });

  it("format money, signed gains, returns, quantities and prices", () => {
    expect(formatMoney(9290)).toBe("$9,290.00");
    expect(formatMoney(-4)).toBe("-$4.00");
    expect(formatSignedMoney(47.5)).toBe("+$47.50");
    expect(formatSignedMoney(-51)).toBe("-$51.00");
    expect(formatSignedMoney(0)).toBe("$0.00");
    expect(formatSignedPercent(0.0945)).toBe("+9.45%");
    expect(formatSignedPercent(-0.0005)).toBe("-0.05%");
    expect(formatQuantity(10)).toBe("10");
    expect(formatQuantity(0.12345678)).toBe("0.12345678");
    expect(formatPrice(108.9)).toBe("$108.90");
    expect(formatPrice(0.123456)).toBe("$0.123456");
    for (const format of [formatMoney, formatSignedMoney, formatSignedPercent, formatQuantity, formatPrice]) {
      expect(format(null)).toBe(MISSING);
    }
  });
});
