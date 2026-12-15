"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { Segmented } from "@/features/analytics/ViewToggle";
import { PrimaryButton, SelectField, TextField } from "@/features/portfolios/fields";
import { isLocalOnlyRefusal } from "@/features/portfolios/labels";
import type { CorrelationMatrix, Security } from "@/lib/api/client";
import { useCorrelation, useSecurities, useSecurityRisk } from "@/lib/api/queries";
import { formatCount, parseDecimal } from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import { WINDOW_LABELS, WINDOW_TITLES, WINDOWS, reasonLabel, type WindowOption } from "./labels";
import { ReturnMeasureGrid, RiskContext, RiskWarnings } from "./Measures";
import { RatesPanel } from "./RatesPanel";

const DEFAULT_BENCHMARK = "SPY";

function WindowControl({ name, value, onChange }: { name: string; value: WindowOption; onChange: (value: WindowOption) => void }) {
  return (
    <Segmented
      legend="Window"
      name={name}
      options={WINDOWS}
      labels={WINDOW_LABELS}
      titles={WINDOW_TITLES}
      value={value}
      onChange={onChange}
    />
  );
}

function priced(securities: Security[]): string[] {
  return securities.filter((s) => s.coverage.length > 0).map((s) => s.symbol);
}

function SecurityRiskPanel({ symbols }: { symbols: string[] }) {
  const [symbol, setSymbol] = useState(symbols[0] ?? "");
  const [benchmarkDraft, setBenchmarkDraft] = useState(
    symbols.includes(DEFAULT_BENCHMARK) ? DEFAULT_BENCHMARK : (symbols.find((s) => s !== symbols[0]) ?? DEFAULT_BENCHMARK),
  );
  const [benchmark, setBenchmark] = useState(benchmarkDraft);
  const [window, setWindow] = useState<WindowOption>("252");
  const query = useSecurityRisk({ symbol, window: Number(window), benchmark });

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBenchmark(benchmarkDraft.trim().toUpperCase() || DEFAULT_BENCHMARK);
  }

  return (
    <Panel
      title="Security risk"
      description="Volatility, drawdown, Sharpe ratio, beta, correlation and downside for one security over a trailing window of daily returns."
      actions={<WindowControl name="security-window" value={window} onChange={setWindow} />}
    >
      <div className="space-y-5">
        <form onSubmit={apply} aria-label="Choose a security and benchmark" className="grid items-end gap-3 sm:grid-cols-3">
          <SelectField id="risk-symbol" label="Security" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </SelectField>
          <TextField
            id="risk-benchmark"
            label="Benchmark symbol"
            maxLength={16}
            value={benchmarkDraft}
            onChange={(event) => setBenchmarkDraft(event.target.value)}
          />
          <div>
            <PrimaryButton>Apply benchmark</PrimaryButton>
          </div>
        </form>
        {query.isPending ? <LoadingRows label="Computing risk measures" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data ? (
          <div className="space-y-4" aria-busy={query.isFetching || undefined}>
            <RiskContext
              window={query.data.window}
              benchmark={query.data.benchmark}
              riskFree={query.data.risk_free}
              basis={query.data.price_basis}
            />
            <ReturnMeasureGrid measures={query.data.measures} />
            <RiskWarnings warnings={query.data.warnings} />
            <ExportMenu params={{ type: "security_risk", symbol, window: Number(window), benchmark }} label="Export security risk" />
          </div>
        ) : null}
      </div>
    </Panel>
  );
}

