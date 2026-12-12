/**
 * Phase 3 exit flow over a SEEDED stack: search → company → statements → metric popover →
 * compare two companies. Run with E2E_SEEDED=1 against an API whose database was seeded by
 * backend/tests/e2e_seed.py from the SYNTHETIC SEC fixtures.
 *
 * Each value is checked three ways: the hand-computed figure (backend/tests/unit/
 * test_company_metrics.py), the API value, and the text the browser shows. The companies are
 * invented test fixtures, not real company data, and nothing here contacts SEC.
 */

import { expect, test, type APIRequestContext, type Locator } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const DEVICES = "9990000001";
const INDUSTRIAL = "9990000002";
const DEVICES_NAME = "Fixture Devices Inc. (SYNTHETIC)";
const INDUSTRIAL_NAME = "Fixture Industrial Corp. (SYNTHETIC)";

/** Hand-computed values, quantized to six decimals, and how the UI rounds them for display. */
const DEVICES_FY2024 = {
  gross_margin: { hand: "0.403321", shown: "40.3%", label: "Gross margin" }, // 340 / 843
  return_on_equity: { hand: "0.088235", shown: "8.8%", label: "Return on equity (ROE)" }, // 30 / 340
  current_ratio: { hand: "1.500000", shown: "1.50×", label: "Current ratio" },
  debt_ratio: { hand: "0.631579", shown: "63.2%", label: "Debt ratio" },
  inventory_turnover: { hand: "6.250000", shown: "6.25×", label: "Inventory turnover" },
  free_cash_flow: { hand: "108000000.000000", shown: "$108.00M", label: "Free cash flow" },
} as const;

const INDUSTRIAL_FY2020 = {
  debt_ratio: { hand: "1.250000", shown: "125.0%", label: "Debt ratio" }, // 500000 / 400000
  net_income_growth: { hand: "-2.666667", shown: "-266.7%", label: "Net income growth" }, // (-50000 - 30000) / 30000
} as const;

const six = (exact: string | null) => (exact === null ? null : Number(exact).toFixed(6));

type ApiResult = { metric_id: string; value_exact: string | null; status: string };

