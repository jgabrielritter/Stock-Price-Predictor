"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator, type Tone } from "@/components/ui/StatusIndicator";
import type { IngestionRun } from "@/lib/api/client";
import { usePipelineRuns } from "@/lib/api/queries";
import { formatCount, formatDateTime, formatSeconds } from "@/lib/format";

const PAGE_SIZE = 20;

const RUN_TYPE_LABELS: Record<NonNullable<IngestionRun["run_type"]>, string> = {
  company_ingest: "Company ingest",
  metadata_refresh: "Metadata refresh",
  facts_refresh: "Facts refresh",
  reprocess: "Reprocess",
  ticker_map_refresh: "Ticker map refresh",
  price_import: "Price import (CSV)",
  price_refresh: "Price refresh",
  rate_import: "Rate import (CSV)",
  rate_refresh: "Rate refresh (FRED)",
};

const RUN_TONE: Record<IngestionRun["status"], Tone> = {
  running: "pending",
  succeeded: "ok",
  partial: "warn",
  failed: "fail",
};

export function PipelineRunsPanel() {
  const [page, setPage] = useState(1);
  const query = usePipelineRuns(page, PAGE_SIZE);
  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.total / PAGE_SIZE)) : 1;

  return (
    <Panel
      title="Ingestion history"
      description="Every collection run, newest first. Runs are recorded by ingestion jobs only."
    >
      {query.isPending ? <LoadingRows label="Loading ingestion runs" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.total === 0 ? (
        <EmptyNotice title="No ingestion runs recorded">
          No data has been collected yet. Runs are started with the SEC command-line tool
          (<code className="font-mono text-xs">python -m app.cli sec ingest</code>) and appear here
          with their record counts, validation results and SEC request counts.
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total > 0 ? (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[64rem] text-left text-sm">
              <caption className="sr-only">Ingestion runs</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Run</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Source</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Type</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Started</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Duration</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Companies</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Processed</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Failed</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">New raw facts</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">New normalized</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Warnings / failures</th>
                  <th scope="col" className="py-2 text-right font-medium">SEC requests</th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((run) => (
                  <tr key={run.id} className="border-b border-line align-top last:border-b-0">
                    <td className="py-2 pr-4 font-mono text-xs text-muted">{run.id}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-muted">{run.data_source_code}</td>
                    <td className="py-2 pr-4 text-muted">
                      {run.run_type ? RUN_TYPE_LABELS[run.run_type] : "—"}
                    </td>
                    <td className="py-2 pr-4">
                      <StatusIndicator tone={RUN_TONE[run.status]} label={run.status} />
                      {run.error_summary ? (
                        <p className="mt-1 max-w-xs text-xs text-muted">{run.error_summary}</p>
                      ) : null}
                    </td>
                    <td className="py-2 pr-4 text-muted">{formatDateTime(run.started_at)}</td>
                    <td className="py-2 pr-4 text-right">{formatSeconds(run.duration_seconds)}</td>
                    <td className="py-2 pr-4 text-right">
                      {formatCount(run.companies_processed)}
                      {run.companies_failed > 0 ? (
                        <span className="text-fail"> ({formatCount(run.companies_failed)} failed)</span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-4 text-right">{formatCount(run.records_processed)}</td>
                    <td className="py-2 pr-4 text-right">{formatCount(run.records_failed)}</td>
                    <td className="py-2 pr-4 text-right">{formatCount(run.raw_facts_inserted)}</td>
                    <td className="py-2 pr-4 text-right">{formatCount(run.normalized_facts_created)}</td>
                    <td className="py-2 pr-4 text-right">
                      {formatCount(run.validation_warnings)} / {formatCount(run.validation_failures)}
                    </td>
                    <td className="py-2 text-right">{formatCount(run.api_requests)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {totalPages > 1 ? (
            <div className="mt-4 flex items-center gap-3 text-sm">
              <button
                type="button"
                disabled={page === 1}
                onClick={() => setPage((value) => value - 1)}
                className="rounded-sm border border-line-strong px-3 py-1.5 disabled:opacity-40"
              >
                Previous page
              </button>
              <span className="text-muted">
                Page {page} of {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((value) => value + 1)}
                className="rounded-sm border border-line-strong px-3 py-1.5 disabled:opacity-40"
              >
                Next page
              </button>
            </div>
          ) : null}
        </>
      ) : null}
    </Panel>
  );
}
