import { expect, test } from "@playwright/test";

const DESTINATIONS = [
  { link: "Overview", heading: "FinSight" },
  { link: "Companies", heading: "Companies" },
  { link: "Comparisons", heading: "Comparisons" },
  { link: "Portfolios", heading: "Portfolios" },
  { link: "Risk analytics", heading: "Risk analytics" },
  { link: "Forecasting", heading: "Forecasting" },
  { link: "Reports", heading: "Reports" },
  { link: "Data sources", heading: "Data sources" },
  { link: "Settings", heading: "Settings" },
];

test("overview separates healthy infrastructure from absent financial data", async ({ page }) => {
  await page.goto("/");
  const infrastructure = page.getByRole("region", { name: "Infrastructure" });
  await expect(infrastructure.getByText("Online")).toBeVisible();
  await expect(infrastructure.getByText("Healthy")).toBeVisible();
  await expect(infrastructure.getByText("Up to date")).toBeVisible();

  const data = page.getByRole("region", { name: "Financial data" });
  await expect(data.getByText("None ingested yet")).toBeVisible();
  // SEC EDGAR needs a contact address and Tiingo a key; neither is set in a fresh clone.
  for (const setting of ["SEC_USER_AGENT", "TIINGO_API_KEY"]) {
    const source = data.getByRole("definition").filter({ hasText: setting });
    await expect(source.getByText("Ingestion needs configuration")).toBeVisible();
  }
  await expect(data.getByText("None recorded")).toBeVisible();
});

test("every navigation destination opens with its title", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const destination of DESTINATIONS) {
    await nav.getByRole("link", { name: new RegExp(`^${destination.link}`) }).click();
    await expect(page.getByRole("heading", { level: 1, name: destination.heading })).toBeVisible();
    await expect(
      nav.getByRole("link", { name: new RegExp(`^${destination.link}`) }),
    ).toHaveAttribute("aria-current", "page");
  }
});

test("reports start empty in a fresh local stack and offer nothing to export", async ({ page }) => {
  await page.goto("/reports");
  await expect(page.getByText("No reports yet")).toBeVisible();
  const form = page.getByRole("form", { name: "Create a report" });
  await expect(form.getByText("No company data has been ingested yet.")).toBeVisible();
  await expect(form.getByRole("button", { name: "Create report" })).toBeDisabled();
});

test("forecasting starts with no runs in a fresh local stack, and forecasts nothing by itself", async ({ page }) => {
  await page.goto("/forecasting");
  await expect(page.getByText("No forecasts yet")).toBeVisible();
  await expect(page.getByText("No company data ingested")).toBeVisible();
  await expect(page.getByRole("region", { name: /Run #/ })).toHaveCount(0);
});

test("risk analytics start empty in a fresh local stack, with no assumed rate", async ({ page }) => {
  await page.goto("/risk");
  await expect(page.getByText("No prices stored")).toBeVisible();
  await expect(page.getByText("No rates stored")).toBeVisible();
  await expect(page.getByRole("form", { name: "Import rates from a CSV file" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Security risk" })).toHaveCount(0);
});

test("portfolios start empty in a fresh local stack, with no invented prices", async ({ page }) => {
  await page.goto("/portfolios");
  await expect(page.getByText("No portfolios yet")).toBeVisible();
  await expect(page.getByText("No prices stored")).toBeVisible();
  await expect(page.getByRole("form", { name: "Create a portfolio" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Stored prices by security and source" })).toHaveCount(0);
});

test("data sources lists SEC EDGAR from the database with an empty run history", async ({ page }) => {
  await page.goto("/data-sources");
  const source = page.getByRole("article", { name: "SEC EDGAR" });
  await expect(source.getByText("Ingestion needs configuration")).toBeVisible();
  await expect(source.getByText("No data ingested")).toBeVisible();
  await expect(page.getByText("No ingestion runs recorded")).toBeVisible();
});

test("companies directory says nothing is ingested instead of showing sample companies", async ({
  page,
}) => {
  await page.goto("/companies");
  await expect(page.getByText("No companies ingested yet")).toBeVisible();
  await expect(page.getByRole("table", { name: "Companies" })).toHaveCount(0);
});

test("an unregistered company says so", async ({ page }) => {
  await page.goto("/companies/0000000042");
  await expect(
    page.getByRole("heading", { level: 1, name: "Company not registered" }),
  ).toBeVisible();
});

test("companies page explains metric definitions served by the API", async ({ page }) => {
  await page.goto("/companies");
  const toggle = page.getByRole("button", { name: /Return on equity/ });
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(
    page.getByText("Net income attributable to parent / Average equity attributable to parent"),
  ).toBeVisible();
});

test("unknown addresses show a not-found page", async ({ page }) => {
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
});
