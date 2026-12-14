import { describe, expect, it } from "vitest";

import { MODULES, isActive } from "@/lib/navigation";

describe("navigation", () => {
  it("defines the nine destinations in order, each with a title and description", () => {
    expect(MODULES.map((module) => module.label)).toEqual([
      "Overview",
      "Companies",
      "Comparisons",
      "Portfolios",
      "Risk analytics",
      "Forecasting",
      "Reports",
      "Data sources",
      "Settings",
    ]);
    expect(new Set(MODULES.map((module) => module.href)).size).toBe(9);
    for (const entry of MODULES) {
      expect(entry.title).toBeTruthy();
      expect(entry.description.length).toBeGreaterThan(20);
    }
  });

  it("marks only built pages as available", () => {
    expect(MODULES.filter((module) => module.available).map((module) => module.id)).toEqual([
      "overview",
      "companies",
      "comparisons",
      "portfolios",
      "risk",
      "forecasting",
      "data-sources",
      "settings",
    ]);
  });

  it("matches active routes", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/", "/companies")).toBe(false);
    expect(isActive("/companies", "/companies/0000320193")).toBe(true);
    expect(isActive("/companies", "/comparisons")).toBe(false);
  });
});
