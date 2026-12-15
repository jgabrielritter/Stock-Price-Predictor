"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { Segmented } from "@/features/analytics/ViewToggle";
import type { Portfolio, PortfolioInput } from "@/lib/api/client";
import { useCreatePortfolio, usePortfolios } from "@/lib/api/queries";
import { formatCount, formatDate } from "@/lib/format";

import { PrimaryButton, TextField, WriteErrors } from "./fields";
import { COST_BASIS_LABELS, isLocalOnlyRefusal, writeErrorLines } from "./labels";
import { PricesPanel } from "./PricesPanel";

const METHODS = ["fifo", "average_cost"] as const;

export function LocalOnlyNotice() {
  return (
    <div role="alert" className="rounded-md border border-warn/40 bg-warn/5 px-5 py-4">
      <p className="text-sm font-semibold text-warn">Portfolios are off on this deployment</p>
      <p className="mt-1 max-w-prose text-sm text-muted">
        FinSight has no login yet, so portfolios and stored prices are served only when the API runs
        with <code className="font-mono text-xs">FINSIGHT_ENV=development</code> (or test) on your own
        machine. A shared deployment shows its demo portfolios, read-only. Company fundamentals are
        unaffected.
      </p>
    </div>
  );
}

/** Shown on a shared deployment, which serves demo portfolios read-only. */
export function DemoScopeNote() {
  return (
    <p role="note" className="max-w-prose text-sm text-muted">
      Read-only demo. This deployment has no login, so it shows only demo portfolios, built from
      synthetic prices that are not market data, and nothing can be changed. Run FinSight on your own
      machine to keep your own portfolios.
    </p>
  );
}

export function LocalScopeNote() {
  return (
    <p className="max-w-prose text-sm text-muted">
      Single-owner, local mode: there are no accounts yet, so anyone who can reach this API can read
      and change these portfolios. Keep it on your own machine. Taxes are out of scope.
    </p>
  );
}

function PortfolioTable({ items }: { items: Portfolio[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <caption className="sr-only">Portfolios</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-4 font-normal">Name</th>
            <th scope="col" className="py-2 pr-4 font-normal">Cost basis</th>
            <th scope="col" className="py-2 pr-4 font-normal">Benchmark</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Transactions</th>
            <th scope="col" className="py-2 font-normal">First trade</th>
          </tr>
        </thead>
        <tbody>
          {items.map((portfolio) => (
            <tr key={portfolio.id} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-4 text-left font-medium">
                <Link
                  href={`/portfolios/${portfolio.id}`}
                  className="rounded-sm text-ok-soft underline-offset-4 hover:underline"
                >
                  {portfolio.name}
                </Link>
                {portfolio.is_demo ? <span className="ml-2 text-xs text-faint">demo</span> : null}
              </th>
              <td className="py-2 pr-4 text-muted">{COST_BASIS_LABELS[portfolio.cost_basis_method]}</td>
              <td className="py-2 pr-4 text-muted">{portfolio.benchmark_symbol ?? "None"}</td>
              <td className="py-2 pr-4 text-right tabular-nums">{formatCount(portfolio.transaction_count)}</td>
              <td className="py-2 tabular-nums text-muted">{formatDate(portfolio.first_trade_date)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CreatePortfolioForm() {
  const router = useRouter();
  const mutation = useCreatePortfolio();
  const [name, setName] = useState("");
  const [method, setMethod] = useState<PortfolioInput["cost_basis_method"]>("fifo");
  const [benchmark, setBenchmark] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate(
      {
        name: name.trim(),
        cost_basis_method: method,
        benchmark_symbol: benchmark.trim() || null,
      },
      { onSuccess: (created) => router.push(`/portfolios/${created.id}`) },
    );
  }

  return (
    <form onSubmit={submit} aria-label="Create a portfolio" className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          id="portfolio-name"
          label="Name"
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <TextField
          id="portfolio-benchmark"
          label="Benchmark symbol (optional)"
          maxLength={16}
          value={benchmark}
          onChange={(event) => setBenchmark(event.target.value)}
          hint="An ETF such as SPY, compared on its adjusted close. Import its prices separately."
        />
      </div>
      <div>
        <p className="text-sm text-faint">Cost basis method</p>
        <div className="mt-1">
          <Segmented
            legend="Cost basis method"
            name="cost-basis-method"
            options={METHODS}
            labels={COST_BASIS_LABELS}
            value={method ?? "fifo"}
            onChange={setMethod}
          />
        </div>
      </div>
      <PrimaryButton pending={mutation.isPending}>
        {mutation.isPending ? "Creating…" : "Create portfolio"}
      </PrimaryButton>
      {mutation.isError ? (
        <WriteErrors title="Portfolio not created" lines={writeErrorLines(mutation.error)} />
      ) : null}
    </form>
  );
}

export function PortfoliosView() {
  const query = usePortfolios();
  if (query.isError && isLocalOnlyRefusal(query.error)) return <LocalOnlyNotice />;
  const readOnly = query.data?.read_only ?? false;
  return (
    <div className="space-y-6">
      {readOnly ? <DemoScopeNote /> : <LocalScopeNote />}
      <Panel
        title={readOnly ? "Demo portfolios" : "Your portfolios"}
        description="Each portfolio is a ledger of transactions; holdings and returns are recomputed from it."
      >
        {query.isPending ? <LoadingRows label="Loading portfolios" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data && query.data.items.length === 0 ? (
          readOnly ? (
            <EmptyNotice title="No demo portfolio">This deployment has not set up a demo portfolio.</EmptyNotice>
          ) : (
            <EmptyNotice title="No portfolios yet">
              Create one below, then record a deposit and your trades.
            </EmptyNotice>
          )
        ) : null}
        {query.data && query.data.items.length > 0 ? <PortfolioTable items={query.data.items} /> : null}
      </Panel>
      {readOnly || query.isPending ? null : (
        <>
          <Panel title="Create a portfolio" headingLevel="h2">
            <CreatePortfolioForm />
          </Panel>
          <PricesPanel />
        </>
      )}
    </div>
  );
}
