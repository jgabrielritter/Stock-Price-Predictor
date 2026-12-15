import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PortfolioRiskPanel } from "@/features/risk/PortfolioRiskPanel";
import { RatesPanel } from "@/features/risk/RatesPanel";
import { RiskView } from "@/features/risk/RiskView";
import type {
  CorrelationMatrix,
  PortfolioRisk,
  PriceSourceRef,
  RateImportResult,
  RateSeriesList,
  ReturnMeasures,
  RiskMeasure,
  Security,
  SecurityRisk,
} from "@/lib/api/client";

import { renderWithClient, stubApi } from "../utils";

// SYNTHETIC values only: invented symbols, invented prices and invented rates. The measures are
// shaped like API responses so the components can be checked; they describe no real security.

const userCsv: PriceSourceRef = {
  code: "price_csv_import",
  source_name: "User-provided price CSV",
  user_provided: true,
  attribution: "User-provided prices (not verified by FinSight)",
  adjustment_basis: "As supplied.",
};

const rateCsv = {
  code: "rate_csv_import",
  source_name: "User-provided rate CSV",
  user_provided: true,
  attribution: "User-provided rates (not verified by FinSight)",
};

function security(symbol: string): Security {
  return {
    symbol,
    name: `${symbol} (SYNTHETIC)`,
    exchange: null,
    currency: "USD",
    security_type: "stock",
    coverage: [
      { source: userCsv, prices: 81, first_date: "2024-01-02", last_date: "2024-04-22", latest_close: "100.000000", warnings: 0 },
    ],
    valuation_source: "price_csv_import",
  };
}

const available = (value: string, observations = 80): RiskMeasure => ({
  status: "available",
  value,
  observations,
  reason: null,
  detail: null,
});

const noRate: RiskMeasure = {
  status: "unavailable",
  value: null,
  observations: 80,
  reason: "no_risk_free_rate",
  detail: "No risk-free rate for 2024-03-29 (series DTB3).",
};

const window = { requested_observations: 252, observations: 80, start: "2024-01-02", end: "2024-04-22", frequency: "daily" as const };

const measures: ReturnMeasures = {
  volatility: available("0.3174901573"),
  max_drawdown: {
    measure: available("-0.0396000000"),
    peak_date: "2024-01-03",
    trough_date: "2024-01-05",
    recovered_on: null,
  },
  sharpe: noRate,
  beta: noRate,
  correlation: available("1.0000000000"),
  downside: {
    status: "available",
    observations: 80,
    reason: null,
    detail: null,
    worst_day: "-0.0200000000",
    worst_day_date: "2024-01-04",
    worst_21_day: "-0.0390000000",
    worst_21_day_end: "2024-02-01",
    quantile_5: "-0.0200000000",
  },
};

const riskFreeMissing = {
  series: "DTB3",
  source: null,
  mean_annual_percent: null,
  conversion: "daily = (1 + DTB3/100)^(1/252) - 1",
};

const securityRisk: SecurityRisk = {
  symbol: "SYNTH-RA",
  currency: "USD",
  price_basis: "adjusted_close",
  price_source: userCsv,
  window,
  benchmark: { symbol: "SYNTH-MKT", basis: "adjusted_close", source: userCsv, reason: null },
  risk_free: riskFreeMissing,
  measures,
  warnings: [
    { code: "user_provided_prices", message: "Prices for SYNTH-RA are user-provided and not verified by FinSight." },
    { code: "no_risk_free_rate", message: "No risk-free rate covers this window; Sharpe ratio and beta are unavailable." },
  ],
  statement: "Historical measures; not a forecast.",
  methodology: "docs/FINANCIAL_METHODOLOGY.md §5",
};

const correlation: CorrelationMatrix = {
  symbols: ["SYNTH-MKT", "SYNTH-RA"],
  window,
  cells: [{ a: "SYNTH-MKT", b: "SYNTH-RA", status: "available", value: "0.8123456789", observations: 80, reason: null }],
  price_sources: [userCsv],
  warnings: [],
  statement: "Historical measures; not a forecast.",
  methodology: "docs/FINANCIAL_METHODOLOGY.md §5",
};

const noRates: RateSeriesList = { risk_free_series: "DTB3", items: [] };

const storedRates: RateSeriesList = {
  risk_free_series: "DTB3",
  items: [
    {
      series_code: "DTB3",
      source: rateCsv,
      observations: 81,
      first_date: "2024-01-02",
      last_date: "2024-04-22",
      latest_value_percent: "5.2500",
      warnings: 0,
      used_for_risk: true,
    },
  ],
};

const localOnly = {
  type: "urn:finsight:problem:local-only-feature",
  title: "Local-only feature",
  status: 403,
  detail: "Risk analytics are served only when FINSIGHT_ENV is development or test (FINSIGHT_ENV=production).",
};

