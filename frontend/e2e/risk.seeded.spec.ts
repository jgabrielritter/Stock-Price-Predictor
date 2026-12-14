/**
 * Phase 5 exit flow over a SEEDED stack: stored rates → security risk with a chosen benchmark →
 * correlation → a portfolio's risk and concentration.
 *
 * Run with E2E_SEEDED=1 against an API in development or test mode whose database was seeded by
 * backend/tests/e2e_seed.py. Every price and rate is SYNTHETIC, imported through the real CSV
 * pipelines as user-provided files: SYNTH-MKT (benchmark), FXDV and FXIN (the tickers of two
 * synthetic fixture companies, both SIC division D) over 130 weekdays from 2024-01-02, and a
 * DTB3 series over the same dates with one date left blank. Nothing contacts FRED or a price
 * provider.
 *
 * The measures themselves are checked by hand-computed backend tests; here the browser must
 * show exactly what the API returns, and must never show a value the API marked unavailable.
 */

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const NAME = "E2E synthetic risk portfolio";

type Measure = { status: string; value: string | null; reason: string | null };
type Risk = {
  window: { observations: number };
  measures: { volatility: Measure; sharpe: Measure; beta: Measure; correlation: Measure };
  statement: string;
};
type PortfolioRisk = Risk & {
  concentration: { status: string; hhi: string | null; top_1_name: string | null };
  sector_concentration: { concentration: { status: string; hhi: string | null }; unclassified_weight: string };
};

