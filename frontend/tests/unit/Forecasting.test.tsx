import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ForecastingView } from "@/features/forecasting/ForecastingView";
import { chartPoints, strongestBaseline } from "@/features/forecasting/RunDetail";
import type { ForecastCatalog, ForecastRunDetail, ForecastRunSummary } from "@/lib/api/client";

import revenueFixture from "../fixtures/forecasting/SYNTHETIC_retail_revenue_holt_winters.json";
import returnFixture from "../fixtures/forecasting/SYNTHETIC_trend_return_ridge_momentum.json";
import { renderWithClient, stubApi } from "../utils";

// SYNTHETIC only: the runs were captured from a local API serving the invented fixture company
// "Fixture Seasonal Retail Co. (SYNTHETIC)" and the invented SYNTH-TREND prices
// (scripts/capture-forecasting-fixtures.sh). They describe no real company or security.

const revenue = revenueFixture as ForecastRunDetail;
const returns = returnFixture as ForecastRunDetail;

const forecaster = (name: string, role: "model" | "baseline") => ({ name, role, description: `${name} description`, min_observations: 4 });

const catalog: ForecastCatalog = {
  statement: "Estimate, not a reported figure, a guarantee or investment advice.",
  targets: [
    {
      target: "revenue",
      label: "Revenue",
      subject: "company",
      unit: "USD",
      frequency: "quarterly",
      horizon_unit: "quarters",
      horizons: [1, 2, 3, 4, 5, 6, 7, 8],
      default_horizon: 4,
      scenarios: true,
      models: [forecaster("holt_winters", "model"), forecaster("ridge_seasonal_lags", "model")],
      baselines: [forecaster("seasonal_naive", "baseline"), forecaster("seasonal_naive_drift", "baseline")],
    },
    {
      target: "net_income",
      label: "Net income",
      subject: "company",
      unit: "USD",
      frequency: "quarterly",
      horizon_unit: "quarters",
      horizons: [1, 2, 3, 4, 5, 6, 7, 8],
      default_horizon: 4,
      scenarios: true,
      models: [forecaster("holt_winters", "model"), forecaster("ridge_seasonal_lags", "model")],
      baselines: [forecaster("seasonal_naive", "baseline"), forecaster("seasonal_naive_drift", "baseline")],
    },
    {
      target: "log_return",
      label: "Log return",
      subject: "security",
      unit: "log_return",
      frequency: "daily",
      horizon_unit: "trading_days",
      horizons: [5, 21, 63],
      default_horizon: 21,
      scenarios: false,
      models: [forecaster("ridge_momentum", "model")],
      baselines: [forecaster("zero_return", "baseline"), forecaster("historical_mean", "baseline")],
    },
  ],
};

function summary(run: ForecastRunDetail): ForecastRunSummary {
  const { id, target, subject, model, horizon, horizon_unit, as_of, train_start, train_end, verdict, created_at, statement } = run;
  return { id, target, subject, model, horizon, horizon_unit, as_of, train_start, train_end, verdict, created_at, statement };
}

const companies = {
  items: [
    {
      cik: "9990000004",
      name: "Fixture Seasonal Retail Co. (SYNTHETIC)",
      tickers: [],
      exchanges: [],
      sic_code: "5331",
      sic_description: null,
      fiscal_year_end: "1231",
      filing_count: 28,
      normalized_fact_count: 120,
      latest_filing_date: "2025-02-25",
      latest_period_end: "2024-12-31",
      last_ingestion_status: "succeeded",
      last_successful_ingestion_at: "2026-01-01T00:00:00Z",
      facts_retrieved_at: "2026-01-01T00:00:00Z",
    },
  ],
  meta: { page: 1, page_size: 200, total: 1, total_pages: 1 },
};

const securities = { items: [] };

function routes(runs: ForecastRunDetail[]) {
  return {
    "/api/v1/forecasts/models": { status: 200, body: catalog },
    "/api/v1/forecasts/runs": { status: 200, body: { items: runs.map(summary) } },
    "/api/v1/companies": { status: 200, body: companies },
    "/api/v1/securities": { status: 200, body: securities },
    ...Object.fromEntries(runs.map((run) => [`/api/v1/forecasts/runs/${run.id}`, { status: 200, body: run }])),
  };
}

describe("fixtures", () => {
  it("are synthetic and point in time", () => {
    expect(revenue.subject.name).toContain("(SYNTHETIC)");
    expect(returns.subject.symbol).toBe("SYNTH-TREND");
    expect(revenue.train_end <= revenue.as_of).toBe(true);
    expect(revenue.inputs.restated_periods).toEqual(["FY2021 Q4"]);
  });
});

