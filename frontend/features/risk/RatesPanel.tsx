"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { PrimaryButton, TextField, WriteErrors } from "@/features/portfolios/fields";
import { writeErrorLines } from "@/features/portfolios/labels";
import { SourceBadge } from "@/features/portfolios/PricesPanel";
import type { RateImportResult, RateSeriesCoverage } from "@/lib/api/client";
import { useImportRates, useRates } from "@/lib/api/queries";
import { formatCount, formatDate, parseDecimal } from "@/lib/format";

const RUN_TONE = { succeeded: "ok", partial: "warn", failed: "fail", running: "pending" } as const;

function RatesTable({ items }: { items: RateSeriesCoverage[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[40rem] text-sm">
        <caption className="sr-only">Stored rate series by source</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-4 font-normal">Series</th>
            <th scope="col" className="py-2 pr-4 font-normal">Source</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Observations</th>
            <th scope="col" className="py-2 pr-4 font-normal">From</th>
            <th scope="col" className="py-2 pr-4 font-normal">To</th>
            <th scope="col" className="py-2 text-right font-normal">Latest</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={`${item.series_code}-${item.source.code}`} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-4 text-left font-medium text-ink">
                {item.series_code}
                {item.used_for_risk && items.filter((i) => i.series_code === item.series_code).length > 1 ? (
                  <span className="ml-2 text-xs font-normal text-faint">used for risk</span>
                ) : null}
              </th>
              <td className="py-2 pr-4">
                <SourceBadge userProvided={item.source.user_provided} name={item.source.source_name} />
              </td>
              <td className="py-2 pr-4 text-right tabular-nums">{formatCount(item.observations)}</td>
              <td className="py-2 pr-4 tabular-nums">{formatDate(item.first_date)}</td>
              <td className="py-2 pr-4 tabular-nums">{formatDate(item.last_date)}</td>
              <td className="py-2 text-right tabular-nums">
                {parseDecimal(item.latest_value_percent)?.toFixed(2) ?? "—"}%
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ImportOutcome({ result }: { result: RateImportResult }) {
  return (
    <div role="status" className="space-y-2 rounded-sm border border-line px-4 py-3 text-sm">
      <StatusIndicator tone={RUN_TONE[result.status]} label={`Run ${result.run_id}: ${result.status} · ${result.series}`} />
      <p className="text-muted">
        {formatCount(result.rows_stored)} of {formatCount(result.rows_received)} dates stored (
        {formatCount(result.rows_inserted)} new, {formatCount(result.rows_updated)} changed,{" "}
        {formatCount(result.rows_unchanged)} unchanged); {formatCount(result.rows_missing)} without a value;{" "}
        {formatCount(result.rows_excluded)} excluded.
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
  const mutation = useImportRates();
  const [series, setSeries] = useState("DTB3");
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
    mutation.mutate({ series: series.trim(), csv, file_name: fileName });
  }

  return (
    <form onSubmit={submit} aria-label="Import rates from a CSV file" className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <TextField
          id="rate-series"
          label="Series"
          required
          maxLength={32}
          pattern="[A-Za-z0-9_]+"
          value={series}
          onChange={(event) => setSeries(event.target.value)}
          hint="DTB3 is the series risk analytics uses."
        />
        <div className="sm:col-span-2">
          <label htmlFor="rate-file" className="block text-sm text-faint">
            CSV file
          </label>
          <input
            id="rate-file"
            type="file"
            accept=".csv,text/csv,text/plain"
            onChange={(event) => void onFile(event)}
            className="mt-1 block text-sm text-muted file:mr-3 file:rounded-sm file:border file:border-line-strong file:bg-transparent file:px-3 file:py-1.5 file:text-ink"
          />
        </div>
      </div>
      <div>
        <label htmlFor="rate-csv" className="block text-sm text-faint">
          Or paste the file content
        </label>
        <textarea
          id="rate-csv"
          required
          rows={4}
          value={csv}
          onChange={(event) => {
            setCsv(event.target.value);
            setFileName(null);
          }}
          aria-describedby="rate-csv-hint"
          className="mt-1 w-full rounded-sm border border-line-strong bg-base px-3 py-1.5 font-mono text-xs text-ink"
          placeholder={"observation_date,DTB3\n2024-01-02,5.24"}
        />
        <p id="rate-csv-hint" className="mt-1 text-xs text-faint">
          Two columns: a date (YYYY-MM-DD) and the rate in percent per year (5.24 means 5.24%). A CSV
          downloaded from the FRED website imports as is. An empty cell or “.” means no value that day and
          is never treated as zero.
        </p>
      </div>
      <PrimaryButton pending={mutation.isPending}>{mutation.isPending ? "Importing…" : "Import rates"}</PrimaryButton>
      {mutation.isError ? <WriteErrors title="Rates not imported" lines={writeErrorLines(mutation.error)} /> : null}
      {mutation.data ? <ImportOutcome result={mutation.data} /> : null}
    </form>
  );
}

export function RatesPanel() {
  const query = useRates();
  return (
    <Panel
      title="Risk-free rate"
      description="Sharpe ratios and beta subtract a daily risk-free rate derived from the 3-month Treasury bill (DTB3). Without rates covering a window, both say so instead of assuming one."
    >
      <div className="space-y-6">
        {query.isPending ? <LoadingRows label="Loading stored rates" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data && query.data.items.length === 0 ? (
          <EmptyNotice title="No rates stored">
            Import a DTB3 CSV below, or set <code className="font-mono text-xs">FRED_API_KEY</code> and run{" "}
            <code className="font-mono text-xs">python -m app.cli rates refresh</code>.
          </EmptyNotice>
        ) : null}
        {query.data && query.data.items.length > 0 ? <RatesTable items={query.data.items} /> : null}
        <section aria-label="Import rates" className="space-y-3 border-t border-line pt-5">
          <h3 className="text-sm font-semibold text-ink">Import rates from a CSV file</h3>
          <ImportForm />
        </section>
      </div>
    </Panel>
  );
}
