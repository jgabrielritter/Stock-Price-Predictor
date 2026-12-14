/**
 * Phase 6 exit flow over a SEEDED stack: a point-in-time revenue forecast with scenarios and
 * forecast-versus-actual → a return forecast → deleting a run.
 *
 * Run with E2E_SEEDED=1 against an API in development or test mode whose database was seeded by
 * backend/tests/e2e_seed.py. The company is "Fixture Seasonal Retail Co. (SYNTHETIC)" (CIK
 * 9990000004, 28 invented quarters) and the prices are SYNTH-TREND (420 invented daily returns,
 * imported through the real CSV pipeline as a user-provided file). Nothing contacts SEC or a
 * price provider.
 *
 * The models and metrics are checked by hand-computed backend tests; here the browser must show
 * exactly what the API stored, labelled as an estimate next to its baselines.
 */

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const RETAIL_NAME = "Fixture Seasonal Retail Co. (SYNTHETIC)";
const VERDICTS: Record<string, string> = {
  beats_baselines: "Beats its baselines",
  does_not_beat_baseline: "Does not beat a baseline",
  not_enough_evaluation: "Not enough evaluation",
};

type Point = { step: number; target_label: string; point: number; lower: number | null; upper: number | null };
type Run = {
  id: number;
  verdict: string;
  train_end: string;
  series: { series: string; scenario: string; points: Point[] }[];
  realized: { series: string; step: number }[];
  inputs: { restated_periods: string[] };
};

const usd = (value: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    notation: "compact",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
const signedPercent = (value: number) =>
  new Intl.NumberFormat("en-US", {
    style: "percent",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  }).format(value);

async function apiJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}/api/v1${path}`);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

async function removeRuns(request: APIRequestContext) {
  const list = await apiJson<{ items: { id: number }[] }>(request, "/forecasts/runs");
  for (const run of list.items) await request.delete(`${API}/api/v1/forecasts/runs/${run.id}`);
}

async function latestRun(request: APIRequestContext): Promise<Run> {
  const list = await apiJson<{ items: { id: number }[] }>(request, "/forecasts/runs");
  return apiJson<Run>(request, `/forecasts/runs/${list.items[0]!.id}`);
}

async function runForecast(page: Page, fields: { select: Record<string, string>; asOf?: string }) {
  const form = page.getByRole("form", { name: "Run a forecast" });
  for (const [label, option] of Object.entries(fields.select)) {
    await form.getByLabel(label, { exact: true }).selectOption({ label: option });
  }
  await form.getByLabel("As of (optional)").fill(fields.asOf ?? "");
  await form.getByRole("button", { name: "Run forecast" }).click();
}

test.beforeEach(async ({ request }) => removeRuns(request));
test.afterAll(async ({ request }) => removeRuns(request));

test("a point-in-time revenue forecast shows the stored estimate, baselines, scenarios and actuals", async ({ page, request }) => {
  await page.goto("/forecasting");
  await expect(page.getByText("No forecasts yet")).toBeVisible();
  await runForecast(page, {
    select: { Company: RETAIL_NAME, Model: "Holt-Winters", Horizon: "4 quarters" },
    asOf: "2024-03-01",
  });
  const run = await (async () => {
    await expect(page.getByRole("region", { name: /^Run #\d+: Revenue forecast$/ })).toBeVisible();
    return latestRun(request);
  })();
  // Point in time: the FY2024 Q1 10-Q was filed 2024-05-05, so the last quarter is FY2023 Q4.
  expect(run.train_end).toBe("2023-12-31");

  const detail = page.getByRole("region", { name: `Run #${run.id}: Revenue forecast` });
  await expect(detail.getByText("Estimate", { exact: true })).toBeVisible();
  await expect(detail.getByRole("status", { name: "Baseline comparison" })).toContainText(VERDICTS[run.verdict]!);
  await expect(detail.getByRole("group", { name: /actual history and Holt-Winters forecast/ })).toBeVisible();

  const table = detail.getByRole("table", { name: /Forecast by step/ });
  const model = run.series.find((s) => s.series === "holt_winters" && s.scenario === "base")!;
  const bull = run.series.find((s) => s.series === "holt_winters" && s.scenario === "bull")!;
  for (const point of model.points) {
    const row = table.getByRole("row", { name: new RegExp(`^${point.target_label} `) });
    await expect(row.getByRole("cell").first()).toHaveText(usd(point.point));
    await expect(row.getByRole("cell").last()).toHaveText(usd(bull.points[point.step - 1]!.point));
  }

  await expect(detail.getByRole("table", { name: /growth adjustment/ }).getByRole("row")).toHaveCount(6);
  // Every FY2024 quarter has been filed since, so each forecast step now has an actual.
  await expect(detail.getByRole("table", { name: /compared with the actuals/ }).getByRole("row")).toHaveCount(
    1 + run.realized.length,
  );
  expect(run.realized).toHaveLength(12);
  expect(run.inputs.restated_periods).toEqual(["FY2021 Q4"]);
  await expect(detail.getByText(/Changed after first filing: FY2021 Q4\./)).toBeVisible();
});

test("a return forecast is compared with the random walk, and a run can be deleted", async ({ page, request }) => {
  await page.goto("/forecasting");
  await page.getByRole("radio", { name: "Return" }).check();
  await runForecast(page, { select: { Security: "SYNTH-TREND", Horizon: "21 trading days" } });
  await expect(page.getByRole("region", { name: /^Run #\d+: Return forecast$/ })).toBeVisible();
  const run = await latestRun(request);
  const detail = page.getByRole("region", { name: `Run #${run.id}: Return forecast` });
  await expect(detail.getByRole("status", { name: "Baseline comparison" })).toContainText(VERDICTS[run.verdict]!);
  const point = run.series.find((s) => s.series === "ridge_momentum")!.points[0]!;
  const table = detail.getByRole("table", { name: /Forecast by step/ });
  await expect(table.getByRole("cell").first()).toHaveText(signedPercent(point.point));
  await expect(detail.getByRole("columnheader", { name: "Zero return (random walk)" })).toBeVisible();
  await expect(detail.getByText(/close to unpredictable/)).toBeVisible();

  await detail.getByRole("button", { name: "Delete run" }).click();
  await detail.getByRole("button", { name: `Delete run #${run.id}` }).click();
  await expect(page.getByText("No forecasts yet")).toBeVisible();
  const list = await apiJson<{ items: unknown[] }>(request, "/forecasts/runs");
  expect(list.items).toHaveLength(0);
});