async function apiJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}/api/v1${path}`);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

function metricRow(table: Locator, label: string): Locator {
  const escaped = label.replace(/[()]/g, "\\$&");
  return table.getByRole("row", { name: new RegExp(`^${escaped} How is`) });
}

test("search, company, statements, metric popover and comparison show hand-checked API values", async ({
  page,
  request,
}) => {
  // API values equal the hand-computed ones before anything is checked in the browser.
  const metrics = await apiJson<{ metrics: { metric_id: string; results: ApiResult[] }[] }>(
    request,
    `/companies/${DEVICES}/metrics?view=annual`,
  );
  for (const [id, expected] of Object.entries(DEVICES_FY2024)) {
    const result = metrics.metrics.find((metric) => metric.metric_id === id)!.results.at(-1)!;
    expect(six(result.value_exact), id).toBe(expected.hand);
  }

  // Overview lists only ingested companies.
  await page.goto("/");
  await expect(
    page.getByRole("region", { name: "Ingested companies" }).getByRole("link", { name: DEVICES_NAME }),
  ).toBeVisible();

  // Search.
  await page.goto("/companies");
  await page.getByLabel("Name, ticker or CIK").fill("Devices");
  await page.getByLabel("Name, ticker or CIK").press("Enter");
  const results = page.getByRole("table", { name: "Companies" });
  await expect(results.getByRole("link", { name: INDUSTRIAL_NAME })).toHaveCount(0);
  await results.getByRole("link", { name: DEVICES_NAME }).click();
  await expect(page.getByRole("heading", { level: 1, name: DEVICES_NAME })).toBeVisible();

  // Statements: FY2024 revenue (restated by a 10-K/A) and its SEC source.
  const statements = page.getByRole("region", { name: "Financial statements" });
  const income = statements.getByRole("table", { name: "Income statement, annual" });
  const revenue = income.getByRole("row", { name: /^Revenue/ });
  await expect(revenue.getByRole("button", { name: /Source of Revenue FY2024/ })).toContainText("$421.50M");
  await revenue.getByRole("button", { name: /Source of Revenue FY2024/ }).click();
  const source = statements.getByRole("region", { name: "Source of the selected value" });
  await expect(source.getByRole("cell", { name: "421,500,000 USD" }).first()).toBeVisible();
  await expect(source.getByRole("link", { name: /^10-K\/A / }).first()).toBeVisible();
  await expect(source.getByText("Restated. First reported as 420,000,000 in 9990000001-24-000012.")).toBeVisible();
  await source.getByRole("button", { name: "Close source" }).click();

  await statements.getByText("TTM", { exact: true }).click();
  const ttm = statements.getByRole("table", { name: "Income statement, trailing twelve months" });
  await expect(ttm.getByRole("button", { name: /Source of Revenue Q4 FY2024/ })).toContainText("$421.50M");
  await statements.getByText("Balance sheet", { exact: true }).click();
  await expect(
    statements.getByRole("table", { name: "Balance sheet, trailing twelve months" }),
  ).toBeVisible();

  // Ratios: displayed values are the API values, rounded for display.
  const ratios = page.getByRole("region", { name: "Financial ratios" });
  const ratioTable = ratios.getByRole("table", { name: "Financial ratios, annual" });
  for (const expected of Object.values(DEVICES_FY2024)) {
    await expect(metricRow(ratioTable, expected.label).getByRole("cell").first()).toHaveText(expected.shown);
  }

  // "How is this calculated?"
  await ratioTable.getByRole("button", { name: "How is Gross margin calculated?" }).click();
  const popover = page.getByRole("dialog", { name: "How Gross margin is calculated" });
  await expect(popover.getByText("Gross profit / Revenue")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(popover).toBeHidden();

  // Trend and inputs for one metric.
  await ratioTable.getByRole("button", { name: "Return on equity (ROE)", exact: true }).click();
  const detail = ratios.getByRole("region", { name: "Return on equity (ROE) detail" });
  await detail.getByRole("button", { name: "Inputs for FY2024" }).click();
  await expect(detail.getByRole("table", { name: "Inputs for Return on equity (ROE), FY2024" })).toBeVisible();

  // Compare two companies.
  await page.getByRole("link", { name: "Compare with other companies" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Comparisons" })).toBeVisible();
  await page.getByLabel("Add a company (name, ticker or CIK)").fill("Industrial");
  await page.getByRole("button", { name: `Add ${INDUSTRIAL_NAME}` }).click();
  await expect(page).toHaveURL(new RegExp(`ciks=${DEVICES},${INDUSTRIAL}`));

  const warnings = page.getByRole("region", { name: "Alignment warnings" });
  await expect(warnings.getByText("Fiscal years end in different months")).toBeVisible();
  await expect(warnings.getByText("No common period")).toBeVisible();
  const compared = page.getByRole("table", { name: /Metrics compared for FY2024/ });
  await expect(metricRow(compared, "Gross margin").getByRole("cell").first()).toHaveText("40.3%");
  await expect(metricRow(compared, "Gross margin").getByRole("cell").nth(1)).toHaveText("Not applicable");

  // Industrial's own fiscal year, with its hand-checked values.
  const fy2020 = await apiJson<{ metrics: { metric_id: string; results: { cik: string; result: ApiResult }[] }[] }>(
    request,
    `/comparisons?ciks=${DEVICES},${INDUSTRIAL}&view=annual&fiscal_year=2020&fiscal_period=FY`,
  );
  for (const [id, expected] of Object.entries(INDUSTRIAL_FY2020)) {
    const result = fy2020.metrics.find((metric) => metric.metric_id === id)!.results[1]!.result;
    expect(six(result.value_exact), id).toBe(expected.hand);
  }
  await page.getByRole("region", { name: "Comparison" }).getByLabel("Fiscal year").fill("2020");
  const compared2020 = page.getByRole("table", { name: /Metrics compared for FY2020/ });
  await expect(compared2020.getByText("Period not reported")).toBeVisible();
  for (const expected of Object.values(INDUSTRIAL_FY2020)) {
    await expect(metricRow(compared2020, expected.label).getByRole("cell").nth(1)).toHaveText(expected.shown);
  }
});
