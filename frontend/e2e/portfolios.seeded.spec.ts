/**
 * Phase 4 exit flow over a SEEDED stack: stored prices → create a portfolio → record a deposit
 * and a buy → holdings and returns → a sell → an oversell refused → void → delete.
 *
 * Run with E2E_SEEDED=1 against an API in development or test mode whose database was seeded by
 * backend/tests/e2e_seed.py. The prices are SYNTHETIC (SYNTH-A and SYNTH-IDX, imported through
 * the real CSV pipeline as user-provided prices); they are not market data and nothing here
 * contacts a price provider.
 *
 * Seeded closes, 2024-01-02 to 2024-01-08:
 *   SYNTH-A    100, 102, 104, 103, 110
 *   SYNTH-IDX  400, 404, 408, 406, 420
 *
 * Hand-computed expectations:
 *   deposit 10,000 and buy 50 SYNTH-A at 100 with 5 fees on 2024-01-02
 *     cash 10,000 − 5,005 = 4,995; basis 5,005; average cost 100.10
 *     market value 50 × 110 = 5,500; total 10,495; unrealized 5,500 − 5,005 = +495
 *     no flows after day one, so TWR = 10,495 / 10,000 − 1 = +4.95%
 *     benchmark 420 / 400 − 1 = +5.00% (adjusted close, base on the start date)
 *   sell 20 at 110 on 2024-01-08, FIFO
 *     realized 20 × 110 − 20 × 100.10 = +198; cash 7,195; total still 10,495
 */

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const NAME = "E2E synthetic portfolio";

type Holdings = { totals: Record<string, string> };
type Performance = { status: string; twr: string | null; benchmark: { total_return: string | null } | null };

async function apiJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}/api/v1${path}`);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

/** A failed earlier run may have left the portfolio behind; start from a clean list. */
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
}

test("prices, portfolio ledger, holdings, returns and void use hand-checked values", async ({
  page,
  request,
}) => {
  await removeLeftovers(request);

  // Stored prices are listed and labelled as user-provided.
  await page.goto("/portfolios");
  const prices = page.getByRole("region", { name: "Prices" });
  const stockRow = prices.getByRole("row", { name: /SYNTH-A/ });
  await expect(stockRow).toBeVisible();
  await expect(stockRow.getByText("User-provided")).toBeVisible();
  await expect(prices.getByRole("row", { name: /SYNTH-IDX/ })).toBeVisible();

  // Create the portfolio; the app opens it.
  const create = page.getByRole("form", { name: "Create a portfolio" });
  await create.getByLabel("Name", { exact: true }).fill(NAME);
  await create.getByLabel("Benchmark symbol (optional)").fill("SYNTH-IDX");
  await create.getByRole("radio", { name: "FIFO" }).check();
  await create.getByRole("button", { name: "Create portfolio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: NAME })).toBeVisible();
  const id = page.url().split("/").at(-1);
  expect(id).toMatch(/^\d+$/);

  await record(page, "Deposit", { "Trade date": "2024-01-02", "Amount (USD)": "10000" });
  const ledger = page.getByRole("region", { name: "Ledger" });
  await expect(ledger.getByRole("row", { name: /Deposit/ })).toBeVisible();
  await record(page, "Buy", {
    "Trade date": "2024-01-02",
    Symbol: "SYNTH-A",
    "Quantity (shares)": "50",
    "Price per share (USD)": "100",
    "Fees (USD, optional)": "5",
  });
  await expect(ledger.getByRole("row", { name: /Buy/ })).toBeVisible();

  // API values equal the hand-computed ones before the browser is checked.
  let holdings = await apiJson<Holdings>(request, `/portfolios/${id}/holdings`);
  expect(Number(holdings.totals.cash)).toBe(4995);
  expect(Number(holdings.totals.cost_basis)).toBe(5005);
  expect(Number(holdings.totals.market_value)).toBe(5500);
  expect(Number(holdings.totals.total_value)).toBe(10495);
  expect(Number(holdings.totals.unrealized_pnl)).toBe(495);
  const performance = await apiJson<Performance>(request, `/portfolios/${id}/performance`);
  expect(performance.status).toBe("available");
  expect(Number(performance.twr)).toBeCloseTo(0.0495, 10);
  expect(Number(performance.benchmark?.total_return)).toBeCloseTo(0.05, 10);

  const tiles = page.getByLabel("Portfolio summary");
  await expect(tiles).toContainText("$10,495.00");
  await expect(tiles).toContainText("$4,995.00");
  await expect(tiles).toContainText("$5,500.00");
  await expect(tiles).toContainText("+$495.00");

  const holdingRow = page.getByRole("region", { name: "Holdings" }).getByRole("row", { name: /SYNTH-A/ });
  await expect(holdingRow).toContainText("$100.10");
  await expect(holdingRow).toContainText("$110.00");
  await expect(holdingRow).toContainText("stale");
  await expect(holdingRow.getByText("User-provided")).toBeVisible();

  // The prices end in January 2024, so the stale and user-provided warnings must show.
  const warnings = page.getByRole("region", { name: "Warnings" });
  await expect(warnings).toContainText("Stale price");
  await expect(warnings).toContainText("User-provided prices");

  const returns = page.getByRole("region", { name: "Performance" });
  await expect(returns).toContainText("+4.95%");
  await expect(returns).toContainText("+5.00%");
  await expect(returns.getByRole("group", { name: /Cumulative return chart/ })).toBeVisible();

  // A FIFO sell realizes 198.
  await record(page, "Sell", {
    "Trade date": "2024-01-08",
    Symbol: "SYNTH-A",
    "Quantity (shares)": "20",
    "Price per share (USD)": "110",
  });
  await expect(tiles).toContainText("+$198.00");
  await expect(tiles).toContainText("$7,195.00");
  holdings = await apiJson<Holdings>(request, `/portfolios/${id}/holdings`);
  expect(Number(holdings.totals.realized_pnl)).toBe(198);
  expect(Number(holdings.totals.total_value)).toBe(10495);

  // Selling more than is held is refused and nothing changes.
  await record(page, "Sell", {
    "Trade date": "2024-01-08",
    Symbol: "SYNTH-A",
    "Quantity (shares)": "100",
    "Price per share (USD)": "110",
  });
  const refusal = page.getByRole("form", { name: "Record a transaction" }).getByRole("alert");
  await expect(refusal).toContainText("Transaction not recorded");
  await expect(tiles).toContainText("$7,195.00");

  // Voiding the sell keeps it in the ledger, struck through, and reverses its effect.
  const sellRow = ledger.getByRole("row", { name: /Sell/ });
  await sellRow.getByRole("button", { name: /^Void/ }).click();
  await sellRow.getByLabel("Reason").fill("Entered in error (e2e)");
  await sellRow.getByRole("button", { name: "Void transaction" }).click();
  await expect(ledger.getByText("Voided: Entered in error (e2e)")).toBeVisible();
  await expect(tiles).toContainText("$4,995.00");

  // Deleting needs the typed name.
  const remove = page.getByRole("form", { name: "Delete portfolio" });
  const button = remove.getByRole("button", { name: "Delete portfolio" });
  await expect(button).toBeDisabled();
  await remove.getByLabel(/to confirm/).fill(NAME);
  await button.click();
  await expect(page).toHaveURL(/\/portfolios$/);
  await expect(page.getByRole("link", { name: NAME })).toHaveCount(0);
});