async function apiJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}/api/v1${path}`);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

async function removeLeftovers(request: APIRequestContext) {
  const list = await apiJson<{ items: { id: number; name: string }[] }>(request, "/portfolios");
  for (const portfolio of list.items.filter((item) => item.name === NAME)) {
    await request.delete(`${API}/api/v1/portfolios/${portfolio.id}`);
  }
}

async function record(page: Page, type: string, fields: Record<string, string>) {
  const form = page.getByRole("form", { name: "Record a transaction" });
  await form.getByLabel("Type").selectOption({ label: type });
  for (const [label, value] of Object.entries(fields)) {
    await form.getByLabel(label, { exact: true }).fill(value);
  }
  await form.getByRole("button", { name: `Record ${type.toLowerCase()}` }).click();
  // The form clears its amount fields once the transaction is stored; wait for that before the
  // next entry, or the clearing can wipe what was typed for it.
  const last = Object.keys(fields).at(-1) ?? "";
  await expect(form.getByLabel(last, { exact: true })).toHaveValue("");
}

const two = (value: string | null) => Number(value).toFixed(2);

test("security risk, correlation and stored rates match the API", async ({ page, request }) => {
  const api = await apiJson<Risk>(request, "/risk/securities/FXDV?benchmark=SYNTH-MKT&window=252");
  expect(api.statement).toBe("Historical measures; not a forecast.");
  expect(api.window.observations).toBe(129);
  for (const name of ["volatility", "sharpe", "beta", "correlation"] as const) {
    expect(api.measures[name].status, name).toBe("available");
  }

  await page.goto("/risk");
  await expect(page.getByRole("heading", { level: 1, name: "Risk analytics" })).toBeVisible();

  // The stored rates are listed with their user-provided label.
  const rates = page.getByRole("region", { name: "Risk-free rate" });
  const dtb3 = rates.getByRole("row", { name: /DTB3/ });
  await expect(dtb3).toContainText("129");
  await expect(dtb3.getByText("User-provided")).toBeVisible();

  const panel = page.getByRole("region", { name: "Security risk" });
  await panel.getByLabel("Security", { exact: true }).selectOption("FXDV");
  await panel.getByLabel("Benchmark symbol").fill("SYNTH-MKT");
  await panel.getByRole("button", { name: "Apply benchmark" }).click();
  await expect(panel.getByText("Historical measures; not a forecast.")).toBeVisible();
  const grid = panel.getByLabel("Risk measures");
  await expect(grid.getByTitle(/Annualized mean excess/)).toContainText(two(api.measures.sharpe.value));
  await expect(grid.getByTitle(/Covariance of excess returns/)).toContainText(two(api.measures.beta.value));
  await expect(grid.getByTitle(/Pearson correlation/)).toContainText(two(api.measures.correlation.value));
  await expect(grid).not.toContainText("Unavailable");
  await expect(panel.getByLabel("Risk warnings")).toContainText(/user-provided/i);

  // A 60-day window still has enough history.
  await panel.getByRole("radio", { name: "60 days" }).check();
  await expect(panel.getByText(/60 of 60 daily returns/)).toBeVisible();

  // Correlation: SYNTH-A has five prices, so its pairs say why instead of showing a number.
  const correlation = page.getByRole("region", { name: "Correlation" });
  await correlation.getByLabel(/Symbols/).fill("FXDV, FXIN, SYNTH-MKT, SYNTH-A");
  await correlation.getByRole("button", { name: "Compare" }).click();
  const table = correlation.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveText(["FXDV", "FXIN", "SYNTH-MKT", "SYNTH-A"]);
  const row = (symbol: string) =>
    table.getByRole("row").filter({ has: page.getByRole("rowheader", { name: symbol, exact: true }) });
  // Each pair uses the dates both share, so the short series limits only its own pairs.
  await expect(row("SYNTH-A")).toContainText("Not enough history");
  await expect(row("SYNTH-MKT").getByText("Not enough history")).toHaveCount(1);
  const matrix = await apiJson<{ cells: { a: string; b: string; value: string | null }[] }>(
    request,
    "/risk/correlation?symbols=FXDV,SYNTH-MKT&window=252",
  );
  await expect(row("FXDV")).toContainText(two(matrix.cells[0].value));
});

test("a portfolio's risk panel shows its measures and sector concentration", async ({ page, request }) => {
  await removeLeftovers(request);
  await page.goto("/portfolios");
  const create = page.getByRole("form", { name: "Create a portfolio" });
  await create.getByLabel("Name", { exact: true }).fill(NAME);
  await create.getByLabel("Benchmark symbol (optional)").fill("SYNTH-MKT");
  await create.getByRole("button", { name: "Create portfolio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: NAME })).toBeVisible();
  const id = page.url().split("/").at(-1);
  expect(id).toMatch(/^\d+$/);

  const ledger = page.getByRole("region", { name: "Ledger" });
  await record(page, "Deposit", { "Trade date": "2024-01-02", "Amount (USD)": "10000" });
  await expect(ledger.getByRole("row", { name: /Deposit/ })).toBeVisible();
  await record(page, "Buy", { "Trade date": "2024-01-02", Symbol: "FXDV", "Quantity (shares)": "100", "Price per share (USD)": "50" });
  await expect(ledger.getByRole("row", { name: /FXDV/ })).toBeVisible();
  await record(page, "Buy", { "Trade date": "2024-01-02", Symbol: "FXIN", "Quantity (shares)": "50", "Price per share (USD)": "80" });
  await expect(ledger.getByRole("row", { name: /FXIN/ })).toBeVisible();

  const api = await apiJson<PortfolioRisk>(request, `/risk/portfolios/${id}?window=252`);
  expect(api.measures.sharpe.status).toBe("available");
  expect(api.measures.beta.status).toBe("available");
  expect(api.concentration.status).toBe("available");
  // Both holdings are SIC division D, so the sector HHI is exactly 1.
  expect(api.sector_concentration.concentration.status).toBe("available");
  expect(Number(api.sector_concentration.concentration.hhi)).toBe(1);
  expect(Number(api.sector_concentration.unclassified_weight)).toBe(0);

  const panel = page.getByRole("region", { name: "Risk" });
  await expect(panel.getByText("Historical measures; not a forecast.")).toBeVisible();
  await expect(panel.getByLabel("Risk measures").getByTitle(/Annualized mean excess/)).toContainText(
    two(api.measures.sharpe.value),
  );
  const holding = panel.getByLabel("Holding concentration");
  await expect(holding.getByTitle(/Herfindahl/)).toContainText(Number(api.concentration.hhi).toFixed(3));
  await expect(holding).toContainText(api.concentration.top_1_name ?? "");
  await expect(panel.getByLabel("Sector concentration").getByTitle(/Herfindahl/)).toContainText("1.000");
  await expect(panel.getByText(/Manufacturing 100\.0%/)).toBeVisible();
  await expect(panel.getByRole("row", { name: /FXDV/ })).toContainText("SIC 3571");

  await request.delete(`${API}/api/v1/portfolios/${id}`);
});
