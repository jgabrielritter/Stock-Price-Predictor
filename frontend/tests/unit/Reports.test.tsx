import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ExportMenu } from "@/features/reports/ExportMenu";
import { reportParams, ReportsView } from "@/features/reports/ReportsView";
import { formatBytes } from "@/features/reports/labels";
import type { Report, ReportCatalog } from "@/lib/api/client";

import { renderWithClient, stubApi } from "../utils";

// Shapes only. The company name is the synthetic e2e fixture's, and no financial value appears.

const catalog: ReportCatalog = {
  types: [
    { type: "company_summary", label: "Company summary", description: "Statements and ratios for one company.", formats: ["csv", "xlsx", "pdf"], local_only: false },
    { type: "comparison", label: "Comparison", description: "Two to six companies side by side.", formats: ["csv", "xlsx", "pdf"], local_only: false },
    { type: "portfolio", label: "Portfolio", description: "Holdings and performance.", formats: ["csv", "xlsx", "pdf"], local_only: true },
    { type: "security_risk", label: "Security risk", description: "Risk measures for one security.", formats: ["csv", "xlsx", "pdf"], local_only: true },
    { type: "portfolio_risk", label: "Portfolio risk", description: "Risk measures for a portfolio.", formats: ["csv", "xlsx", "pdf"], local_only: true },
    { type: "forecast", label: "Forecast", description: "A stored forecast run.", formats: ["csv", "xlsx", "pdf"], local_only: true },
  ],
  export_policy: "Raw values from sources that forbid redistribution are withheld.",
};

const report: Report = {
  id: 7,
  report_type: "company_summary",
  file_format: "csv",
  title: "Company summary: Synthetic Example Corp",
  subject: "Synthetic Example Corp (CIK 0000000001)",
  file_name: "finsight-company-summary-20261215-120000.csv",
  media_type: "text/csv; charset=utf-8",
  size_bytes: 2048,
  sha256: "a".repeat(64),
  params: { type: "company_summary", cik: "0000000001", view: "annual", periods: 5 },
  data_as_of: "2026-11-30",
  methodology_version: "0.2",
  generator_version: "reports-1",
  local_only: false,
  notices: ["3 raw value(s) withheld. Tiingo terms do not allow redistribution."],
  created_at: "2026-12-15T12:00:00Z",
  download_path: "/api/v1/reports/7/download",
};

const companies = {
  items: [{ cik: "0000000001", name: "Synthetic Example Corp", normalized_fact_count: 12 }],
  total: 1,
  page: 1,
  page_size: 200,
};

const localOnly = {
  status: 403,
  body: { type: "urn:finsight:problem:local-only-feature", title: "Local-only feature", status: 403, detail: "Off." },
};

const EMPTY = { status: 200, body: { items: [] } };

const OPTIONS_LOADED = { companies: [], portfolios: [], symbols: [], runs: [] };

describe("reportParams", () => {
  const state = {
    cik: "",
    ciks: [],
    view: "annual" as const,
    portfolioId: "",
    symbol: "",
    benchmark: " spy ",
    window: "252" as const,
    runId: "",
  };

  it("defaults the company summary to the first company with data", () => {
    const options = { ...OPTIONS_LOADED, companies: [{ cik: "0000000001", name: "A" }] };
    expect(reportParams("company_summary", state, options)).toEqual({
      params: { type: "company_summary", cik: "0000000001", view: "annual", periods: 5 },
      problem: null,
    });
  });

  it("explains what is missing instead of sending a request", () => {
    expect(reportParams("company_summary", state, OPTIONS_LOADED).problem).toBe("No company data has been ingested yet.");
    expect(reportParams("portfolio", state, OPTIONS_LOADED).problem).toMatch(/No portfolios yet/);
    expect(reportParams("security_risk", state, OPTIONS_LOADED).problem).toMatch(/No prices stored/);
    expect(reportParams("forecast", state, OPTIONS_LOADED).problem).toMatch(/No forecast runs yet/);
    const two = { ...OPTIONS_LOADED, companies: [{ cik: "1", name: "A" }, { cik: "2", name: "B" }] };
    expect(reportParams("comparison", { ...state, ciks: ["1"] }, two)).toEqual({
      params: null,
      problem: "Choose two to six companies.",
    });
  });

  it("sends nothing while the options are loading", () => {
    const loading = { companies: null, portfolios: null, symbols: null, runs: null };
    for (const type of ["company_summary", "portfolio", "portfolio_risk", "security_risk", "forecast"] as const) {
      expect(reportParams(type, state, loading)).toEqual({ params: null, problem: null });
    }
  });

  it("builds the risk and forecast requests from the form", () => {
    const options = { companies: [], portfolios: [{ id: 3, name: "P" }], symbols: ["SYNTH-A"], runs: [{ id: 9, label: "#9" }] };
    expect(reportParams("security_risk", state, options).params).toEqual({
      type: "security_risk",
      symbol: "SYNTH-A",
      window: 252,
      benchmark: "SPY",
    });
    expect(reportParams("portfolio_risk", { ...state, window: "63" }, options).params).toEqual({
      type: "portfolio_risk",
      portfolio_id: 3,
      window: 63,
    });
    expect(reportParams("portfolio", { ...state, portfolioId: "3" }, options).params).toEqual({ type: "portfolio", portfolio_id: 3 });
    expect(reportParams("forecast", state, options).params).toEqual({ type: "forecast", run_id: 9 });
  });
});