const viewRoutes = {
  "/api/v1/securities": { status: 200, body: { items: [security("SYNTH-MKT"), security("SYNTH-RA")] } },
  "/api/v1/risk/securities/SYNTH-MKT": { status: 200, body: { ...securityRisk, symbol: "SYNTH-MKT" } },
  "/api/v1/risk/correlation": { status: 200, body: correlation },
  "/api/v1/reference-rates": { status: 200, body: noRates },
};

describe("RiskView", () => {
  it("explains that risk analytics are local-only instead of showing an error", async () => {
    stubApi({
      "/api/v1/securities": { status: 403, body: localOnly },
      "/api/v1/reference-rates": { status: 403, body: localOnly },
    });
    renderWithClient(<RiskView />);
    expect(await screen.findByText("Risk analytics are off on this deployment")).toBeInTheDocument();
    // The demo portfolio's risk is public, on its own page.
    expect(screen.getByRole("link", { name: "open Portfolios" })).toHaveAttribute("href", "/portfolios");
  });

  it("says why Sharpe and beta are unavailable instead of assuming a rate", async () => {
    const fetchMock = stubApi(viewRoutes);
    renderWithClient(<RiskView />);
    const grid = await screen.findByLabelText("Risk measures");
    expect(within(grid).getByText("31.7%")).toBeInTheDocument();
    expect(within(grid).getAllByText("Unavailable: no risk-free rate for this window")).toHaveLength(2);
    expect(within(grid).getAllByText("No risk-free rate for 2024-03-29 (series DTB3).")).toHaveLength(2);
    expect(screen.getAllByText("Historical measures; not a forecast.").length).toBeGreaterThan(0);
    expect(screen.getByText("none stored")).toBeInTheDocument();
    expect(screen.getByLabelText("Risk warnings")).toHaveTextContent("user-provided");

    // The second priced symbol is offered as the default benchmark.
    const request = fetchMock.mock.calls
      .map(([input]) => new URL(typeof input === "string" ? input : input.url))
      .find((url) => url.pathname === "/api/v1/risk/securities/SYNTH-MKT");
    expect(request?.searchParams.get("benchmark")).toBe("SYNTH-RA");
    expect(request?.searchParams.get("window")).toBe("252");
  });

  it("shows the correlation matrix with a fixed diagonal", async () => {
    stubApi(viewRoutes);
    renderWithClient(<RiskView />);
    const table = await screen.findByRole("table", { name: /Correlation of daily returns/ });
    expect(within(table).getAllByText("1.00")).toHaveLength(2);
    expect(within(table).getAllByText("0.81")).toHaveLength(2);
  });

  it("points to the import routes when no prices are stored", async () => {
    stubApi({ "/api/v1/securities": { status: 200, body: { items: [] } }, "/api/v1/reference-rates": { status: 200, body: noRates } });
    renderWithClient(<RiskView />);
    expect(await screen.findByText("No prices stored")).toBeInTheDocument();
    expect(screen.queryByText("Security risk")).not.toBeInTheDocument();
  });
});

describe("RatesPanel", () => {
  it("explains how to get rates when none are stored", async () => {
    stubApi({ "/api/v1/reference-rates": { status: 200, body: noRates } });
    renderWithClient(<RatesPanel />);
    expect(await screen.findByText("No rates stored")).toBeInTheDocument();
    expect(screen.getByText("FRED_API_KEY")).toBeInTheDocument();
  });

  it("labels stored rates with their source", async () => {
    stubApi({ "/api/v1/reference-rates": { status: 200, body: storedRates } });
    renderWithClient(<RatesPanel />);
    const table = await screen.findByRole("table", { name: "Stored rate series by source" });
    expect(within(table).getByText("DTB3")).toBeInTheDocument();
    expect(within(table).getByText("5.25%")).toBeInTheDocument();
    expect(within(table).getByText(/User-provided/)).toBeInTheDocument();
  });

  it("imports pasted CSV content and reports the run", async () => {
    const result: RateImportResult = {
      run_id: 9,
      status: "succeeded",
      source: "rate_csv_import",
      series: "DTB3",
      rows_received: 3,
      rows_missing: 1,
      rows_stored: 2,
      rows_inserted: 2,
      rows_updated: 0,
      rows_unchanged: 0,
      rows_excluded: 0,
      first_date: "2024-01-02",
      last_date: "2024-01-04",
      validation_warnings: 0,
      validation_failures: 0,
      error_summary: null,
      findings: [{ validation_type: "rate_checks", status: "passed", message: "All rate checks passed.", affected_records: 0 }],
    };
    const fetchMock = stubApi({
      "/api/v1/reference-rates": { status: 200, body: noRates },
      "POST /api/v1/reference-rates/imports": { status: 201, body: result },
    });
    const user = userEvent.setup();
    renderWithClient(<RatesPanel />);
    const form = await screen.findByRole("form", { name: "Import rates from a CSV file" });
    await user.type(within(form).getByLabelText("Or paste the file content"), "observation_date,DTB3{enter}2024-01-02,5.24");
    await user.click(within(form).getByRole("button", { name: "Import rates" }));

    expect(await within(form).findByText(/Run 9: succeeded · DTB3/)).toBeInTheDocument();
    expect(within(form).getByText(/1 without a value/)).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([input]) => typeof input !== "string" && input.method === "POST");
    const body: unknown = call ? await (call[0] as Request).clone().json() : null;
    expect(body).toEqual({ series: "DTB3", csv: "observation_date,DTB3\n2024-01-02,5.24", file_name: null });
  });

  it("lists every problem when the file is rejected", async () => {
    stubApi({
      "/api/v1/reference-rates": { status: 200, body: noRates },
      "POST /api/v1/reference-rates/imports": {
        status: 422,
        body: {
          type: "urn:finsight:problem:rate-file-rejected",
          title: "Rate file rejected",
          status: 422,
          detail: "The rate file was rejected: 1 problem.",
          problems: ["Row 2: 'abc' is not a number."],
        },
      },
    });
    const user = userEvent.setup();
    renderWithClient(<RatesPanel />);
    const form = await screen.findByRole("form", { name: "Import rates from a CSV file" });
    await user.type(within(form).getByLabelText("Or paste the file content"), "date,value{enter}2024-01-02,abc");
    await user.click(within(form).getByRole("button", { name: "Import rates" }));
    expect(await within(form).findByText("Rates not imported")).toBeInTheDocument();
    expect(within(form).getByText("Row 2: 'abc' is not a number.")).toBeInTheDocument();
  });
});

