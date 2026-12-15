"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { Segmented } from "@/features/analytics/ViewToggle";
import { PortfolioRiskPanel } from "@/features/risk/PortfolioRiskPanel";
import {
  ApiError,
  type Holdings,
  type Portfolio,
  type PortfolioPatch,
  type PortfolioPerformance,
  type Transaction,
  type TransactionInput,
  type TransactionType,
} from "@/lib/api/client";
import {
  useAddTransaction,
  useDeletePortfolio,
  useHoldings,
  usePerformance,
  usePortfolio,
  useTransactions,
  useUpdatePortfolio,
  useVoidTransaction,
} from "@/lib/api/queries";
import {
  MISSING,
  formatDate,
  formatMoney,
  formatPercent,
  formatPrice,
  formatQuantity,
  formatSignedMoney,
  formatSignedPercent,
  parseDecimal,
} from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import { PrimaryButton, SecondaryButton, SelectField, TextField, WriteErrors } from "./fields";
import {
  COST_BASIS_LABELS,
  TRANSACTION_FIELDS,
  TRANSACTION_LABELS,
  TRANSACTION_ORDER,
  WARNING_TITLES,
  isLocalOnlyRefusal,
  unavailableTitle,
  writeErrorLines,
} from "./labels";
import { PerformanceChart, type PerformanceChartPoint } from "./PerformanceChart";
import { DemoScopeNote, LocalOnlyNotice } from "./PortfoliosView";
import { SourceBadge } from "./PricesPanel";

const METHODS = ["fifo", "average_cost"] as const;
const CHART_VIEWS = ["chart", "table"] as const;
const CHART_VIEW_LABELS = { chart: "Chart", table: "Table" } as const;

const money = (value: string | null | undefined) => formatMoney(parseDecimal(value));
const signedMoney = (value: string | null | undefined) => formatSignedMoney(parseDecimal(value));
const signedPercent = (value: string | null | undefined) => formatSignedPercent(parseDecimal(value));

