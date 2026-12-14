"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { PriceImportRequest, PriceImportResult, Security } from "@/lib/api/client";
import { useImportPrices, useSecurities } from "@/lib/api/queries";
import { formatCount, formatDate, formatPrice, parseDecimal } from "@/lib/format";

import { PrimaryButton, SelectField, TextField, WriteErrors } from "./fields";
import { writeErrorLines } from "./labels";

const SECURITY_TYPES = ["stock", "etf", "fund", "other"] as const;
const RUN_TONE = { succeeded: "ok", partial: "warn", failed: "fail", running: "pending" } as const;

export function SourceBadge({ userProvided, name }: { userProvided: boolean; name: string }) {
  return userProvided ? (
    <span
      title="Prices supplied by you in a CSV file. FinSight has not verified them against any market."
      className="inline-flex items-center rounded-sm border border-warn/40 px-1.5 py-0.5 text-xs text-warn"
    >
      User-provided
    </span>
  ) : (
    <span className="text-xs text-muted">{name}</span>
  );
}

function CoverageTable({ securities }: { securities: Security[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[40rem] text-sm">
        <caption className="sr-only">Stored prices by security and source</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-4 font-normal">Symbol</th>
            <th scope="col" className="py-2 pr-4 font-normal">Source</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Prices</th>
            <th scope="col" className="py-2 pr-4 font-normal">From</th>
            <th scope="col" className="py-2 pr-4 font-normal">To</th>
            <th scope="col" className="py-2 text-right font-normal">Latest close</th>
          </tr>
        </thead>
        <tbody>
          {securities.flatMap((security) =>
            security.coverage.length === 0
              ? [
                  <tr key={security.symbol} className="border-b border-line/60">
                    <th scope="row" className="py-2 pr-4 text-left font-medium text-ink">{security.symbol}</th>
                    <td colSpan={5} className="py-2 text-muted">No prices stored</td>
                  </tr>,
                ]
              : security.coverage.map((coverage) => (
                  <tr key={`${security.symbol}-${coverage.source.code}`} className="border-b border-line/60">
                    <th scope="row" className="py-2 pr-4 text-left font-medium text-ink">
                      {security.symbol}
                      {security.valuation_source === coverage.source.code && security.coverage.length > 1 ? (
                        <span className="ml-2 text-xs font-normal text-faint">used for valuation</span>
                      ) : null}
                    </th>
                    <td className="py-2 pr-4">
                      <SourceBadge
                        userProvided={coverage.source.user_provided}
                        name={coverage.source.source_name}
                      />
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums">{formatCount(coverage.prices)}</td>
                    <td className="py-2 pr-4 tabular-nums">{formatDate(coverage.first_date)}</td>
                    <td className="py-2 pr-4 tabular-nums">{formatDate(coverage.last_date)}</td>
                    <td className="py-2 text-right tabular-nums">
                      {formatPrice(parseDecimal(coverage.latest_close), security.currency ?? "USD")}
                    </td>
                  </tr>
                )),
          )}
        </tbody>
      </table>
    </div>
  );
}

function ImportOutcome({ result }: { result: PriceImportResult }) {
  return (
    <div role="status" className="space-y-2 rounded-sm border border-line px-4 py-3 text-sm">
      <StatusIndicator
        tone={RUN_TONE[result.status]}
        label={`Run ${result.run_id}: ${result.status} · ${result.symbol}`}
      />
      <p className="text-muted">
        {formatCount(result.rows_stored)} of {formatCount(result.rows_received)} rows stored (
        {formatCount(result.rows_inserted)} new, {formatCount(result.rows_updated)} changed,{" "}
        {formatCount(result.rows_unchanged)} unchanged); {formatCount(result.rows_excluded)} excluded.
        {result.first_date ? ` Dates ${result.first_date} to ${result.last_date}.` : ""}
      </p>
      <ul className="space-y-1 text-muted">
        {result.findings.map((finding) => (
          <li key={finding.validation_type}>
            <span className={finding.status === "failed" ? "text-fail" : finding.status === "warning" ? "text-warn" : "text-ok-soft"}>
              {finding.status}
            </span>{" "}
            {finding.message}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ImportForm() {
  const mutation = useImportPrices();
  const [symbol, setSymbol] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [securityType, setSecurityType] = useState<string>("");
  const [csv, setCsv] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    setCsv(await file.text());
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body: PriceImportRequest = {
      symbol: symbol.trim(),
      currency: currency.trim(),
      csv,
      security_type: securityType ? (securityType as PriceImportRequest["security_type"]) : null,
      file_name: fileName,
    };
    mutation.mutate(body);
  }

  return (
    <form onSubmit={submit} aria-label="Import prices from a CSV file" className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <TextField
          id="price-symbol"
          label="Symbol"
          required
          maxLength={16}
          value={symbol}
          onChange={(event) => setSymbol(event.target.value)}
          hint="e.g. SPY"
        />
        <TextField
          id="price-currency"
          label="Currency of the prices"
          required
          pattern="[A-Za-z]{3}"
          maxLength={3}
          value={currency}
          onChange={(event) => setCurrency(event.target.value)}
          hint="Three-letter code. FinSight never guesses it."
        />
        <SelectField
          id="price-type"
          label="Security type"
          value={securityType}
          onChange={(event) => setSecurityType(event.target.value)}
        >
          <option value="">Not stated</option>
          {SECURITY_TYPES.map((type) => (
            <option key={type} value={type}>
              {type === "etf" ? "ETF" : type[0]!.toUpperCase() + type.slice(1)}
            </option>
          ))}
        </SelectField>
      </div>
      <div>
        <label htmlFor="price-file" className="block text-sm text-faint">
          CSV file
        </label>
        <input
          id="price-file"
          type="file"
          accept=".csv,text/csv,text/plain"
          onChange={(event) => void onFile(event)}
          className="mt-1 block text-sm text-muted file:mr-3 file:rounded-sm file:border file:border-line-strong file:bg-transparent file:px-3 file:py-1.5 file:text-ink"
        />
      </div>
      <div>
        <label htmlFor="price-csv" className="block text-sm text-faint">
          Or paste the file content
        </label>
        <textarea
          id="price-csv"
          required
          rows={5}
          value={csv}
          onChange={(event) => {
            setCsv(event.target.value);
            setFileName(null);
          }}
          aria-describedby="price-csv-hint"
          className="mt-1 w-full rounded-sm border border-line-strong bg-base px-3 py-1.5 font-mono text-xs text-ink"
          placeholder={"date,open,high,low,close,adj_close,volume\n2024-01-02,…"}
        />
        <p id="price-csv-hint" className="mt-1 text-xs text-faint">
          Header row required. date (YYYY-MM-DD) and close are required; open, high, low, adj_close,
          volume, dividend and split_ratio are optional. Malformed files are rejected whole, with every
          problem listed; rows with impossible prices are excluded and reported.
        </p>
      </div>
      <PrimaryButton pending={mutation.isPending}>
        {mutation.isPending ? "Importing…" : "Import prices"}
      </PrimaryButton>
      {mutation.isError ? (
        <WriteErrors title="Prices not imported" lines={writeErrorLines(mutation.error)} />
      ) : null}
      {mutation.data ? <ImportOutcome result={mutation.data} /> : null}
    </form>
  );
}

export function PricesPanel() {
  const query = useSecurities();
  return (
    <Panel
      title="Prices"
      description="Daily prices FinSight has stored, by source. Each security is valued from one source only: the one with the most recent price."
    >
      <div className="space-y-6">
        {query.isPending ? <LoadingRows label="Loading stored prices" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data && query.data.items.length === 0 ? (
          <EmptyNotice title="No prices stored">
            Holdings stay unpriced until prices are imported. Import a CSV below, or configure the Tiingo
            provider and run <code className="font-mono text-xs">python -m app.cli prices refresh</code>.
          </EmptyNotice>
        ) : null}
        {query.data && query.data.items.length > 0 ? <CoverageTable securities={query.data.items} /> : null}
        <section aria-label="Import prices" className="space-y-3 border-t border-line pt-5">
          <h3 className="text-sm font-semibold text-ink">Import prices from a CSV file</h3>
          <ImportForm />
        </section>
      </div>
    </Panel>
  );
}
