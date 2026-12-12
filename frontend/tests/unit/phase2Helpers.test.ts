import { describe, expect, it } from "vitest";

import {
  derivationLabel,
  fiscalLabel,
  ingestionStatus,
  periodLabel,
} from "@/features/companies/labels";
import { ingestionLabel, retrievalHealthLabel } from "@/features/system/status";
import { MISSING, formatDate, formatExact, formatFactValue, formatSeconds } from "@/lib/format";

import { secSource } from "../utils";

describe("ingestion labels", () => {
  it("only calls a source ready when it is configured", () => {
    const status = secSource.status;
    expect(ingestionLabel({ ...status, ingestion: "ready", configuration: "complete" })).toEqual({
      tone: "ok",
      label: "Ingestion ready",
    });
    expect(ingestionLabel({ ...status, ingestion: "ready", configuration: "incomplete" }).label).toBe(
      "Ingestion needs configuration",
    );
    expect(ingestionLabel({ ...status, ingestion: "disabled" }).label).toBe("Ingestion disabled");
    expect(ingestionLabel({ ...status, ingestion: "not_implemented" }).label).toBe(
      "Ingestion not built yet",
    );
  });

  it("maps retrieval health", () => {
    expect(retrievalHealthLabel("unknown")).toEqual({ tone: "planned", label: "No completed run" });
    expect(retrievalHealthLabel("degraded").tone).toBe("warn");
    expect(retrievalHealthLabel("failing").tone).toBe("fail");
    expect(ingestionStatus(null).label).toBe("Never ingested");
  });
});

describe("fact formatting", () => {
  it("formats values in their own unit and never turns missing into zero", () => {
    expect(formatFactValue(421_500_000, "USD")).toBe("$421.50M");
    expect(formatFactValue(-2_500_000, "EUR")).toBe("-€2.50M");
    expect(formatFactValue(1.24, "USD/shares")).toBe("$1.24/share");
    expect(formatFactValue(15_500_000, "shares")).toBe("15,500,000 shares");
    expect(formatFactValue(12, "Store")).toBe("12 Store");
    expect(formatFactValue(null, "USD")).toBe(MISSING);
    expect(formatExact(421_500_000)).toBe("421,500,000");
    expect(formatExact(0.125)).toBe("0.125");
  });

  it("formats dates and durations", () => {
    expect(formatDate("2024-09-28")).toBe("2024-09-28");
    expect(formatDate("2024-09-28T23:30:00-05:00")).toBe("2024-09-28");
    expect(formatDate("soon")).toBe(MISSING);
    expect(formatDate(null)).toBe(MISSING);
    expect(formatSeconds(0.42)).toBe("0.4 s");
    expect(formatSeconds(75)).toBe("1 min 15 s");
    expect(formatSeconds(null)).toBe(MISSING);
  });
});

describe("period labels", () => {
  it("names fiscal periods and dates", () => {
    expect(fiscalLabel({ fiscal_year: 2024, fiscal_period: "FY", frequency: "annual" })).toBe("FY2024");
    expect(fiscalLabel({ fiscal_year: 2024, fiscal_period: "Q4", frequency: "quarterly" })).toBe(
      "Q4 FY2024",
    );
    expect(fiscalLabel({ fiscal_year: 2024, fiscal_period: "Q3", frequency: "year_to_date" })).toBe(
      "Q3 FY2024 YTD",
    );
    expect(periodLabel({ period_start: null, period_end: "2024-09-28" })).toBe("at 2024-09-28");
    expect(periodLabel({ period_start: "2024-06-30", period_end: "2024-09-28" })).toBe(
      "2024-06-30 to 2024-09-28",
    );
    expect(derivationLabel("q4_from_annual_minus_ytd")).toBe("Derived: annual minus nine months");
    expect(derivationLabel("something_new")).toBe("something new");
  });
});
