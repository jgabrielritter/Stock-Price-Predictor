import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PortfolioDetail } from "@/features/portfolios/PortfolioDetail";
import { PortfoliosView } from "@/features/portfolios/PortfoliosView";
import { writeErrorLines } from "@/features/portfolios/labels";
import type {
  Holdings,
  Portfolio,
  PortfolioPerformance,
  PriceSourceRef,
  Security,
  Transaction,
} from "@/lib/api/client";
import { ApiError } from "@/lib/api/client";

import { navigation } from "../setup";
import { renderWithClient, stubApi } from "../utils";

// SYNTHETIC values copied from the API over the e2e seed (SYNTH-A / SYNTH-IDX are invented
// symbols with invented prices). See e2e/portfolios.seeded.spec.ts for the hand computation.

const userCsv: PriceSourceRef = {
  code: "price_csv_import",
  source_name: "User-provided price CSV",
  user_provided: true,
  attribution: "User-provided prices (not verified by FinSight)",
  adjustment_basis: "As supplied.",
};

const securities: Security[] = [
  {
    symbol: "SYNTH-A",
    name: "SYNTH-A (SYNTHETIC)",
    exchange: null,
    currency: "USD",
    security_type: "stock",
    coverage: [
      { source: userCsv, prices: 5, first_date: "2024-01-02", last_date: "2024-01-08", latest_close: "110.000000", warnings: 0 },
    ],
    valuation_source: "price_csv_import",
  },
];

const portfolio: Portfolio = {
  id: 5,
  name: "Synthetic test portfolio",
  description: null,
  base_currency: "USD",
  cost_basis_method: "fifo",
  benchmark_symbol: "SYNTH-IDX",
  is_demo: false,
  read_only: false,
  transaction_count: 2,
  first_trade_date: "2024-01-02",
  created_at: "2026-12-14T03:15:20Z",
  updated_at: "2026-12-14T03:15:20Z",
};

const holdings: Holdings = {
  portfolio_id: 5,
  as_of: "2026-12-14",
  base_currency: "USD",
  cost_basis_method: "fifo",
  holdings: [
    {
      symbol: "SYNTH-A",
      name: "SYNTH-A (SYNTHETIC)",
      quantity: "50.00000000",
      cost_basis: "5005.000000",
      average_cost: "100.100000",
      price: "110.000000",
      price_date: "2024-01-08",
      price_source: userCsv,
      price_stale: true,
      market_value: "5500.000000",
      unrealized_pnl: "495.000000",
      unrealized_return: "0.0989010989",
      weight: "0.5240590758",
      realized_pnl: "0.000000",
      dividends: "0.000000",
    },
  ],
  closed_positions: [],
  totals: {
    cash: "4995.000000",
    market_value: "5500.000000",
    total_value: "10495.000000",
    cost_basis: "5005.000000",
    unrealized_pnl: "495.000000",
    realized_pnl: "0.000000",
    dividends: "0.000000",
    fees: "5.000000",
    deposits: "10000.000000",
    withdrawals: "0.000000",
    unpriced_positions: 0,
  },
  warnings: [
    {
      code: "stale_price",
      message: "The latest price for SYNTH-A is from 2024-01-08, more than 7 days before 2026-12-14.",
      symbol: "SYNTH-A",
    },
    {
      code: "user_provided_prices",
      message: "Valued with user-provided prices (CSV import) for SYNTH-A. FinSight has not verified them.",
      symbol: null,
    },
  ],
};

const performance: PortfolioPerformance = {
  portfolio_id: 5,
  status: "available",
  reason: null,
  detail: null,
  start: "2024-01-02",
  end: "2024-01-08",
  twr: "0.0495000000",
  twr_annualized: null,
  xirr: null,
  xirr_note: "XIRR is an annual rate and is not shown for periods under 30 days.",
  end_value: "10495.000000",
  net_external_flows: "10000.000000",
  benchmark: {
    symbol: "SYNTH-IDX",
    basis: "adjusted_close",
    total_return: "0.0500000000",
    source: userCsv,
    note: "An ETF's adjusted close is used as a total-return proxy for its index.",
  },
  benchmark_reason: null,
  stale_price_days: 0,
  points: [
    { date: "2024-01-02", value: "9995.000000", net_flow: "10000.000000", cumulative_return: "-0.0005000000", benchmark_cumulative_return: "0.0000000000" },
    { date: "2024-01-03", value: "10095.000000", net_flow: "0.000000", cumulative_return: "0.0095000000", benchmark_cumulative_return: "0.0100000000" },
    { date: "2024-01-08", value: "10495.000000", net_flow: "0.000000", cumulative_return: "0.0495000000", benchmark_cumulative_return: "0.0500000000" },
  ],
  price_sources: [userCsv],
  methodology: "Daily valuation, chain-linked.",
};

