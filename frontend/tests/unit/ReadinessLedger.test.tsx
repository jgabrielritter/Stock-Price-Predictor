import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ReadinessLedger } from "@/features/system/ReadinessLedger";

import {
  databaseMigrationsPending,
  databaseUnavailable,
  databaseUnavailableProblem,
  healthyRoutes,
  renderWithClient,
  stubApi,
} from "../utils";

const column = (name: string) => screen.getByRole("region", { name });

describe("ReadinessLedger", () => {
  it("separates healthy infrastructure from absent financial data", async () => {
    stubApi(healthyRoutes);
    renderWithClient(<ReadinessLedger />);

    const infrastructure = column("Infrastructure");
    expect(await within(infrastructure).findByText("Online")).toBeInTheDocument();
    expect(await within(infrastructure).findByText("Healthy")).toBeInTheDocument();
    expect(within(infrastructure).getByText("Up to date")).toBeInTheDocument();
    expect(within(infrastructure).getByText("1 setting missing")).toBeInTheDocument();

    const data = column("Financial data");
    expect(await within(data).findByText("None ingested yet")).toBeInTheDocument();
    expect(within(data).getByText("Ingestion needs configuration")).toBeInTheDocument();
    expect(await within(data).findByText("None recorded")).toBeInTheDocument();
    expect(within(data).getByText("Per ingested company")).toBeInTheDocument();
  });

  it("reports an unreachable API without claiming anything about the database", async () => {
    stubApi({
      "/api/v1/health": "network-error",
      "/api/v1/health/database": "network-error",
      "/api/v1/data-sources": "network-error",
      "/api/v1/pipeline/runs": "network-error",
    });
    renderWithClient(<ReadinessLedger />);
    const infrastructure = column("Infrastructure");
    expect(await within(infrastructure).findByText("Unreachable")).toBeInTheDocument();
    expect(await within(infrastructure).findByText("Unknown (API unreachable)")).toBeInTheDocument();
    expect(await within(column("Financial data")).findByText("Unknown")).toBeInTheDocument();
  });

  it("shows a database outage while the API itself is online", async () => {
    stubApi({
      ...healthyRoutes,
      "/api/v1/health/database": { status: 503, body: databaseUnavailable },
      "/api/v1/data-sources": { status: 503, body: databaseUnavailableProblem },
      "/api/v1/pipeline/runs": { status: 503, body: databaseUnavailableProblem },
    });
    renderWithClient(<ReadinessLedger />);
    const infrastructure = column("Infrastructure");
    expect(await within(infrastructure).findByText("Online")).toBeInTheDocument();
    expect(await within(infrastructure).findByText("Unavailable")).toBeInTheDocument();
    expect(within(infrastructure).getByText("Cannot check")).toBeInTheDocument();
    expect(await within(column("Financial data")).findAllByText("Cannot be listed")).toHaveLength(2);
  });

  it("flags pending migrations", async () => {
    stubApi({ ...healthyRoutes, "/api/v1/health/database": { status: 503, body: databaseMigrationsPending } });
    renderWithClient(<ReadinessLedger />);
    const infrastructure = column("Infrastructure");
    expect(await within(infrastructure).findByText("Migrations pending")).toBeInTheDocument();
    expect(within(infrastructure).getByText("Pending")).toBeInTheDocument();
  });
});