describe("PortfolioRiskPanel", () => {
  const portfolioRisk: PortfolioRisk = {
    portfolio_id: 5,
    base_currency: "USD",
    as_of: "2024-04-22",
    window,
    benchmark: { symbol: "SYNTH-MKT", basis: "adjusted_close", source: userCsv, reason: null },
    risk_free: { ...riskFreeMissing, source: rateCsv, mean_annual_percent: "5.2500" },
    measures: { ...measures, sharpe: available("1.2345"), beta: available("0.9000") },
    concentration: {
      status: "available",
      reason: null,
      detail: null,
      hhi: "0.6250000000",
      effective_n: "1.6000000000",
      top_1: "0.7500000000",
      top_1_name: "SYNTH-RA",
      top_5: "1.0000000000",
    },
    sector_concentration: {
      concentration: {
        status: "unavailable",
        reason: "unclassified_holdings",
        detail: "25.0% of the value has no SIC code.",
        hhi: null,
        effective_n: null,
        top_1: null,
        top_1_name: null,
        top_5: null,
      },
      divisions: [{ division: "D", division_name: "Manufacturing", weight: "0.7500000000" }],
      unclassified_weight: "0.2500000000",
      classification: "SIC divisions from the company's SEC filing.",
    },
    holdings: [
      { symbol: "SYNTH-RA", market_value: "7500.000000", weight: "0.7500000000", sic_code: "3571", division: "D", division_name: "Manufacturing" },
      { symbol: "SYNTH-MKT", market_value: "2500.000000", weight: "0.2500000000", sic_code: null, division: null, division_name: null },
    ],
    price_sources: [userCsv],
    warnings: [],
    statement: "Historical measures; not a forecast.",
    methodology: "docs/FINANCIAL_METHODOLOGY.md §5",
  };

  it("shows measures, holding concentration and why sector concentration is unavailable", async () => {
    stubApi({ "/api/v1/risk/portfolios/5": { status: 200, body: portfolioRisk } });
    renderWithClient(<PortfolioRiskPanel portfolioId={5} />);
    const measuresGrid = await screen.findByLabelText("Risk measures");
    expect(within(measuresGrid).getByText("1.23")).toBeInTheDocument();
    expect(within(measuresGrid).getByText("0.90")).toBeInTheDocument();

    const holdingGrid = screen.getByLabelText("Holding concentration");
    expect(within(holdingGrid).getByText("0.625")).toBeInTheDocument();
    expect(within(holdingGrid).getByText("SYNTH-RA")).toBeInTheDocument();

    const sectorGrid = screen.getByLabelText("Sector concentration");
    expect(within(sectorGrid).getAllByText("Unavailable: some holdings have no sector")).toHaveLength(4);
    expect(screen.getByText(/Manufacturing 75\.0% · Unclassified 25\.0%/)).toBeInTheDocument();
    expect(screen.getByText("Manufacturing (SIC 3571)")).toBeInTheDocument();
    expect(screen.getByText("Unclassified")).toBeInTheDocument();
  });

  it("requests the window the owner picks", async () => {
    const fetchMock = stubApi({ "/api/v1/risk/portfolios/5": { status: 200, body: portfolioRisk } });
    const user = userEvent.setup();
    renderWithClient(<PortfolioRiskPanel portfolioId={5} />);
    await screen.findByLabelText("Risk measures");
    await user.click(screen.getByRole("radio", { name: "60 days" }));
    await waitFor(() => {
      const windows = fetchMock.mock.calls.map(([input]) =>
        new URL(typeof input === "string" ? input : input.url).searchParams.get("window"),
      );
      expect(windows).toContain("60");
    });
  });
});