describe("formatBytes", () => {
  it("uses binary units", () => {
    expect(formatBytes(900)).toBe("900 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
  });
});

describe("ExportMenu", () => {
  it("sends the page's parameters in the chosen format and offers the download", async () => {
    const fetchMock = stubApi({ "POST /api/v1/reports": { status: 201, body: report } });
    const user = userEvent.setup();
    renderWithClient(
      <ExportMenu params={{ type: "company_summary", cik: "0000000001", view: "annual", periods: 5 }} label="Export company summary" />,
    );

    await user.selectOptions(screen.getByLabelText("Format"), "csv");
    await user.click(screen.getByRole("button", { name: "Export company summary" }));

    const link = await screen.findByRole("link", { name: "Download CSV (2.0 KB)" });
    expect(link.getAttribute("href")).toMatch(/\/api\/v1\/reports\/7\/download$/);
    expect(link).toHaveAttribute("download", report.file_name);
    expect(screen.getByRole("status")).toHaveTextContent("3 raw value(s) withheld");

    const request = fetchMock.mock.calls[0]?.[0];
    expect(request).toBeInstanceOf(Request);
    if (!(request instanceof Request)) return;
    expect(await request.json()).toEqual({
      format: "csv",
      params: { type: "company_summary", cik: "0000000001", view: "annual", periods: 5 },
    });
  });

  it("shows why a report was refused", async () => {
    stubApi({ "POST /api/v1/reports": localOnly });
    const user = userEvent.setup();
    renderWithClient(<ExportMenu params={{ type: "forecast", run_id: 1 }} label="Export forecast" />);

    await user.click(screen.getByRole("button", { name: "Export forecast" }));
    expect(await screen.findByText("The report was not generated")).toBeInTheDocument();
  });
});

describe("ReportsView", () => {
  const baseRoutes = {
    "/api/v1/reports/types": { status: 200, body: catalog },
    "/api/v1/companies": { status: 200, body: companies },
    "/api/v1/portfolios": EMPTY,
    "/api/v1/securities": EMPTY,
    "/api/v1/forecasts/runs": EMPTY,
  };

  it("lists stored reports with their checksum, data date and notices", async () => {
    stubApi({ ...baseRoutes, "/api/v1/reports": { status: 200, body: { items: [report] } } });
    renderWithClient(<ReportsView />);

    const table = await screen.findByRole("table", { name: "Stored reports, most recent first" });
    const row = within(table).getByRole("row", { name: /Company summary: Synthetic Example Corp/ });
    expect(row).toHaveTextContent("CSV, 2.0 KB");
    expect(row).toHaveTextContent("aaaaaaaaaaaa…");
    expect(row).toHaveTextContent("3 raw value(s) withheld");
    expect(within(row).getByRole("link", { name: "Download report #7" }).getAttribute("href")).toMatch(/\/reports\/7\/download$/);
    expect(screen.getByText(catalog.export_policy)).toBeInTheDocument();
  });

  it("creates a company summary from the form", async () => {
    const fetchMock = stubApi({
      ...baseRoutes,
      "/api/v1/reports": { status: 200, body: { items: [] } },
      "POST /api/v1/reports": { status: 201, body: report },
    });
    const user = userEvent.setup();
    renderWithClient(<ReportsView />);

    expect(await screen.findByText("No reports yet")).toBeInTheDocument();
    await screen.findByRole("option", { name: "Synthetic Example Corp" });
    await user.click(screen.getByRole("button", { name: "Create report" }));

    expect(await screen.findByRole("link", { name: "Download CSV (2.0 KB)" })).toBeInTheDocument();
    const post = fetchMock.mock.calls.map(([input]) => input).find((input) => input instanceof Request && input.method === "POST");
    expect(post).toBeInstanceOf(Request);
    if (!(post instanceof Request)) return;
    expect(await post.json()).toEqual({
      format: "xlsx",
      params: { type: "company_summary", cik: "0000000001", view: "annual", periods: 5 },
    });
  });

  it("explains which reports need a local API when the history is refused", async () => {
    stubApi({ ...baseRoutes, "/api/v1/reports": localOnly });
    const user = userEvent.setup();
    renderWithClient(<ReportsView />);

    expect(await screen.findByText(/report history is kept only when the API runs locally/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create report" })).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Report"), "portfolio");
    expect(screen.getByText(/Portfolio reports are available only when the API runs locally/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create report" })).toBeNull();
  });

  it("says when there is nothing to report on", async () => {
    stubApi({
      ...baseRoutes,
      "/api/v1/companies": { status: 200, body: { items: [], total: 0, page: 1, page_size: 200 } },
      "/api/v1/reports": { status: 200, body: { items: [] } },
    });
    renderWithClient(<ReportsView />);

    expect(await screen.findByText("No company data has been ingested yet.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Create report" })).toBeDisabled());
  });

  it("asks before deleting a stored report", async () => {
    const fetchMock = stubApi({
      ...baseRoutes,
      "/api/v1/reports": { status: 200, body: { items: [report] } },
      "DELETE /api/v1/reports/7": { status: 204, body: null },
    });
    const user = userEvent.setup();
    renderWithClient(<ReportsView />);

    await user.click(await screen.findByRole("button", { name: "Delete report #7" }));
    expect(fetchMock.mock.calls.some(([input]) => input instanceof Request && input.method === "DELETE")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Delete report #7" }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([input]) => input instanceof Request && input.method === "DELETE")).toBe(true),
    );
  });
});
