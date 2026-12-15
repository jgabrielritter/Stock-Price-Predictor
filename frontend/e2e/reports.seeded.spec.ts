/**
 * Phase 7 exit flow over a SEEDED stack: export a company summary from its page → export a
 * portfolio from its page → create a comparison PDF on the Reports page → download again from
 * the stored history.
 *
 * Run with E2E_SEEDED=1 against an API in development or test mode whose database was seeded by
 * backend/tests/e2e_seed.py. The companies are the SYNTHETIC SEC fixtures and SYNTH-A has
 * invented, user-provided prices (closes 100 … 110, 2024-01-02 to 2024-01-08). Nothing contacts
 * SEC or a price provider.
 *
 * Each file is reconciled with the API: the CSV values equal the API's exact values, and the
 * downloaded bytes hash to the SHA-256 the API stored for the report.
 */

import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

import { expect, test, type APIRequestContext, type Download, type Page } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:8000";
const DEVICES = "9990000001";
const DEVICES_NAME = "Fixture Devices Inc. (SYNTHETIC)";
const INDUSTRIAL_NAME = "Fixture Industrial Corp. (SYNTHETIC)";
const PORTFOLIO = "E2E report portfolio";

type Report = { id: number; report_type: string; file_format: string; sha256: string; size_bytes: number; notices: string[] };
type Line = { table: string; row: string; row_label: string; column: string; column_label: string; value: string; unit: string; note: string };

async function apiJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API}/api/v1${path}`);
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

async function apiPost<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(`${API}/api/v1${path}`, { data });
  expect(response.ok(), `${path} answered ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

async function cleanUp(request: APIRequestContext) {
  const reports = await apiJson<{ items: { id: number }[] }>(request, "/reports");
  for (const report of reports.items) await request.delete(`${API}/api/v1/reports/${report.id}`);
  const portfolios = await apiJson<{ items: { id: number; name: string }[] }>(request, "/portfolios");
  for (const portfolio of portfolios.items.filter((item) => item.name === PORTFOLIO)) {
    await request.delete(`${API}/api/v1/portfolios/${portfolio.id}`);
  }
}

/** RFC 4180 parsing, enough for the report CSV (quoted fields, doubled quotes, CRLF). */
function parseCsv(text: string): Line[] {
  const rows: string[][] = [];
  let field = "";
  let row: string[] = [];
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (char === '"') quoted = false;
      else field += char;
    } else if (char === '"') quoted = true;
    else if (char === ",") {
      row.push(field);
      field = "";
    } else if (char === "\n") {
      row.push(field.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      field = "";
    } else field += char;
  }
  if (field || row.length) rows.push([...row, field]);
  const [header, ...body] = rows;
  expect(header).toEqual(["table", "row", "row_label", "column", "column_label", "value", "unit", "note"]);
  return body.map(([table, rowNo, row_label, column, column_label, value, unit, note]) => ({
    table: table!,
    row: rowNo!,
    row_label: row_label!,
    column: column!,
    column_label: column_label!,
    value: value!,
    unit: unit!,
    note: note!,
  }));
}

async function bytesOf(download: Download): Promise<Buffer> {
  const path = await download.path();
  return readFile(path);
}

const sha256 = (bytes: Buffer) => createHash("sha256").update(bytes).digest("hex");

/** Generate from an export form on the page and download the file it offers. */
async function exportFrom(page: Page, label: string, format: string): Promise<Download> {
  const form = page.getByRole("form", { name: label, exact: true });
  await form.getByLabel("Format").selectOption({ label: format });
  await form.getByRole("button", { name: label, exact: true }).click();
  const link = page.getByRole("link", { name: new RegExp(`^Download ${format} \\(`) });
  await expect(link).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  return download;
}

async function latestReport(request: APIRequestContext): Promise<Report> {
  const reports = await apiJson<{ items: Report[] }>(request, "/reports");
  return reports.items[0]!;
}

test.beforeEach(async ({ request }) => cleanUp(request));
test.afterAll(async ({ request }) => cleanUp(request));

