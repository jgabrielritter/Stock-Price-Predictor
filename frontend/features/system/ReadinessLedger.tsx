"use client";

import type { ReactNode } from "react";

import { StatusIndicator, type Tone } from "@/components/ui/StatusIndicator";
import { formatCount, formatMilliseconds } from "@/lib/format";
import {
  useApiHealth,
  useDatabaseHealth,
  useDataSources,
  usePipelineRuns,
} from "@/lib/api/queries";

import { apiStatus, databaseStatus, financialDataStatus, ingestionLabel } from "./status";

function LedgerRow({
  label,
  tone,
  status,
  detail,
}: {
  label: string;
  tone: Tone;
  status: string;
  detail?: ReactNode;
}) {
  return (
    <div className="grid gap-x-4 gap-y-1 border-b border-line py-3 last:border-b-0 sm:grid-cols-[11rem_1fr]">
      <dt className="text-sm text-muted">{label}</dt>
      <dd>
        <StatusIndicator tone={tone} label={status} />
        {detail ? <div className="mt-1 text-sm text-faint">{detail}</div> : null}
      </dd>
    </div>
  );
}

function Column({ title, summary, children }: { title: string; summary: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="rounded-md border border-line bg-panel px-5 py-4">
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <p className="mt-1 text-sm text-muted">{summary}</p>
      <dl className="mt-3">{children}</dl>
    </section>
  );
}

/**
 * The overview's central element: infrastructure readiness and financial-data availability,
 * side by side, so a working API is never mistaken for available data.
 */
export function ReadinessLedger() {
  const apiQuery = useApiHealth();
  const databaseQuery = useDatabaseHealth();
  const sourcesQuery = useDataSources();
  const runsQuery = usePipelineRuns(1, 1);

  const api = apiStatus(apiQuery);
  const database = databaseStatus(databaseQuery);
  const data = financialDataStatus(sourcesQuery);
  const configuration = apiQuery.data?.configuration;
  const migrations = databaseQuery.data?.migrations;

  const migrationRow = (() => {
    if (!databaseQuery.data) return { tone: "pending" as Tone, status: "Unknown" };
    if (migrations?.up_to_date) return { tone: "ok" as Tone, status: "Up to date" };
    if (databaseQuery.data.status === "unavailable" || databaseQuery.data.status === "not_configured") {
      return { tone: "fail" as Tone, status: "Cannot check" };
    }
    return { tone: "warn" as Tone, status: "Pending" };
  })();

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Column
        title="Infrastructure"
        summary="Whether the application itself is running. This says nothing about data."
      >
        <LedgerRow
          label="API process"
          tone={api.tone}
          status={api.label}
          detail={apiQuery.data ? `Version ${apiQuery.data.version}, ${apiQuery.data.environment}` : undefined}
        />
        <LedgerRow
          label="Database"
          tone={database.tone}
          status={database.label}
          detail={
            databaseQuery.data
              ? databaseQuery.data.database.reachable
                ? `PostgreSQL ${databaseQuery.data.database.server_version}, ${formatMilliseconds(
                    databaseQuery.data.database.latency_ms,
                  )} round trip`
                : databaseQuery.data.detail
              : undefined
          }
        />
        <LedgerRow
          label="Schema migrations"
          tone={migrationRow.tone}
          status={migrationRow.status}
          detail={
            migrations?.head_revision ? (
              <>
                Applied <code className="font-mono">{migrations.current_revision ?? "none"}</code>,
                latest <code className="font-mono">{migrations.head_revision}</code>
              </>
            ) : undefined
          }
        />
        <LedgerRow
          label="Configuration"
          tone={!configuration ? "pending" : configuration.status === "complete" ? "ok" : "warn"}
          status={
            !configuration
              ? "Unknown"
              : configuration.status === "complete"
                ? "Complete"
                : `${configuration.issues.length} setting${configuration.issues.length === 1 ? "" : "s"} missing`
          }
          detail={configuration?.issues.map((issue) => issue.setting).join(", ") || undefined}
        />
      </Column>

      <Column
        title="Financial data"
        summary="What FinSight can actually analyse. Values appear only after ingestion from a documented source."
      >
        <LedgerRow label="Available data" tone={data.tone} status={data.label} />
        {sourcesQuery.data?.items.map((source) => {
          const ingestion = ingestionLabel(source.status);
          return (
            <LedgerRow
              key={source.code}
              label={source.source_name}
              tone={ingestion.tone}
              status={ingestion.label}
              detail={
                source.status.configuration === "incomplete"
                  ? source.status.configuration_messages.join(" ")
                  : "Configuration complete"
              }
            />
          );
        })}
        {sourcesQuery.isError ? (
          <LedgerRow
            label="Data sources"
            tone="fail"
            status="Cannot be listed"
            detail="The data-source registry needs a working database."
          />
        ) : null}
        <LedgerRow
          label="Ingestion runs"
          tone={runsQuery.data ? (runsQuery.data.total > 0 ? "ok" : "planned") : runsQuery.isError ? "fail" : "pending"}
          status={
            runsQuery.data
              ? runsQuery.data.total > 0
                ? `${formatCount(runsQuery.data.total)} recorded`
                : "None recorded"
              : runsQuery.isError
                ? "Cannot be listed"
                : "Checking"
          }
        />
        <LedgerRow
          label="Company financials"
          tone="planned"
          status="Per ingested company"
          detail="Statements, ratios and comparisons are computed only for companies whose SEC filings have been ingested. Portfolio values need stored prices."
        />
      </Column>
    </div>
  );
}
