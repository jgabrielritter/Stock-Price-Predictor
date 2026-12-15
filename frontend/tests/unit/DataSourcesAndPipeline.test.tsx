import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { DataSourcesPanel } from "@/features/system/DataSourcesPanel";
import { PipelineRunsPanel } from "@/features/system/PipelineRunsPanel";
import type { IngestionRunPage } from "@/lib/api/client";

import {
  databaseUnavailableProblem,
  emptyRuns,
  makeRun,
  renderWithClient,
  secSource,
  secSourceIngested,
  stubApi,
} from "../utils";

describe("DataSourcesPanel", () => {
  it("shows a registered source without implying it has data", async () => {
    stubApi({ "/api/v1/data-sources": { status: 200, body: { items: [secSource] } } });
    renderWithClient(<DataSourcesPanel />);
    expect(await screen.findByRole("heading", { name: "SEC EDGAR" })).toBeInTheDocument();
    expect(screen.getByText("Ingestion needs configuration")).toBeInTheDocument();
    expect(screen.getByText("No data ingested")).toBeInTheDocument();
    expect(screen.getByText("Incomplete")).toBeInTheDocument();
    expect(screen.getByText("SEC_USER_AGENT: Not set.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Provider documentation" })).toHaveAttribute(
      "href",
      "https://www.sec.gov/edgar/sec-api-documentation",
    );
  });

  it("shows the API's problem title when the database is down", async () => {
    stubApi({ "/api/v1/data-sources": { status: 503, body: databaseUnavailableProblem } });
    renderWithClient(<DataSourcesPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Database unavailable");
  });

  it("labels the generated demo prices as synthetic", async () => {
    const demoSource = {
      ...secSource,
      id: 9,
      code: "demo_synthetic",
      provider: "FinSight (generated)",
      source_name: "Synthetic demo prices (not market data)",
      source_type: "market_prices",
      configuration: { synthetic: true, user_provided: false },
    };
    stubApi({ "/api/v1/data-sources": { status: 200, body: { items: [demoSource] } } });
    renderWithClient(<DataSourcesPanel />);
    const entry = await screen.findByRole("article", {
      name: "Synthetic demo prices (not market data)",
    });
    expect(entry).toHaveTextContent("Synthetic, not market data");
    expect(entry).not.toHaveTextContent("User-provided");
  });

  it("shows an empty state when nothing is registered", async () => {
    stubApi({ "/api/v1/data-sources": { status: 200, body: { items: [] } } });
    renderWithClient(<DataSourcesPanel />);
    expect(await screen.findByText("No data sources registered")).toBeInTheDocument();
  });
});

describe("DataSourcesPanel after ingestion", () => {
  it("shows retrieval health, stored record counts and recent errors from the API", async () => {
    stubApi({ "/api/v1/data-sources": { status: 200, body: { items: [secSourceIngested] } } });
    renderWithClient(<DataSourcesPanel />);
    expect(await screen.findByText("Ingestion ready")).toBeInTheDocument();
    expect(screen.getByText("Degraded")).toBeInTheDocument();
    expect(screen.getByText("The latest completed run was partial.")).toBeInTheDocument();
    expect(screen.getByText("2 failed · 5 warnings")).toBeInTheDocument();
    expect(screen.getByText("52")).toBeInTheDocument();
    expect(screen.getByText("61")).toBeInTheDocument();
    expect(screen.getByText("Without financial data")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Recent errors" })).toHaveTextContent("HTTP 404");
  });

  it("shows zero counts and no health verdict before any run", async () => {
    stubApi({ "/api/v1/data-sources": { status: 200, body: { items: [secSource] } } });
    renderWithClient(<DataSourcesPanel />);
    expect(await screen.findByText("No completed run")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Recent errors" })).not.toBeInTheDocument();
  });
});

describe("PipelineRunsPanel", () => {
  it("shows an explicit empty state instead of fabricated runs", async () => {
    stubApi({ "/api/v1/pipeline/runs": { status: 200, body: emptyRuns } });
    renderWithClient(<PipelineRunsPanel />);
    expect(await screen.findByText("No ingestion runs recorded")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("retries after an unreachable API", async () => {
    const fetchMock = stubApi({ "/api/v1/pipeline/runs": "network-error" });
    const user = userEvent.setup();
    renderWithClient(<PipelineRunsPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("API unreachable");
    const callsBefore = fetchMock.mock.calls.length;
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(fetchMock.mock.calls.length).toBeGreaterThan(callsBefore);
  });

  it("lists runs returned by the API", async () => {
    const page: IngestionRunPage = {
      page: 1,
      page_size: 20,
      total: 1,
      items: [makeRun()],
    };
    stubApi({ "/api/v1/pipeline/runs": { status: 200, body: page } });
    renderWithClient(<PipelineRunsPanel />);
    expect(await screen.findByRole("table", { name: "Ingestion runs" })).toBeInTheDocument();
    expect(screen.getByText("partial")).toBeInTheDocument();
    expect(screen.getByText("1,200")).toBeInTheDocument();
    expect(screen.getByText("2026-12-01 10:00 UTC")).toBeInTheDocument();
    expect(screen.getByText("Company ingest")).toBeInTheDocument();
    expect(screen.getByText("5 min 0 s")).toBeInTheDocument();
    expect(screen.getByText("5 / 2")).toBeInTheDocument();
  });

  it("shows a run's error summary and failed companies", async () => {
    const page: IngestionRunPage = {
      page: 1,
      page_size: 20,
      total: 1,
      items: [
        makeRun({
          status: "failed",
          companies_processed: 1,
          companies_failed: 1,
          error_summary: "0000000042: SecNotFoundError: SEC returned 404.",
        }),
      ],
    };
    stubApi({ "/api/v1/pipeline/runs": { status: 200, body: page } });
    renderWithClient(<PipelineRunsPanel />);
    expect(await screen.findByText(/SecNotFoundError/)).toBeInTheDocument();
    expect(screen.getByText("(1 failed)")).toBeInTheDocument();
  });
});
