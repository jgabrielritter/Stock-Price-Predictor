/**
 * Statements, ratios and the metric popover, rendered from API responses captured over the
 * SYNTHETIC SEC fixtures (scripts/capture-analytics-fixtures.sh). Expected values are the
 * hand-computed FY2024 figures in backend/tests/unit/test_company_metrics.py; the UI must show
 * the API values, only rounded for display.
 */

import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CompanyRatios } from "@/features/analytics/CompanyRatios";
import { FinancialStatements } from "@/features/analytics/FinancialStatements";
import { formatMetricValue, reasonText } from "@/features/analytics/labels";
import { niceTicks } from "@/features/analytics/TrendChart";
import type { CompanyMetrics, FactLineage, MetricDefinitionList, StatementTable } from "@/lib/api/client";

import comparisonFixture from "../fixtures/analytics/SYNTHETIC_comparison_annual.json";
import incomeAnnual from "../fixtures/analytics/SYNTHETIC_devices_income_annual.json";
import incomeTtm from "../fixtures/analytics/SYNTHETIC_devices_income_ttm.json";
import metricsAnnual from "../fixtures/analytics/SYNTHETIC_devices_metrics_annual.json";
import revenueSource from "../fixtures/analytics/SYNTHETIC_devices_revenue_fy2024_source.json";
import definitions from "../fixtures/analytics/metric_definitions.json";
import { renderWithClient, stubApi } from "../utils";

const DEVICES = "9990000001";
const annual = incomeAnnual as StatementTable;
const ttm = incomeTtm as StatementTable;
const metrics = metricsAnnual as CompanyMetrics;
const source = revenueSource as FactLineage;

const revenueCells = (table: StatementTable) =>
  table.rows.find((row) => row.line_item.metric === "revenue")!.cells;

describe("captured fixtures", () => {
  it("are synthetic and carry the hand-computed FY2024 values", () => {
    expect(comparisonFixture.companies[0]?.name).toContain("(SYNTHETIC)");
    const value = (id: string) => metrics.metrics.find((m) => m.metric_id === id)!.results[1]!.value_exact;
    expect(Number(value("gross_margin")).toFixed(6)).toBe("0.403321");
    expect(Number(value("return_on_equity")).toFixed(6)).toBe("0.088235");
    expect(value("inventory_turnover")).toBe("6.25");
    expect(value("free_cash_flow")).toBe("108000000");
  });
});

describe("FinancialStatements", () => {
  it("shows the annual statement and opens the SEC source of a value", async () => {
    const revenueFact = revenueCells(annual)[1]!.fact_ids[0]!;
    stubApi({
      [`/api/v1/companies/${DEVICES}/statements/income_statement`]: { status: 200, body: annual },
      [`/api/v1/companies/${DEVICES}/facts/${revenueFact}/source`]: { status: 200, body: source },
    });
    const user = userEvent.setup();
    renderWithClient(<FinancialStatements cik={DEVICES} />);

    const table = await screen.findByRole("table", { name: "Income statement, annual" });
    const revenue = within(table).getByRole("row", { name: /^Revenue/ });
    expect(within(revenue).getByText("$421.50M")).toBeInTheDocument();
    expect(within(revenue).getByText("$400.00M")).toBeInTheDocument();
    expect(within(revenue).getByTitle("Restated in a later filing")).toBeInTheDocument();
    const operating = within(table).getByRole("row", { name: /^Operating income/ });
    expect(within(operating).getAllByText("Not reported")).toHaveLength(2);
    expect(within(operating).queryByText("$0")).toBeNull();

    await user.click(within(table).getByRole("button", { name: /Source of Revenue FY2024/ }));
    const panel = await screen.findByRole("region", { name: "Source of the selected value" });
    expect(within(panel).getByRole("heading", { name: "Source: Revenue, FY2024" })).toHaveFocus();
    const lineage = await within(panel).findByRole("table", { name: "Original SEC facts" });
    expect(within(lineage).getByText("421,500,000 USD")).toBeInTheDocument();
  });

  it("lists all four quarterly facts behind a trailing twelve months value", async () => {
    const factIds = revenueCells(ttm)[0]!.fact_ids;
    expect(factIds).toHaveLength(4);
    const fetchMock = stubApi({
      [`/api/v1/companies/${DEVICES}/statements/income_statement`]: { status: 200, body: annual },
      ...Object.fromEntries(
        factIds.map((id) => [`/api/v1/companies/${DEVICES}/facts/${id}/source`, { status: 200, body: source }]),
      ),
    });
    const user = userEvent.setup();
    renderWithClient(<FinancialStatements cik={DEVICES} />);
    await screen.findByRole("table", { name: "Income statement, annual" });

    stubApi({
      [`/api/v1/companies/${DEVICES}/statements/income_statement`]: { status: 200, body: ttm },
      ...Object.fromEntries(
        factIds.map((id) => [`/api/v1/companies/${DEVICES}/facts/${id}/source`, { status: 200, body: source }]),
      ),
    });
    expect(fetchMock).toHaveBeenCalled();
    await user.click(screen.getByRole("radio", { name: "TTM" }));
    const table = await screen.findByRole("table", { name: "Income statement, trailing twelve months" });
    expect(within(table).getByRole("columnheader", { name: /Q4 FY2024/ })).toBeInTheDocument();

    await user.click(within(table).getByRole("button", { name: /Source of Revenue Q4 FY2024/ }));
    const panel = await screen.findByRole("region", { name: "Source of the selected value" });
    expect(within(panel).getByText(/sum of four quarters/)).toBeInTheDocument();
    expect(await within(panel).findAllByRole("table", { name: "Original SEC facts" })).toHaveLength(4);
  });
});

