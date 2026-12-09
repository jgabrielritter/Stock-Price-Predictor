"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator, type Tone } from "@/components/ui/StatusIndicator";
import type { IngestionRun } from "@/lib/api/client";
import { usePipelineRuns } from "@/lib/api/queries";
import { formatCount, formatDateTime } from "@/lib/format";

const PAGE_SIZE = 20;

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
          No data has been collected yet. SEC EDGAR ingestion is built in phase 2; each run will
          appear here with its record counts and validation results.
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total > 0 ? (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left text-sm">
              <caption className="sr-only">Ingestion runs</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Run</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Source</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Started</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Processed</th>
                  <th scope="col" className="py-2 text-right font-medium">Failed</th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((run) => (
                  <tr key={run.id} className="border-b border-line last:border-b-0">
                    <td className="py-2 pr-4 font-mono text-xs text-muted">{run.id}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-muted">{run.data_source_code}</td>
                    <td className="py-2 pr-4">
                      <StatusIndicator tone={RUN_TONE[run.status]} label={run.status} />
                    </td>
                    <td className="py-2 pr-4 text-muted">{formatDateTime(run.started_at)}</td>
                    <td className="py-2 pr-4 text-right">{formatCount(run.records_processed)}</td>
                    <td className="py-2 text-right">{formatCount(run.records_failed)}</td>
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
