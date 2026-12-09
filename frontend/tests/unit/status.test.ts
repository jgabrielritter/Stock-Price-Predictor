import { describe, expect, it } from "vitest";

import { apiStatus, databaseStatus, financialDataStatus } from "@/features/system/status";
import { ApiError } from "@/lib/api/client";

import { apiHealthy, databaseHealthy, databaseUnavailable, secSource } from "../utils";

const idle = { error: null, isPending: false };

describe("status mapping", () => {
  it("reports API states", () => {
    expect(apiStatus({ ...idle, data: apiHealthy }).label).toBe("Online");
    expect(apiStatus({ error: null, isPending: true }).tone).toBe("pending");
    expect(apiStatus({ ...idle, error: new ApiError("unreachable", "x") }).label).toBe("Unreachable");
    expect(apiStatus({ ...idle, error: new ApiError("http", "x", 500) }).label).toBe("Error (HTTP 500)");
  });

  it("reports database states from the health body", () => {
    expect(databaseStatus({ ...idle, data: databaseHealthy })).toEqual({ tone: "ok", label: "Healthy" });
    expect(databaseStatus({ ...idle, data: databaseUnavailable })).toEqual({ tone: "fail", label: "Unavailable" });
    expect(databaseStatus({ ...idle, error: new ApiError("unreachable", "x") }).label).toBe(
      "Unknown (API unreachable)",
    );
  });

  it("never treats a registered source as available data", () => {
    expect(financialDataStatus({ ...idle, data: { items: [secSource] } })).toEqual({
      tone: "planned",
      label: "None ingested yet",
    });
    const withData = { ...secSource, status: { ...secSource.status, data_available: true } };
    expect(financialDataStatus({ ...idle, data: { items: [withData] } }).label).toBe("1 source with data");
    expect(financialDataStatus({ ...idle, error: new Error("x") }).label).toBe("Unknown");
  });
});