test("a company summary exported from its page matches the API value for value", async ({ page, request }) => {
  await page.goto(`/companies/${DEVICES}`);
  await expect(page.getByRole("heading", { level: 1, name: DEVICES_NAME })).toBeVisible();
  const download = await exportFrom(page, "Export company summary", "CSV");
  const bytes = await bytesOf(download);
  expect(download.suggestedFilename()).toMatch(/^finsight-fixture-devices-inc-synthetic-company-summary-\d{8}-\d{6}\.csv$/);

  const report = await latestReport(request);
  expect(report.report_type).toBe("company_summary");
  expect(sha256(bytes)).toBe(report.sha256);
  expect(bytes.length).toBe(report.size_bytes);

  const lines = parseCsv(bytes.toString("utf8"));
  const metrics = await apiJson<{
    periods: { label: string }[];
    metrics: { display_name: string; results: { value_exact: string | null }[] }[];
  }>(request, `/companies/${DEVICES}/metrics?view=annual`);
  // The report keeps the last five periods; results are in period order.
  const labels = metrics.periods.map((period) => period.label).slice(-5);
  let compared = 0;
  for (const metric of metrics.metrics) {
    for (const [index, result] of metric.results.slice(-5).entries()) {
      const label = labels[index]!;
      const line = lines.find((l) => l.table === "ratios" && l.row_label === metric.display_name && l.column === label);
      expect(line, `${metric.display_name} ${label}`).toBeDefined();
      if (result.value_exact === null) expect(line!.value).toBe("");
      else {
        expect(Number(line!.value)).toBe(Number(result.value_exact));
        compared += 1;
      }
    }
  }
  expect(compared).toBeGreaterThan(10);
  // Gross margin FY2024, hand-computed as 340 / 843 in backend/tests/unit/test_company_metrics.py.
  const gross = lines.find((l) => l.table === "ratios" && l.row_label === "Gross margin" && l.column === "FY2024");
  expect(Number(gross!.value).toFixed(6)).toBe("0.403321");
  // SEC EDGAR data may be redistributed, so nothing is withheld.
  expect(lines.some((l) => l.note.startsWith("Withheld"))).toBe(false);
  expect(lines.some((l) => l.table === "sources" && l.value.includes("SEC EDGAR"))).toBe(true);
});

test("a portfolio export carries the user's own prices and the derived values", async ({ page, request }) => {
  const portfolio = await apiPost<{ id: number }>(request, "/portfolios", { name: PORTFOLIO });
  await apiPost(request, `/portfolios/${portfolio.id}/transactions`, { txn_type: "deposit", trade_date: "2024-01-02", amount: "10000" });
  await apiPost(request, `/portfolios/${portfolio.id}/transactions`, {
    txn_type: "buy",
    trade_date: "2024-01-02",
    symbol: "SYNTH-A",
    quantity: "50",
    price: "100",
    fees: "5",
  });

  await page.goto(`/portfolios/${portfolio.id}`);
  const download = await exportFrom(page, "Export portfolio", "CSV");
  const bytes = await bytesOf(download);
  const report = await latestReport(request);
  expect(report.report_type).toBe("portfolio");
  expect(sha256(bytes)).toBe(report.sha256);
  expect(report.notices).toEqual([]);

  const holding = parseCsv(bytes.toString("utf8")).filter((l) => l.table === "holdings" && l.row_label === "SYNTH-A");
  const value = (column: string) => holding.find((l) => l.column === column)?.value;
  // Hand-computed: 50 × 110 = 5,500 market value on a 5,005 basis (100 × 50 + 5 fees).
  expect(Number(value("price"))).toBe(110);
  expect(Number(value("market_value"))).toBe(5500);
  expect(Number(value("cost_basis"))).toBe(5005);
  expect(Number(value("unrealized_pnl"))).toBe(495);
  expect(value("price_source")).toMatch(/User-provided/);
});

test("the Reports page creates a comparison PDF and serves stored files byte for byte", async ({ page, request }) => {
  await page.goto("/reports");
  await expect(page.getByText("No reports yet")).toBeVisible();

  const form = page.getByRole("form", { name: "Create a report" });
  await form.getByLabel("Report", { exact: true }).selectOption({ label: "Comparison" });
  await form.getByRole("checkbox", { name: DEVICES_NAME }).check();
  await form.getByRole("checkbox", { name: INDUSTRIAL_NAME }).check();
  await form.getByLabel("Format").selectOption({ label: "PDF" });
  await form.getByRole("button", { name: "Create report" }).click();
  const ready = form.getByRole("link", { name: /^Download PDF \(/ });
  await expect(ready).toBeVisible();

  const report = await latestReport(request);
  expect(report.report_type).toBe("comparison");
  expect(report.file_format).toBe("pdf");

  // The history lists it; downloading it there gives exactly the stored bytes.
  const history = page.getByRole("table", { name: "Stored reports, most recent first" });
  await expect(history.getByRole("row", { name: /Comparison/ })).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    history.getByRole("link", { name: `Download report #${report.id}` }).click(),
  ]);
  const bytes = await bytesOf(download);
  expect(bytes.subarray(0, 5).toString("latin1")).toBe("%PDF-");
  expect(sha256(bytes)).toBe(report.sha256);

  // Delete asks first, then the history is empty again.
  await history.getByRole("button", { name: `Delete report #${report.id}` }).click();
  await page.getByRole("button", { name: `Delete report #${report.id}` }).click();
  await expect(page.getByText("No reports yet")).toBeVisible();
});