function CorrelationTable({ matrix }: { matrix: CorrelationMatrix }) {
  const cell = (a: string, b: string) =>
    matrix.cells.find((c) => (c.a === a && c.b === b) || (c.a === b && c.b === a));
  return (
    <div className="overflow-x-auto">
      <table className="text-sm">
        <caption className="sr-only">Correlation of daily returns between each pair of securities</caption>
        <thead>
          <tr className="border-b border-line text-faint">
            <td />
            {matrix.symbols.map((s) => (
              <th key={s} scope="col" className="px-3 py-2 text-right font-normal">
                {s}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {matrix.symbols.map((row) => (
            <tr key={row} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-3 text-left font-medium text-ink">
                {row}
              </th>
              {matrix.symbols.map((col) => {
                if (row === col) {
                  return (
                    <td key={col} className="px-3 py-2 text-right text-faint">
                      1.00
                    </td>
                  );
                }
                const found = cell(row, col);
                const value = parseDecimal(found?.value);
                return (
                  <td
                    key={col}
                    className="px-3 py-2 text-right tabular-nums text-ink"
                    title={found ? `${formatCount(found.observations)} shared daily returns` : undefined}
                  >
                    {value !== null ? value.toFixed(2) : <span className="text-xs text-warn">{reasonLabel(found?.reason)}</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CorrelationPanel({ symbols }: { symbols: string[] }) {
  const initial = symbols.slice(0, 6);
  const [draft, setDraft] = useState(initial.join(", "));
  const [chosen, setChosen] = useState(initial);
  const [window, setWindow] = useState<WindowOption>("252");
  const query = useCorrelation({ symbols: chosen, window: Number(window) });

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parts = draft.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
    setChosen([...new Set(parts)]);
  }

  return (
    <Panel
      title="Correlation"
      description="Pearson correlation of daily returns for each pair, over the dates both securities have a price."
      actions={<WindowControl name="correlation-window" value={window} onChange={setWindow} />}
    >
      <div className="space-y-4">
        <form onSubmit={apply} aria-label="Choose securities to correlate" className="grid items-end gap-3 sm:grid-cols-[1fr_auto]">
          <TextField
            id="correlation-symbols"
            label="Symbols (2 to 10, comma-separated)"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          <div>
            <PrimaryButton>Compare</PrimaryButton>
          </div>
        </form>
        {chosen.length < 2 ? (
          <EmptyNotice title="Choose at least two securities">Correlation compares pairs of securities.</EmptyNotice>
        ) : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.isPending && chosen.length >= 2 ? <LoadingRows label="Computing correlations" /> : null}
        {query.data ? (
          <div className="space-y-3">
            <p className="text-sm font-medium text-ink">{query.data.statement}</p>
            <CorrelationTable matrix={query.data} />
            <RiskWarnings warnings={query.data.warnings} />
          </div>
        ) : null}
      </div>
    </Panel>
  );
}

export function RiskLocalOnlyNotice() {
  return (
    <div role="alert" className="rounded-md border border-warn/40 bg-warn/5 px-5 py-4">
      <p className="text-sm font-semibold text-warn">Risk analytics are off on this deployment</p>
      <p className="mt-1 max-w-prose text-sm text-muted">
        Risk is computed from stored prices and portfolios, which FinSight serves only when the API runs with{" "}
        <code className="font-mono text-xs">FINSIGHT_ENV=development</code> (or test) on your own machine.
      </p>
      <p className="mt-2 max-w-prose text-sm text-muted">
        The read-only demo portfolio shows its risk on its own page:{" "}
        <Link href="/portfolios" className="text-ok-soft underline-offset-4 hover:underline">
          open Portfolios
        </Link>
        .
      </p>
    </div>
  );
}

export function RiskView() {
  const securities = useSecurities();
  if (securities.isError && isLocalOnlyRefusal(securities.error)) return <RiskLocalOnlyNotice />;
  const symbols = securities.data ? priced(securities.data.items) : [];
  return (
    <div className="space-y-6">
      {securities.isPending ? <LoadingRows label="Loading securities" /> : null}
      {securities.isError ? <ErrorNotice error={securities.error} onRetry={() => void securities.refetch()} /> : null}
      {securities.data && symbols.length === 0 ? (
        <EmptyNotice title="No prices stored">
          Risk measures need daily prices. Import a CSV on the Portfolios page, or configure Tiingo and run{" "}
          <code className="font-mono text-xs">python -m app.cli prices refresh</code>.
        </EmptyNotice>
      ) : null}
      {symbols.length > 0 ? <SecurityRiskPanel key={symbols.join(",")} symbols={symbols} /> : null}
      {symbols.length > 1 ? <CorrelationPanel key={`c-${symbols.join(",")}`} symbols={symbols} /> : null}
      <RatesPanel />
    </div>
  );
}