describe("CompanyRatios", () => {
  function stub() {
    return stubApi({
      [`/api/v1/companies/${DEVICES}/metrics`]: { status: 200, body: metrics },
      "/api/v1/metrics/definitions": { status: 200, body: definitions as MetricDefinitionList },
    });
  }

  it("shows API values in their display format, and a reason instead of zero", async () => {
    stub();
    renderWithClient(<CompanyRatios cik={DEVICES} />);
    const table = await screen.findByRole("table", { name: "Financial ratios, annual" });
    const cell = (metric: string, column: number) =>
      within(within(table).getByRole("row", { name: new RegExp(`^${metric.replace(/[()]/g, "\\$&")} How is`) })).getAllByRole("cell")[column];

    // Columns are newest first: [FY2024, FY2023].
    expect(cell("Gross margin", 0)).toHaveTextContent("40.3%");
    expect(cell("Gross margin", 0)).toHaveAttribute("title", metrics.metrics.find((m) => m.metric_id === "gross_margin")!.results[1]!.value_exact!);
    expect(cell("Return on equity (ROE)", 0)).toHaveTextContent("8.8%");
    expect(cell("Current ratio", 0)).toHaveTextContent("1.50×");
    expect(cell("Inventory turnover", 0)).toHaveTextContent("6.25×");
    expect(cell("Free cash flow", 0)).toHaveTextContent("$108.00M");
    expect(cell("Return on assets (ROA)", 1)).toHaveTextContent("Unavailable");
    expect(cell("Return on assets (ROA)", 1)).toHaveAttribute(
      "title",
      "Missing input: total assets. See the inputs for the period it was needed for.",
    );
    expect(cell("Net income growth", 0)).toHaveTextContent("Not meaningful");
    expect(within(table).getByRole("columnheader", { name: "Efficiency" })).toBeInTheDocument();
  });

  it("explains how a metric is calculated in a popover that Escape closes", async () => {
    stub();
    const user = userEvent.setup();
    renderWithClient(<CompanyRatios cik={DEVICES} />);
    const table = await screen.findByRole("table", { name: "Financial ratios, annual" });
    const button = within(table).getByRole("button", { name: "How is Gross margin calculated?" });
    await user.click(button);
    const dialog = await screen.findByRole("dialog", { name: "How Gross margin is calculated" });
    expect(within(dialog).getByText("Gross profit / Revenue")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Read the methodology section" })).toHaveAttribute(
      "href",
      expect.stringContaining("FINANCIAL_METHODOLOGY.md#"),
    );
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button).toHaveFocus();
  });

  it("shows a selected metric's trend, values by period and the inputs behind a value", async () => {
    stub();
    const user = userEvent.setup();
    renderWithClient(<CompanyRatios cik={DEVICES} />);
    const table = await screen.findByRole("table", { name: "Financial ratios, annual" });
    await user.click(within(table).getByRole("button", { name: "Return on equity (ROE)" }));

    const detail = screen.getByRole("region", { name: "Return on equity (ROE) detail" });
    const chart = within(detail).getByRole("group", { name: /Return on equity \(ROE\), annual trend chart/ });
    fireEvent.focus(chart);
    expect(within(detail).getByText("FY2024: 8.8%")).toBeInTheDocument();
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(within(detail).getByText("FY2023: Unavailable")).toBeInTheDocument();

    const byPeriod = within(detail).getByRole("table", { name: "Return on equity (ROE) by period" });
    expect(within(byPeriod).getByText(/^Missing input: equity attributable to parent\./)).toBeInTheDocument();

    await user.click(within(byPeriod).getByRole("button", { name: "Inputs for FY2024" }));
    const inputs = within(detail).getByRole("table", { name: "Inputs for Return on equity (ROE), FY2024" });
    expect(within(inputs).getByText("Opening balance (one year earlier)")).toBeInTheDocument();
    expect(within(inputs).getAllByRole("button", { name: /^Source of/ }).length).toBeGreaterThanOrEqual(3);
  });
});

describe("analytics formatting", () => {
  it("formats by display format and never turns a missing value into zero", () => {
    expect(formatMetricValue(0.4033214709371293, "percent", "USD")).toBe("40.3%");
    expect(formatMetricValue(1.5, "multiple", "USD")).toBe("1.50×");
    expect(formatMetricValue(108000000, "currency", "USD")).toBe("$108.00M");
    expect(formatMetricValue(null, "percent", "USD")).toBe("—");
  });

  it("explains reasons in plain language", () => {
    expect(reasonText("missing_input:total_assets")).toBe(
      "Missing input: total assets. See the inputs for the period it was needed for.",
    );
    expect(reasonText("cost_of_revenue_not_reported")).toMatch(/does not report cost of revenue/);
    expect(reasonText("non_positive_average_equity")).toBe("Average equity is zero or negative.");
  });

  it("chooses round axis ticks that include zero", () => {
    expect(niceTicks(0.03, 0.09)).toEqual([0, 0.025, 0.05, 0.075, 0.1]);
    expect(niceTicks(-2.67, 0.5)).toEqual([-3, -2, -1, 0, 1]);
    expect(niceTicks(1.5, 1.5)).toEqual([0, 0.5, 1, 1.5]);
  });
});