const transactions: Transaction[] = [
  {
    id: 9,
    txn_type: "deposit",
    trade_date: "2024-01-02",
    symbol: null,
    quantity: null,
    price: null,
    fees: "0.000000",
    amount: "10000.000000",
    split_ratio: null,
    currency: "USD",
    cash_effect: "10000.000000",
    note: null,
    voided_at: null,
    void_reason: null,
    created_at: "2026-12-14T03:15:20Z",
  },
  {
    id: 10,
    txn_type: "buy",
    trade_date: "2024-01-02",
    symbol: "SYNTH-A",
    quantity: "50.00000000",
    price: "100.000000",
    fees: "5.000000",
    amount: null,
    split_ratio: null,
    currency: "USD",
    cash_effect: "-5005.000000",
    note: null,
    voided_at: "2026-12-14T04:00:00Z",
    void_reason: "Entered twice",
    created_at: "2026-12-14T03:15:20Z",
  },
];

const localOnly = {
  type: "urn:finsight:problem:local-only-feature",
  title: "Local-only feature",
  status: 403,
  detail: "Portfolios are served only when FINSIGHT_ENV is development or test (FINSIGHT_ENV=production).",
};

const detailRoutes = {
  "/api/v1/portfolios/5": { status: 200, body: portfolio },
  "/api/v1/portfolios/5/holdings": { status: 200, body: holdings },
  "/api/v1/portfolios/5/performance": { status: 200, body: performance },
  "/api/v1/portfolios/5/transactions": { status: 200, body: { items: transactions } },
};

async function requestBody(fetchMock: ReturnType<typeof stubApi>, method: string, path: string) {
  await waitFor(() =>
    expect(fetchMock.mock.calls.some(([input]) => input instanceof Request && input.method === method && input.url.endsWith(path))).toBe(true),
  );
  const call = fetchMock.mock.calls.find(([input]) => input instanceof Request && input.method === method && input.url.endsWith(path));
  const request = call?.[0];
  return request instanceof Request ? ((await request.clone().json()) as Record<string, unknown>) : {};
}