describe("chart points", () => {
  it("join the forecast to the last actual and carry the strongest baseline", () => {
    const baseline = strongestBaseline(revenue);
    // The lowest backtest MAE among the baselines.
    const maes = revenue.evaluations.filter((e) => e.role === "baseline").map((e) => [e.series, e.mae!] as const);
    maes.sort((a, b) => a[1] - b[1]);
    expect(baseline).toBe(maes[0]![0]);

    const points = chartPoints(revenue, baseline);
    const history = points.filter((p) => !p.forecast);
    const forecast = points.filter((p) => p.forecast);
    expect(history).toHaveLength(16);
    expect(forecast.map((p) => p.label)).toEqual(["FY2024 Q1", "FY2024 Q2", "FY2024 Q3", "FY2024 Q4"]);
    const bridge = history.at(-1)!;
    expect(bridge.model).toBe(bridge.history);
    expect(bridge.lower).toBe(bridge.history);
    const model = revenue.series.find((s) => s.series === "holt_winters" && s.scenario === "base")!;
    expect(forecast.map((p) => p.model)).toEqual(model.points.map((p) => p.point));
    expect(forecast.map((p) => p.upper)).toEqual(model.points.map((p) => p.upper));
  });

  it("show a one-step return forecast without a band from the last actual", () => {
    const points = chartPoints(returns, strongestBaseline(returns));
    const forecast = points.filter((p) => p.forecast);
    expect(forecast).toHaveLength(1);
    expect(forecast[0]!.label).toBe("+21d");
    expect(points.filter((p) => !p.forecast).at(-1)!.lower).toBeNull();
  });
});