function today(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

// ---------------------------------------------------------------------------------------------
// Summary and warnings

function SummaryTiles({ holdings }: { holdings: Holdings }) {
  const { totals } = holdings;
  const tiles: [string, string, string?][] = [
    ["Total value", money(totals.total_value), `As of ${formatDate(holdings.as_of)}`],
    ["Cash", money(totals.cash)],
    ["Market value", money(totals.market_value), totals.unpriced_positions > 0 ? `${totals.unpriced_positions} unpriced` : undefined],
    ["Unrealized gain", signedMoney(totals.unrealized_pnl)],
    ["Realized gain", signedMoney(totals.realized_pnl)],
    ["Dividends", money(totals.dividends)],
  ];
  return (
    <dl aria-label="Portfolio summary" className="grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-3 lg:grid-cols-6">
      {tiles.map(([label, value, note]) => (
        <div key={label} className="bg-panel px-4 py-3">
          <dt className="text-xs text-faint">{label}</dt>
          <dd className="mt-1 text-lg font-semibold tabular-nums text-ink">{value}</dd>
          {note ? <dd className="text-xs text-faint">{note}</dd> : null}
        </div>
      ))}
    </dl>
  );
}

function Warnings({ holdings }: { holdings: Holdings }) {
  if (holdings.warnings.length === 0) return null;
  return (
    <section aria-label="Warnings" className="rounded-md border border-warn/40 bg-warn/5 px-5 py-4">
      <h2 className="text-sm font-semibold text-warn">Read these figures with care</h2>
      <ul className="mt-2 space-y-1 text-sm text-muted">
        {holdings.warnings.map((warning) => (
          <li key={`${warning.code}-${warning.symbol ?? ""}`}>
            <span className="font-medium text-ink">{WARNING_TITLES[warning.code]}</span>
            {warning.symbol ? <span className="text-faint"> ({warning.symbol})</span> : null}:{" "}
            {warning.message}
          </li>
        ))}
      </ul>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------
// Holdings

function HoldingsPanel({ holdings }: { holdings: Holdings }) {
  return (
    <Panel
      title="Holdings"
      description={`Open positions at ${COST_BASIS_LABELS[holdings.cost_basis_method]} cost, valued at the latest stored close on or before ${formatDate(holdings.as_of)}.`}
    >
      {holdings.holdings.length === 0 ? (
        <EmptyNotice title="No open positions">Record a buy to open one.</EmptyNotice>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[54rem] text-sm">
            <caption className="sr-only">Open positions</caption>
            <thead>
              <tr className="border-b border-line text-left text-faint">
                <th scope="col" className="py-2 pr-4 font-normal">Symbol</th>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Quantity</th>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Average cost</th>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Price</th>
                <th scope="col" className="py-2 pr-4 font-normal">Price source</th>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Market value</th>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Unrealized</th>
                <th scope="col" className="py-2 text-right font-normal">Weight</th>
              </tr>
            </thead>
            <tbody>
              {holdings.holdings.map((holding) => (
                <tr key={holding.symbol} className="border-b border-line/60 align-top">
                  <th scope="row" className="py-2 pr-4 text-left font-medium text-ink">
                    {holding.symbol}
                    {holding.name ? <span className="block text-xs font-normal text-faint">{holding.name}</span> : null}
                  </th>
                  <td className="py-2 pr-4 text-right tabular-nums">{formatQuantity(parseDecimal(holding.quantity))}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{formatPrice(parseDecimal(holding.average_cost))}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">
                    {holding.price === null ? (
                      <span className="text-warn">{holding.market_value === null ? "No price" : "Withheld"}</span>
                    ) : (
                      <>
                        {formatPrice(parseDecimal(holding.price))}
                        <span className={`block text-xs ${holding.price_stale ? "text-warn" : "text-faint"}`}>
                          {formatDate(holding.price_date)}
                          {holding.price_stale ? " · stale" : ""}
                        </span>
                      </>
                    )}
                  </td>
                  <td className="py-2 pr-4">
                    {holding.price_source ? (
                      <SourceBadge
                        userProvided={holding.price_source.user_provided}
                        name={holding.price_source.source_name}
                      />
                    ) : (
                      <span className="text-faint">{MISSING}</span>
                    )}
                  </td>
                  <td className="py-2 pr-4 text-right tabular-nums">{money(holding.market_value)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">
                    {signedMoney(holding.unrealized_pnl)}
                    <span className="block text-xs text-faint">{signedPercent(holding.unrealized_return)}</span>
                  </td>
                  <td className="py-2 text-right tabular-nums">{formatPercent(parseDecimal(holding.weight))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {holdings.closed_positions.length > 0 ? (
        <p className="mt-4 text-sm text-muted">
          Closed positions:{" "}
          {holdings.closed_positions
            .map((closed) => `${closed.symbol} ${signedMoney(closed.realized_pnl)} realized`)
            .join(" · ")}
        </p>
      ) : null}
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------------
// Performance

function chartPoints(performance: PortfolioPerformance): PerformanceChartPoint[] {
  return performance.points.flatMap((point) => {
    const portfolio = parseDecimal(point.cumulative_return);
    if (portfolio === null) return [];
    return [{ date: point.date, portfolio, benchmark: parseDecimal(point.benchmark_cumulative_return) }];
  });
}

function ReturnFigures({ performance }: { performance: PortfolioPerformance }) {
  const benchmark = performance.benchmark;
  const rows: [string, string, string?][] = [
    [
      "Time-weighted return",
      signedPercent(performance.twr),
      performance.twr_annualized ? `${signedPercent(performance.twr_annualized)} a year` : "Not annualized: under a year",
    ],
    ["Money-weighted (XIRR)", performance.xirr ? `${signedPercent(performance.xirr)} a year` : MISSING, performance.xirr_note ?? undefined],
    [
      benchmark ? `Benchmark ${benchmark.symbol}` : "Benchmark",
      benchmark ? signedPercent(benchmark.total_return) : "None",
      benchmark ? benchmark.note : performance.benchmark_reason ?? "Set one in Settings below.",
    ],
    ["Net deposits", money(performance.net_external_flows)],
  ];
  return (
    <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
      {rows.map(([label, value, note]) => (
        <div key={label}>
          <dt className="text-faint">{label}</dt>
          <dd className="mt-1 text-lg font-semibold tabular-nums text-ink">{value}</dd>
          {note ? <dd className="mt-0.5 text-xs text-faint">{note}</dd> : null}
        </div>
      ))}
    </dl>
  );
}

function PerformanceTable({ performance }: { performance: PortfolioPerformance }) {
  const benchmarkSymbol = performance.benchmark?.symbol;
  return (
    <div className="max-h-96 overflow-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <caption className="sr-only">Daily portfolio value and cumulative return</caption>
        <thead className="sticky top-0 bg-panel">
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-4 font-normal">Date</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Value</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Net flow</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Portfolio</th>
            {benchmarkSymbol ? <th scope="col" className="py-2 text-right font-normal">{benchmarkSymbol}</th> : null}
          </tr>
        </thead>
        <tbody>
          {performance.points.map((point) => (
            <tr key={point.date} className="border-b border-line/60">
              <th scope="row" className="py-1.5 pr-4 text-left font-normal tabular-nums text-muted">{formatDate(point.date)}</th>
              <td className="py-1.5 pr-4 text-right tabular-nums">{money(point.value)}</td>
              <td className="py-1.5 pr-4 text-right tabular-nums text-muted">
                {parseDecimal(point.net_flow) === 0 ? "" : signedMoney(point.net_flow)}
              </td>
              <td className="py-1.5 pr-4 text-right tabular-nums">{signedPercent(point.cumulative_return)}</td>
              {benchmarkSymbol ? (
                <td className="py-1.5 text-right tabular-nums">{signedPercent(point.benchmark_cumulative_return)}</td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PerformancePanel({ portfolioId }: { portfolioId: number }) {
  const query = usePerformance(portfolioId);
  const [view, setView] = useState<(typeof CHART_VIEWS)[number]>("chart");
  const performance = query.data;
  const available = performance?.status === "available";

  return (
    <Panel
      title="Performance"
      description={
        performance?.start && performance.end
          ? `${formatDate(performance.start)} to ${formatDate(performance.end)}. ${performance.methodology}`
          : "Returns are measured from the first transaction."
      }
      actions={
        available ? (
          <Segmented
            legend="Performance view"
            name="performance-view"
            options={CHART_VIEWS}
            labels={CHART_VIEW_LABELS}
            value={view}
            onChange={setView}
          />
        ) : undefined
      }
    >
      {query.isPending ? <LoadingRows label="Loading performance" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {performance && !available ? (
        <EmptyNotice title={unavailableTitle(performance)}>{performance.detail ?? "Add transactions and prices to measure returns."}</EmptyNotice>
      ) : null}
      {performance && available ? (
        <div className="space-y-5">
          <ReturnFigures performance={performance} />
          {view === "chart" ? (
            <PerformanceChart
              points={chartPoints(performance)}
              benchmarkName={performance.benchmark?.symbol ?? null}
              formatValue={(value) => formatSignedPercent(value)}
            />
          ) : (
            <PerformanceTable performance={performance} />
          )}
          {performance.stale_price_days > 0 ? (
            <p className="text-xs text-warn">
              {performance.stale_price_days} valuation days used a price more than 7 days old.
            </p>
          ) : null}
          {performance.price_sources.length > 0 ? (
            <p className="flex flex-wrap items-center gap-2 text-xs text-faint">
              Prices from:
              {performance.price_sources.map((source) => (
                <SourceBadge key={source.code} userProvided={source.user_provided} name={source.source_name} />
              ))}
            </p>
          ) : null}
        </div>
      ) : null}
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------------
// Ledger

type Draft = {
  txnType: TransactionType;
  tradeDate: string;
  symbol: string;
  quantity: string;
  price: string;
  fees: string;
  amount: string;
  splitRatio: string;
  note: string;
};

const emptyDraft = (): Draft => ({
  txnType: "deposit",
  tradeDate: today(),
  symbol: "",
  quantity: "",
  price: "",
  fees: "",
  amount: "",
  splitRatio: "",
  note: "",
});

/** Only the fields this type takes are sent; the API rejects the rest. Decimals stay strings. */
function draftToInput(draft: Draft): TransactionInput {
  const fields = TRANSACTION_FIELDS[draft.txnType];
  // Zero fees count as "no fees" on the server, so every type can carry them.
  const input: TransactionInput = { txn_type: draft.txnType, trade_date: draft.tradeDate, fees: "0" };
  if (fields.symbol) input.symbol = draft.symbol.trim();
  if (fields.quantity) input.quantity = draft.quantity.trim();
  if (fields.price) input.price = draft.price.trim();
  if (fields.fees && draft.fees.trim() !== "") input.fees = draft.fees.trim();
  if (fields.amount) input.amount = draft.amount.trim();
  if (fields.splitRatio) input.split_ratio = draft.splitRatio.trim();
  if (draft.note.trim() !== "") input.note = draft.note.trim();
  return input;
}

function AddTransactionForm({ portfolioId }: { portfolioId: number }) {
  const mutation = useAddTransaction(portfolioId);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const fields = TRANSACTION_FIELDS[draft.txnType];
  const set = (key: keyof Draft) => (event: { target: { value: string } }) =>
    setDraft((current) => ({ ...current, [key]: event.target.value }));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate(draftToInput(draft), {
      onSuccess: () => setDraft((current) => ({ ...emptyDraft(), txnType: current.txnType, tradeDate: current.tradeDate })),
    });
  }

  return (
    <form onSubmit={submit} aria-label="Record a transaction" className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <SelectField
          id="txn-type"
          label="Type"
          value={draft.txnType}
          onChange={(event) => {
            const value = TRANSACTION_ORDER.find((type) => type === event.target.value) ?? "deposit";
            setDraft((current) => ({ ...current, txnType: value }));
          }}
        >
          {TRANSACTION_ORDER.map((type) => (
            <option key={type} value={type}>
              {TRANSACTION_LABELS[type]}
            </option>
          ))}
        </SelectField>
        <TextField id="txn-date" label="Trade date" type="date" required max={today()} value={draft.tradeDate} onChange={set("tradeDate")} />
        {fields.symbol ? (
          <TextField id="txn-symbol" label="Symbol" required maxLength={16} value={draft.symbol} onChange={set("symbol")} autoCapitalize="characters" />
        ) : null}
        {fields.quantity ? (
          <TextField id="txn-quantity" label="Quantity (shares)" required inputMode="decimal" value={draft.quantity} onChange={set("quantity")} />
        ) : null}
        {fields.price ? (
          <TextField id="txn-price" label="Price per share (USD)" required inputMode="decimal" value={draft.price} onChange={set("price")} />
        ) : null}
        {fields.fees ? (
          <TextField id="txn-fees" label="Fees (USD, optional)" inputMode="decimal" value={draft.fees} onChange={set("fees")} />
        ) : null}
        {fields.amount ? (
          <TextField id="txn-amount" label="Amount (USD)" required inputMode="decimal" value={draft.amount} onChange={set("amount")} />
        ) : null}
        {fields.splitRatio ? (
          <TextField
            id="txn-split"
            label="Split ratio"
            required
            inputMode="decimal"
            value={draft.splitRatio}
            onChange={set("splitRatio")}
            hint="New shares per old share: 2 for a 2-for-1 split, 0.5 for 1-for-2."
          />
        ) : null}
        <div className="sm:col-span-2">
          <TextField id="txn-note" label="Note (optional)" maxLength={500} value={draft.note} onChange={set("note")} />
        </div>
      </div>
      <PrimaryButton pending={mutation.isPending}>
        {mutation.isPending ? "Recording…" : `Record ${TRANSACTION_LABELS[draft.txnType].toLowerCase()}`}
      </PrimaryButton>
      {mutation.isError ? <WriteErrors title="Transaction not recorded" lines={writeErrorLines(mutation.error)} /> : null}
    </form>
  );
}

function transactionDetail(txn: Transaction): string {
  const quantity = formatQuantity(parseDecimal(txn.quantity));
  switch (txn.txn_type) {
    case "buy":
    case "sell":
      return `${quantity} × ${formatPrice(parseDecimal(txn.price))}${parseDecimal(txn.fees) ? ` + ${money(txn.fees)} fees` : ""}`;
    case "split":
      return `${txn.split_ratio ? formatQuantity(parseDecimal(txn.split_ratio)) : MISSING} for 1`;
    default:
      return money(txn.amount);
  }
}

function VoidControl({ portfolioId, txn }: { portfolioId: number; txn: Transaction }) {
  const mutation = useVoidTransaction(portfolioId);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  if (!open) {
    return (
      <SecondaryButton onClick={() => setOpen(true)} aria-label={`Void ${TRANSACTION_LABELS[txn.txn_type].toLowerCase()} of ${formatDate(txn.trade_date)}`}>
        Void
      </SecondaryButton>
    );
  }
  return (
    <form
      aria-label="Void transaction"
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        mutation.mutate({ transactionId: txn.id, reason: reason.trim() });
      }}
    >
      <TextField id={`void-reason-${txn.id}`} label="Reason" required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} autoFocus />
      <div className="flex gap-2">
        <PrimaryButton pending={mutation.isPending}>Void transaction</PrimaryButton>
        <SecondaryButton onClick={() => setOpen(false)}>Keep it</SecondaryButton>
      </div>
      {mutation.isError ? <WriteErrors title="Not voided" lines={writeErrorLines(mutation.error)} /> : null}
    </form>
  );
}

function LedgerPanel({ portfolioId, readOnly }: { portfolioId: number; readOnly: boolean }) {
  const query = useTransactions(portfolioId);
  return (
    <Panel
      title="Ledger"
      description="Every transaction in trade-date order. Voided entries are kept, struck through, and left out of every figure."
    >
      <div className="space-y-6">
        {readOnly ? null : <AddTransactionForm portfolioId={portfolioId} />}
        {query.isPending ? <LoadingRows label="Loading transactions" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data && query.data.items.length === 0 ? (
          <EmptyNotice title="No transactions yet">
            {readOnly ? "This demo portfolio has no transactions." : "Start with a deposit, then record your buys."}
          </EmptyNotice>
        ) : null}
        {query.data && query.data.items.length > 0 ? (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[48rem] text-sm">
              <caption className="sr-only">Transactions</caption>
              <thead>
                <tr className="border-b border-line text-left text-faint">
                  <th scope="col" className="py-2 pr-4 font-normal">Date</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Type</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Symbol</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Detail</th>
                  <th scope="col" className="py-2 pr-4 text-right font-normal">Cash effect</th>
                  <th scope="col" className="py-2 font-normal"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((txn) => {
                  const voided = txn.voided_at !== null;
                  return (
                    <tr key={txn.id} className={`border-b border-line/60 align-top ${voided ? "text-faint" : ""}`}>
                      <td className={`py-2 pr-4 tabular-nums ${voided ? "line-through" : ""}`}>{formatDate(txn.trade_date)}</td>
                      <td className="py-2 pr-4">
                        <span className={voided ? "line-through" : ""}>{TRANSACTION_LABELS[txn.txn_type]}</span>
                        {voided ? <span className="block text-xs">Voided: {txn.void_reason}</span> : null}
                      </td>
                      <td className="py-2 pr-4">{txn.symbol ?? ""}</td>
                      <td className={`py-2 pr-4 tabular-nums ${voided ? "line-through" : ""}`}>
                        {transactionDetail(txn)}
                        {txn.note ? <span className="block text-xs text-faint">{txn.note}</span> : null}
                      </td>
                      <td className={`py-2 pr-4 text-right tabular-nums ${voided ? "line-through" : ""}`}>{signedMoney(txn.cash_effect)}</td>
                      <td className="py-2 text-right">{voided || readOnly ? null : <VoidControl portfolioId={portfolioId} txn={txn} />}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------------
// Settings

function SettingsPanel({ portfolio }: { portfolio: Portfolio }) {
  const router = useRouter();
  const update = useUpdatePortfolio(portfolio.id);
  const remove = useDeletePortfolio();
  const [method, setMethod] = useState(portfolio.cost_basis_method);
  const [benchmark, setBenchmark] = useState(portfolio.benchmark_symbol ?? "");
  const [confirmName, setConfirmName] = useState("");

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const patch: PortfolioPatch = { cost_basis_method: method, benchmark_symbol: benchmark.trim() || null };
    update.mutate(patch);
  }

  return (
    <Panel title="Settings" description="Changing the cost basis method recomputes every gain from the ledger.">
      <div className="grid gap-8 lg:grid-cols-2">
        <form onSubmit={save} aria-label="Portfolio settings" className="space-y-4">
          <div>
            <p className="text-sm text-faint">Cost basis method</p>
            <div className="mt-1">
              <Segmented legend="Cost basis method" name="settings-method" options={METHODS} labels={COST_BASIS_LABELS} value={method} onChange={setMethod} />
            </div>
          </div>
          <TextField
            id="settings-benchmark"
            label="Benchmark symbol"
            maxLength={16}
            value={benchmark}
            onChange={(event) => setBenchmark(event.target.value)}
            hint="Leave empty for no benchmark."
          />
          <PrimaryButton pending={update.isPending}>Save settings</PrimaryButton>
          {update.isSuccess && !update.isPending ? <p role="status" className="text-sm text-ok-soft">Settings saved.</p> : null}
          {update.isError ? <WriteErrors title="Settings not saved" lines={writeErrorLines(update.error)} /> : null}
        </form>
        <form
          aria-label="Delete portfolio"
          className="space-y-3 rounded-sm border border-fail/30 px-4 py-3"
          onSubmit={(event) => {
            event.preventDefault();
            remove.mutate(portfolio.id, { onSuccess: () => router.push("/portfolios") });
          }}
        >
          <p className="text-sm font-semibold text-ink">Delete this portfolio</p>
          <p className="text-sm text-muted">
            Removes the portfolio and its {portfolio.transaction_count} transactions. Stored prices are kept. This cannot be undone.
          </p>
          <TextField
            id="delete-confirm"
            label={`Type “${portfolio.name}” to confirm`}
            value={confirmName}
            onChange={(event) => setConfirmName(event.target.value)}
            autoComplete="off"
          />
          <button
            type="submit"
            disabled={confirmName !== portfolio.name || remove.isPending}
            className="rounded-sm border border-fail/60 bg-fail/10 px-3 py-1.5 text-sm font-medium text-ink hover:bg-fail/20 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Delete portfolio
          </button>
          {remove.isError ? <WriteErrors title="Portfolio not deleted" lines={writeErrorLines(remove.error)} /> : null}
        </form>
      </div>
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------------

function HoldingsSection({ portfolioId }: { portfolioId: number }) {
  const query = useHoldings(portfolioId);
  if (query.isPending) return <LoadingRows label="Loading holdings" rows={4} />;
  if (query.isError) return <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />;
  return (
    <>
      <SummaryTiles holdings={query.data} />
      <Warnings holdings={query.data} />
      <HoldingsPanel holdings={query.data} />
    </>
  );
}

export function PortfolioDetail({ id }: { id: string }) {
  const portfolioId = /^[1-9][0-9]{0,9}$/.test(id) ? Number(id) : 0;
  const query = usePortfolio(portfolioId);

  if (portfolioId === 0) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Portfolio not found</h1>
        <Link href="/portfolios" className="text-sm text-ok-soft underline-offset-4 hover:underline">Back to portfolios</Link>
      </div>
    );
  }
  if (query.isPending) return <LoadingRows label="Loading portfolio" rows={6} />;
  if (query.isError) {
    if (isLocalOnlyRefusal(query.error)) return <LocalOnlyNotice />;
    const notFound = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">{notFound ? "Portfolio not found" : "Portfolio"}</h1>
        <ErrorNotice error={query.error} onRetry={notFound ? undefined : () => void query.refetch()} />
        <Link href="/portfolios" className="text-sm text-ok-soft underline-offset-4 hover:underline">Back to portfolios</Link>
      </div>
    );
  }

  const portfolio = query.data;
  return (
    <div className="space-y-8">
      <header className="border-b border-line pb-6">
        <Link href="/portfolios" className="text-sm text-muted underline-offset-4 hover:underline">Portfolios</Link>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">{portfolio.name}</h1>
        <p className="mt-2 flex flex-wrap items-center gap-3 text-sm text-muted">
          <span>{COST_BASIS_LABELS[portfolio.cost_basis_method]} cost basis</span>
          <span>Benchmark: {portfolio.benchmark_symbol ?? "none"}</span>
          <span>{portfolio.base_currency}</span>
          {portfolio.is_demo ? <StatusIndicator tone="planned" label="Demo data (synthetic)" /> : null}
        </p>
        {portfolio.read_only ? (
          <div className="mt-3">
            <DemoScopeNote />
          </div>
        ) : null}
        <div className="mt-4">
          <ExportMenu params={{ type: "portfolio", portfolio_id: portfolio.id }} label="Export portfolio" />
        </div>
      </header>
      <HoldingsSection portfolioId={portfolio.id} />
      <PerformancePanel portfolioId={portfolio.id} />
      <PortfolioRiskPanel portfolioId={portfolio.id} />
      <LedgerPanel portfolioId={portfolio.id} readOnly={portfolio.read_only} />
      {portfolio.read_only ? null : <SettingsPanel key={portfolio.id} portfolio={portfolio} />}
    </div>
  );
}