describe("PortfoliosView", () => {
  it("explains that portfolios are local-only instead of showing an error", async () => {
    stubApi({ "/api/v1/portfolios": { status: 403, body: localOnly } });
    renderWithClient(<PortfoliosView />);
    expect(await screen.findByText("Portfolios are off on this deployment")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Create a portfolio" })).toBeNull();
  });

  it("shows empty states without inventing portfolios or prices", async () => {
    stubApi({
      "/api/v1/portfolios": { status: 200, body: { items: [], owner_note: "Single local owner." } },
      "/api/v1/securities": { status: 200, body: { items: [] } },
    });
    renderWithClient(<PortfoliosView />);
    expect(await screen.findByText("No portfolios yet")).toBeInTheDocument();
    expect(await screen.findByText("No prices stored")).toBeInTheDocument();
    expect(screen.getByText(/Single-owner, local mode/)).toBeInTheDocument();
  });

  it("lists portfolios and labels user-provided prices", async () => {
    stubApi({
      "/api/v1/portfolios": { status: 200, body: { items: [portfolio], owner_note: "" } },
      "/api/v1/securities": { status: 200, body: { items: securities } },
    });
    renderWithClient(<PortfoliosView />);
    const link = await screen.findByRole("link", { name: "Synthetic test portfolio" });
    expect(link).toHaveAttribute("href", "/portfolios/5");
    const prices = await screen.findByRole("table", { name: "Stored prices by security and source" });
    const row = within(prices).getByRole("row", { name: /SYNTH-A/ });
    expect(within(row).getByText("User-provided")).toBeInTheDocument();
    expect(row).toHaveTextContent("$110.00");
  });

  it("creates a portfolio and opens it", async () => {
    const fetchMock = stubApi({
      "GET /api/v1/portfolios": { status: 200, body: { items: [], owner_note: "" } },
      "POST /api/v1/portfolios": { status: 201, body: portfolio },
      "/api/v1/securities": { status: 200, body: { items: [] } },
      "/api/v1/data-sources": { status: 200, body: { items: [] } },
    });
    renderWithClient(<PortfoliosView />);
    const form = await screen.findByRole("form", { name: "Create a portfolio" });
    await userEvent.type(within(form).getByLabelText("Name"), "Synthetic test portfolio");
    await userEvent.type(within(form).getByLabelText("Benchmark symbol (optional)"), "SYNTH-IDX");
    await userEvent.click(within(form).getByRole("radio", { name: "Average cost" }));
    await userEvent.click(within(form).getByRole("button", { name: "Create portfolio" }));
    expect(await requestBody(fetchMock, "POST", "/api/v1/portfolios")).toEqual({
      name: "Synthetic test portfolio",
      cost_basis_method: "average_cost",
      benchmark_symbol: "SYNTH-IDX",
    });
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/portfolios/5"));
  });

  it("shows why a name was refused", async () => {
    stubApi({
      "GET /api/v1/portfolios": { status: 200, body: { items: [portfolio], owner_note: "" } },
      "POST /api/v1/portfolios": {
        status: 409,
        body: { type: "urn:finsight:problem:conflict", title: "Conflict", status: 409, detail: "A portfolio named 'Synthetic test portfolio' already exists." },
      },
      "/api/v1/securities": { status: 200, body: { items: [] } },
    });
    renderWithClient(<PortfoliosView />);
    const form = await screen.findByRole("form", { name: "Create a portfolio" });
    await userEvent.type(within(form).getByLabelText("Name"), "Synthetic test portfolio");
    await userEvent.click(within(form).getByRole("button", { name: "Create portfolio" }));
    const alert = await within(form).findByRole("alert");
    expect(alert).toHaveTextContent("Portfolio not created");
    expect(alert).toHaveTextContent("already exists");
  });
});

describe("PortfolioDetail", () => {
  it("shows totals, warnings, holdings with their price source, and returns", async () => {
    stubApi(detailRoutes);
    renderWithClient(<PortfolioDetail id="5" />);
    expect(await screen.findByRole("heading", { level: 1, name: "Synthetic test portfolio" })).toBeInTheDocument();

    const tiles = await screen.findByLabelText("Portfolio summary");
    expect(tiles).toHaveTextContent("$10,495.00");
    expect(tiles).toHaveTextContent("$4,995.00");
    expect(tiles).toHaveTextContent("+$495.00");

    const warnings = screen.getByRole("region", { name: "Warnings" });
    expect(warnings).toHaveTextContent("Stale price");
    expect(warnings).toHaveTextContent("User-provided prices");

    const row = within(screen.getByRole("region", { name: "Holdings" })).getByRole("row", { name: /SYNTH-A/ });
    expect(row).toHaveTextContent("$100.10");
    expect(row).toHaveTextContent("2024-01-08 · stale");
    expect(row).toHaveTextContent("+9.89%");
    expect(within(row).getByText("User-provided")).toBeInTheDocument();

    const returns = screen.getByRole("region", { name: "Performance" });
    expect(await within(returns).findByText("+4.95%")).toBeInTheDocument();
    expect(within(returns).getByText("+5.00%")).toBeInTheDocument();
    expect(within(returns).getByText(/not shown for periods under 30 days/)).toBeInTheDocument();
    expect(within(returns).getByRole("group", { name: /Cumulative return chart/ })).toBeInTheDocument();
  });

  it("offers a table view of every valuation day", async () => {
    stubApi(detailRoutes);
    renderWithClient(<PortfolioDetail id="5" />);
    const returns = await screen.findByRole("region", { name: "Performance" });
    await userEvent.click(await within(returns).findByRole("radio", { name: "Table" }));
    const table = within(returns).getByRole("table", { name: "Daily portfolio value and cumulative return" });
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    expect(within(table).getByRole("row", { name: /2024-01-02/ })).toHaveTextContent("-0.05%");
  });

  it("says why performance is unavailable instead of drawing an empty chart", async () => {
    stubApi({
      ...detailRoutes,
      "/api/v1/portfolios/5/performance": {
        status: 200,
        body: { ...performance, status: "unavailable", reason: "missing_price", detail: "SYNTH-A has no price before 2024-01-02.", twr: null, points: [] },
      },
    });
    renderWithClient(<PortfolioDetail id="5" />);
    const returns = await screen.findByRole("region", { name: "Performance" });
    expect(await within(returns).findByText("A held security has no price for part of the period.")).toBeInTheDocument();
    expect(within(returns).getByText("SYNTH-A has no price before 2024-01-02.")).toBeInTheDocument();
    expect(within(returns).queryByRole("group", { name: /Cumulative return chart/ })).toBeNull();
  });

  it("keeps voided transactions visible but struck through and without a void button", async () => {
    stubApi(detailRoutes);
    renderWithClient(<PortfolioDetail id="5" />);
    const ledger = await screen.findByRole("region", { name: "Ledger" });
    const buy = await within(ledger).findByRole("row", { name: /Buy/ });
    expect(buy).toHaveTextContent("Voided: Entered twice");
    expect(within(buy).queryByRole("button", { name: /Void/ })).toBeNull();
    const deposit = within(ledger).getByRole("row", { name: /Deposit/ });
    expect(within(deposit).getByRole("button", { name: /^Void deposit/ })).toBeInTheDocument();
  });

  it("sends only the fields the transaction type takes", async () => {
    const fetchMock = stubApi({
      ...detailRoutes,
      "POST /api/v1/portfolios/5/transactions": { status: 201, body: transactions[0] },
      "/api/v1/securities": { status: 200, body: { items: [] } },
      "/api/v1/portfolios": { status: 200, body: { items: [], owner_note: "" } },
      "/api/v1/data-sources": { status: 200, body: { items: [] } },
    });
    renderWithClient(<PortfolioDetail id="5" />);
    const form = await screen.findByRole("form", { name: "Record a transaction" });
    await userEvent.selectOptions(within(form).getByLabelText("Type"), "dividend");
    expect(within(form).queryByLabelText("Quantity (shares)")).toBeNull();
    await userEvent.clear(within(form).getByLabelText("Trade date"));
    await userEvent.type(within(form).getByLabelText("Trade date"), "2024-01-05");
    await userEvent.type(within(form).getByLabelText("Symbol"), "SYNTH-A");
    await userEvent.type(within(form).getByLabelText("Amount (USD)"), "12.50");
    await userEvent.click(within(form).getByRole("button", { name: "Record dividend" }));
    expect(await requestBody(fetchMock, "POST", "/api/v1/portfolios/5/transactions")).toEqual({
      txn_type: "dividend",
      trade_date: "2024-01-05",
      fees: "0",
      symbol: "SYNTH-A",
      amount: "12.50",
    });
  });

  it("lists every reason a transaction was refused", async () => {
    stubApi({
      ...detailRoutes,
      "POST /api/v1/portfolios/5/transactions": {
        status: 422,
        body: {
          type: "urn:finsight:problem:ledger-conflict",
          title: "Ledger conflict",
          status: 422,
          detail: "Selling 100 SYNTH-A on 2024-01-08 exceeds the 50 held.",
        },
      },
    });
    renderWithClient(<PortfolioDetail id="5" />);
    const form = await screen.findByRole("form", { name: "Record a transaction" });
    await userEvent.selectOptions(within(form).getByLabelText("Type"), "sell");
    await userEvent.type(within(form).getByLabelText("Symbol"), "SYNTH-A");
    await userEvent.type(within(form).getByLabelText("Quantity (shares)"), "100");
    await userEvent.type(within(form).getByLabelText("Price per share (USD)"), "110");
    await userEvent.click(within(form).getByRole("button", { name: "Record sell" }));
    const alert = await within(form).findByRole("alert");
    expect(alert).toHaveTextContent("Transaction not recorded");
    expect(alert).toHaveTextContent("exceeds the 50 held");
  });

  it("enables delete only after the exact name is typed", async () => {
    const fetchMock = stubApi({
      ...detailRoutes,
      "DELETE /api/v1/portfolios/5": { status: 204, body: null },
      "/api/v1/portfolios": { status: 200, body: { items: [], owner_note: "" } },
    });
    renderWithClient(<PortfolioDetail id="5" />);
    const form = await screen.findByRole("form", { name: "Delete portfolio" });
    const button = within(form).getByRole("button", { name: "Delete portfolio" });
    expect(button).toBeDisabled();
    await userEvent.type(within(form).getByLabelText(/to confirm/), "synthetic test portfolio");
    expect(button).toBeDisabled();
    await userEvent.clear(within(form).getByLabelText(/to confirm/));
    await userEvent.type(within(form).getByLabelText(/to confirm/), "Synthetic test portfolio");
    await userEvent.click(button);
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/portfolios"));
    expect(fetchMock.mock.calls.some(([input]) => input instanceof Request && input.method === "DELETE")).toBe(true);
  });

  it("treats a malformed id as not found without calling the API", () => {
    const fetchMock = stubApi({});
    renderWithClient(<PortfolioDetail id="abc" />);
    expect(screen.getByRole("heading", { level: 1, name: "Portfolio not found" })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the local-only notice when the API refuses", async () => {
    stubApi({ "/api/v1/portfolios/5": { status: 403, body: localOnly } });
    renderWithClient(<PortfolioDetail id="5" />);
    expect(await screen.findByText("Portfolios are off on this deployment")).toBeInTheDocument();
  });
});

describe("read-only demo on a shared deployment", () => {
  const demo: Portfolio = { ...portfolio, name: "Demo portfolio (SYNTHETIC)", is_demo: true, read_only: true };
  const withheld: Holdings = {
    ...holdings,
    holdings: holdings.holdings.map((row) => ({ ...row, price: null })),
    warnings: [
      ...holdings.warnings,
      { code: "prices_withheld", message: "Raw prices for SYNTH-A are not shown here.", symbol: null },
    ],
  };

  it("lists demo portfolios without the create form or stored prices", async () => {
    const fetchMock = stubApi({
      "/api/v1/portfolios": { status: 200, body: { items: [demo], owner_note: "", read_only: true } },
    });
    renderWithClient(<PortfoliosView />);
    expect(await screen.findByRole("link", { name: "Demo portfolio (SYNTHETIC)" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Demo portfolios" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Read-only demo");
    expect(screen.queryByRole("form", { name: "Create a portfolio" })).toBeNull();
    expect(screen.queryByText(/Single-owner, local mode/)).toBeNull();
    expect(fetchMock.mock.calls.some(([input]) => String(input instanceof Request ? input.url : input).includes("/securities"))).toBe(false);
  });

  it("shows a demo portfolio with no way to change it, and says when a price is withheld", async () => {
    stubApi({
      ...detailRoutes,
      "/api/v1/portfolios/5": { status: 200, body: demo },
      "/api/v1/portfolios/5/holdings": { status: 200, body: withheld },
    });
    renderWithClient(<PortfolioDetail id="5" />);
    expect(await screen.findByText("Demo data (synthetic)")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Read-only demo");
    const table = await screen.findByRole("table", { name: "Open positions" });
    expect(within(table).getByRole("row", { name: /SYNTH-A/ })).toHaveTextContent("Withheld");
    expect(await screen.findByText("Prices withheld")).toBeInTheDocument();
    const ledger = await screen.findByRole("region", { name: "Ledger" });
    await within(ledger).findByRole("row", { name: /Deposit/ });
    expect(within(ledger).queryByRole("button", { name: /Void/ })).toBeNull();
    expect(screen.queryByRole("form", { name: "Record a transaction" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Settings" })).toBeNull();
  });
});

describe("writeErrorLines", () => {
  it("joins the message, listed problems and field errors without pydantic's prefix", () => {
    const error = new ApiError("http", "Request validation failed", 422, {
      type: "urn:finsight:problem:validation-error",
      title: "Request validation failed",
      status: 422,
      problems: ["line 3: close is not a number"],
      errors: [{ loc: ["body", "price"], msg: "Value error, price is required for buy", type: "value_error" }],
    });
    expect(writeErrorLines(error)).toEqual([
      error.message,
      "line 3: close is not a number",
      "price: price is required for buy",
    ]);
    expect(writeErrorLines(new Error("boom"))).toEqual(["The request failed."]);
  });
});
