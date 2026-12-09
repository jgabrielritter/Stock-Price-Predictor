import { describe, expect, it } from "vitest";

import {
  MISSING,
  formatCount,
  formatCurrencyCompact,
  formatDateTime,
  formatMilliseconds,
  formatMultiple,
  formatPercent,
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