describe("ForecastingView", () => {
  it("explains that forecasting is local only when the API refuses it", async () => {
    stubApi({
      "/api/v1/forecasts/models": {
        status: 403,
        body: { type: "urn:finsight:problem:local-only-feature", title: "Local-only feature", status: 403, detail: "Off." },
      },
      "/api/v1/forecasts/runs": {
        status: 403,
        body: { type: "urn:finsight:problem:local-only-feature", title: "Local-only feature", status: 403, detail: "Off." },
      },
    });
    renderWithClient(<ForecastingView />);
    expect(await screen.findByText("Forecasting is off on this deployment")).toBeInTheDocument();
  });

  it("starts with no runs and forecasts nothing by itself", async () => {
    stubApi(routes([]));
    renderWithClient(<ForecastingView />);
    expect(await screen.findByText("No forecasts yet")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Run #/ })).toBeNull();
    expect(await screen.findByRole("form", { name: "Run a forecast" })).toBeInTheDocument();
  });

  it("shows the latest run as a labelled estimate with its verdict, evaluation and limitations", async () => {
    stubApi(routes([returns, revenue]));
    renderWithClient(<ForecastingView />);
    const detail = await screen.findByRole("region", { name: "Run #2: Return forecast" });
    expect(within(detail).getByText("Estimate")).toBeInTheDocument();
    expect(within(detail).getByText(returns.statement)).toBeInTheDocument();
    expect(within(detail).getByRole("status", { name: "Baseline comparison" })).toHaveTextContent("Beats its baselines");
    const evaluation = within(detail).getByRole("table", { name: /Out-of-sample errors/ });
    expect(within(evaluation).getAllByText("Not meaningful")).toHaveLength(3);
    expect(within(detail).getByRole("group", { name: /actual history and Ridge on momentum forecast/ })).toBeInTheDocument();
    expect(within(detail).getByText(/close to unpredictable/)).toBeInTheDocument();
    // The return forecast is shown as a signed percent of the log return.
    const point = returns.series[0]!.points[0]!.point;
    const table = within(detail).getByRole("table", { name: /Forecast by step/ });
    expect(within(table).getByText(`+${(point * 100).toFixed(2)}%`)).toBeInTheDocument();
    expect(within(detail).queryByRole("heading", { name: "Sensitivity to the growth assumption" })).toBeNull();
  });

  it("opens a fundamental run with scenarios, sensitivity and forecast versus actual", async () => {
    const user = userEvent.setup();
    stubApi(routes([returns, revenue]));
    renderWithClient(<ForecastingView />);
    await user.click(await screen.findByRole("button", { name: "Open run #1" }));
    const detail = await screen.findByRole("region", { name: "Run #1: Revenue forecast" });
    expect(within(detail).getByRole("status", { name: "Baseline comparison" })).toHaveTextContent("Does not beat a baseline");
    const evaluation = within(detail).getByRole("table", { name: /Out-of-sample errors/ });
    for (const name of revenue.verdict_detail.not_beaten) {
      expect(within(evaluation).getByRole("rowheader", { name: new RegExp(name === "seasonal_naive_drift" ? "Seasonal naive with drift" : "Seasonal naive") })).toHaveTextContent("not beaten");
    }
    const forecast = within(detail).getByRole("table", { name: /Forecast by step/ });
    expect(within(forecast).getAllByRole("columnheader").map((c) => c.textContent)).toEqual([
      "Period",
      "Holt-Winters",
      "80% interval",
      "Seasonal naive",
      "Seasonal naive with drift",
      "Bear",
      "Bull",
    ]);
    expect(within(detail).getByRole("table", { name: /growth adjustment/ })).toBeInTheDocument();
    const realized = within(detail).getByRole("table", { name: /compared with the actuals/ });
    expect(within(realized).getAllByRole("row")).toHaveLength(1 + revenue.realized.length);
    expect(within(detail).getByText(/Changed after first filing: FY2021 Q4/)).toBeInTheDocument();
  });

  it("reads the chart with the keyboard", async () => {
    stubApi(routes([revenue]));
    renderWithClient(<ForecastingView />);
    const chart = await screen.findByRole("group", { name: /actual history and Holt-Winters forecast/ });
    fireEvent.focus(chart);
    const model = revenue.series.find((s) => s.series === "holt_winters" && s.scenario === "base")!.points.at(-1)!;
    await waitFor(() => expect(chart).toHaveTextContent(`${model.target_label}, Holt-Winters`));
    fireEvent.keyDown(chart, { key: "Home" });
    await waitFor(() => expect(chart).toHaveTextContent(`${revenue.inputs.history.at(-16)!.label}, actual`));
  });

  it("creates a run with the chosen assumptions and opens it", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi({
      ...routes([]),
      "POST /api/v1/forecasts/runs": { status: 201, body: revenue },
      "/api/v1/forecasts/runs/1": { status: 200, body: revenue },
    });
    renderWithClient(<ForecastingView />);
    const form = await screen.findByRole("form", { name: "Run a forecast" });
    await waitFor(() => expect(within(form).getByLabelText("Company")).toHaveValue("9990000004"));
    await user.selectOptions(within(form).getByLabelText("Horizon"), "4");
    await user.type(within(form).getByLabelText("As of (optional)"), "2024-03-01");
    await user.clear(within(form).getByLabelText("Bull (pp)"));
    await user.type(within(form).getByLabelText("Bull (pp)"), "8");
    await user.click(within(form).getByRole("button", { name: "Run forecast" }));
    await screen.findByRole("region", { name: "Run #1: Revenue forecast" });
    const post = fetchMock.mock.calls.map(([input]) => input as Request).find((r) => r.method === "POST")!;
    expect(await post.json()).toEqual({
      target: "revenue",
      model: "holt_winters",
      horizon: 4,
      cik: "9990000004",
      symbol: null,
      as_of: "2024-03-01",
      bull_growth_pp: 8,
      bear_growth_pp: -5,
    });
  });

  it("switches to returns, where there are no scenarios, and lists the refusal reasons", async () => {
    const user = userEvent.setup();
    stubApi({
      ...routes([]),
      "/api/v1/securities": {
        status: 200,
        body: {
          items: [
            {
              symbol: "SYNTH-TREND",
              name: "SYNTH-TREND (SYNTHETIC)",
              exchange: null,
              currency: "USD",
              security_type: "stock",
              coverage: [
                {
                  source: { code: "price_csv_import", source_name: "User-provided price CSV", user_provided: true, attribution: null, adjustment_basis: null },
                  prices: 50,
                  first_date: "2024-01-02",
                  last_date: "2024-03-08",
                  latest_close: "100.00",
                  warnings: 0,
                },
              ],
              valuation_source: "price_csv_import",
            },
          ],
        },
      },
      "POST /api/v1/forecasts/runs": {
        status: 422,
        body: {
          type: "urn:finsight:problem:validation-error",
          title: "Invalid request",
          status: 422,
          detail: "ridge_momentum needs at least 143 daily returns; 49 available.",
        },
      },
    });
    renderWithClient(<ForecastingView />);
    await user.click(await screen.findByRole("radio", { name: "Return" }));
    const form = screen.getByRole("form", { name: "Run a forecast" });
    expect(within(form).queryByLabelText("Bull (pp)")).toBeNull();
    expect(within(form).getByLabelText("Horizon")).toHaveValue("21");
    await waitFor(() => expect(within(form).getByLabelText("Security")).toHaveValue("SYNTH-TREND"));
    await user.click(within(form).getByRole("button", { name: "Run forecast" }));
    const alert = await within(form).findByRole("alert");
    expect(alert).toHaveTextContent("The forecast was not run");
    expect(alert).toHaveTextContent("needs at least 143 daily returns");
  });

  it("deletes a run only after a named confirmation", async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi({ ...routes([revenue]), "DELETE /api/v1/forecasts/runs/1": { status: 204, body: null } });
    renderWithClient(<ForecastingView />);
    const detail = await screen.findByRole("region", { name: "Run #1: Revenue forecast" });
    await user.click(within(detail).getByRole("button", { name: "Delete run" }));
    expect(fetchMock.mock.calls.some(([input]) => (input as Request).method === "DELETE")).toBe(false);
    await user.click(within(detail).getByRole("button", { name: "Delete run #1" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([input]) => (input as Request).method === "DELETE")).toBe(true));
  });
});
