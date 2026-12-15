"use client";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { DataSource } from "@/lib/api/client";
import { useDataSources } from "@/lib/api/queries";
import { formatCount, formatDate, formatDateTime } from "@/lib/format";

import { ingestionLabel, retrievalHealthLabel } from "./status";

function stringValue(config: Record<string, unknown>, key: string): string | undefined {
  const value = config[key];
  return typeof value === "string" ? value : undefined;
}

function Collection({ status }: { status: DataSource["status"] }) {
  const health = retrievalHealthLabel(status.retrieval_health);
  const counts = status.record_counts;
  const prices = status.price_counts;
  const rates = status.rate_counts;
  const issues = status.open_validation_issues;
  return (
    <div className="space-y-3">
      <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-faint">Retrieval health</dt>
          <dd className="mt-1">
            <StatusIndicator tone={health.tone} label={health.label} />
          </dd>
          <dd className="mt-1 text-xs text-muted">{status.retrieval_health_reason}</dd>
        </div>
        <div>
          <dt className="text-faint">Last retrieval attempt</dt>
          <dd className="mt-1 text-ink">{formatDateTime(status.last_attempted_retrieval_at)}</dd>
        </div>
        <div>
          <dt className="text-faint">Last successful retrieval</dt>
          <dd className="mt-1 text-ink">{formatDateTime(status.last_successful_retrieval_at)}</dd>
        </div>
        <div>
          <dt className="text-faint">Open validation issues</dt>
          <dd className="mt-1 text-ink">
            {issues
              ? `${formatCount(issues.failed)} failed · ${formatCount(issues.warning)} warnings`
              : "—"}
          </dd>
        </div>
      </dl>
      {counts ? (
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-4" aria-label="Stored records">
          {(
            [
              ["Companies", counts.companies],
              ["Filings", counts.filings],
              ["Raw SEC facts", counts.raw_facts],
              ["Normalized facts", counts.normalized_facts],
              ["Ticker map entries", counts.ticker_map_entries],
            ] as const
          ).map(([label, value]) => (
            <div key={label}>
              <dt className="text-faint">{label}</dt>
              <dd className="mt-1 tabular-nums text-ink">{formatCount(value)}</dd>
            </div>
          ))}
          {status.freshness ? (
            <div>
              <dt className="text-faint">Without financial data</dt>
              <dd className="mt-1 tabular-nums text-ink">
                {formatCount(status.freshness.companies_without_facts)}
              </dd>
            </div>
          ) : null}
          {status.freshness ? (
            <div>
              <dt className="text-faint">Stale companies</dt>
              <dd className="mt-1 text-ink">
                {formatCount(status.freshness.stale_companies)}
                <span className="text-xs text-muted"> (older than {status.freshness.max_age_days} days)</span>
              </dd>
            </div>
          ) : null}
        </dl>
      ) : null}
      {prices ? (
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-4" aria-label="Stored prices">
          <div>
            <dt className="text-faint">Securities</dt>
            <dd className="mt-1 tabular-nums text-ink">{formatCount(prices.securities)}</dd>
          </div>
          <div>
            <dt className="text-faint">Daily prices</dt>
            <dd className="mt-1 tabular-nums text-ink">{formatCount(prices.prices)}</dd>
          </div>
          <div>
            <dt className="text-faint">Rows with warnings</dt>
            <dd className="mt-1 tabular-nums text-ink">{formatCount(prices.warning_rows)}</dd>
          </div>
          <div>
            <dt className="text-faint">Date range</dt>
            <dd className="mt-1 text-ink">
              {prices.first_date ? `${formatDate(prices.first_date)} to ${formatDate(prices.last_date)}` : "—"}
            </dd>
          </div>
        </dl>
      ) : null}
      {rates ? (
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3 lg:grid-cols-4" aria-label="Stored rates">
          <div>
            <dt className="text-faint">Series</dt>
            <dd className="mt-1 text-ink">{rates.series.length > 0 ? rates.series.join(", ") : "—"}</dd>
          </div>
          <div>
            <dt className="text-faint">Observations</dt>
            <dd className="mt-1 tabular-nums text-ink">{formatCount(rates.observations)}</dd>
          </div>
          <div>
            <dt className="text-faint">Rows with warnings</dt>
            <dd className="mt-1 tabular-nums text-ink">{formatCount(rates.warning_rows)}</dd>
          </div>
          <div>
            <dt className="text-faint">Date range</dt>
            <dd className="mt-1 text-ink">
              {rates.first_date ? `${formatDate(rates.first_date)} to ${formatDate(rates.last_date)}` : "—"}
            </dd>
          </div>
        </dl>
      ) : null}
      {status.freshness?.latest_period_end ? (
        <p className="text-sm text-muted">
          Latest reported period end: {formatDate(status.freshness.latest_period_end)}
        </p>
      ) : null}
      {status.recent_errors.length > 0 ? (
        <section aria-label="Recent errors" className="rounded-sm border border-fail/30 bg-fail/5 px-4 py-3 text-sm">
          <h4 className="font-medium text-fail">Recent errors</h4>
          <ul className="mt-1 space-y-1 text-muted">
            {status.recent_errors.map((error) => (
              <li key={error.run_id}>
                Run {error.run_id} ({error.status}, {formatDateTime(error.completed_at)}):{" "}
                {error.error_summary}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function SourceEntry({ source }: { source: DataSource }) {
  const ingestion = ingestionLabel(source.status);
  const config = source.configuration;
  const documentation = stringValue(config, "documentation_url");
  const attribution = stringValue(config, "attribution");
  const license = stringValue(config, "license_summary");
  const userProvided = config["user_provided"] === true;
  const synthetic = config["synthetic"] === true;
  return (
    <article aria-label={source.source_name} className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold text-ink">{source.source_name}</h3>
          <p className="text-sm text-muted">
            {source.provider}
            {userProvided ? (
              <span className="ml-2 inline-flex items-center rounded-sm border border-warn/40 px-1.5 py-0.5 text-xs text-warn">
                User-provided, not verified
              </span>
            ) : null}
            {synthetic ? (
              <span className="ml-2 inline-flex items-center rounded-sm border border-warn/40 px-1.5 py-0.5 text-xs text-warn">
                Synthetic, not market data
              </span>
            ) : null}
          </p>
        </div>
        <code className="font-mono text-xs text-faint">{source.code}</code>
      </div>

      <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-faint">Ingestion</dt>
          <dd className="mt-1"><StatusIndicator tone={ingestion.tone} label={ingestion.label} /></dd>
        </div>
        <div>
          <dt className="text-faint">Configuration</dt>
          <dd className="mt-1">
            <StatusIndicator
              tone={source.status.configuration === "complete" ? "ok" : "warn"}
              label={source.status.configuration === "complete" ? "Complete" : "Incomplete"}
            />
          </dd>
        </div>
        <div>
          <dt className="text-faint">Data available</dt>
          <dd className="mt-1">
            <StatusIndicator
              tone={source.status.data_available ? "ok" : "planned"}
              label={source.status.data_available ? "Yes" : "No data ingested"}
            />
          </dd>
        </div>
        <div>
          <dt className="text-faint">Last successful run</dt>
          <dd className="mt-1 text-ink">{formatDateTime(source.status.last_successful_run_at)}</dd>
        </div>
      </dl>

      <Collection status={source.status} />

      {source.status.configuration_messages.length > 0 ? (
        <ul className="space-y-1 rounded-sm border border-warn/30 bg-warn/5 px-4 py-3 text-sm text-muted">
          {source.status.configuration_messages.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}

      <div className="space-y-1 text-sm text-muted">
        {license ? <p>{license}</p> : null}
        {attribution ? <p>Attribution: {attribution}</p> : null}
        {documentation ? (
          <a
            href={documentation}
            target="_blank"
            rel="noreferrer"
            className="inline-block rounded-sm text-ok-soft underline-offset-4 hover:underline"
          >
            Provider documentation
          </a>
        ) : null}
      </div>
    </article>
  );
}

export function DataSourcesPanel() {
  const query = useDataSources();
  return (
    <Panel
      title="Registered sources"
      description="Sources FinSight is set up to collect from. Registration is not the same as having data."
    >
      {query.isPending ? <LoadingRows label="Loading data sources" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.items.length === 0 ? (
        <EmptyNotice title="No data sources registered">
          Run the database migrations to register the SEC EDGAR and price sources.
        </EmptyNotice>
      ) : null}
      {query.data && query.data.items.length > 0 ? (
        <div className="divide-y divide-line [&>*]:py-5 [&>*:first-child]:pt-0 [&>*:last-child]:pb-0">
          {query.data.items.map((source) => (
            <SourceEntry key={source.code} source={source} />
          ))}
        </div>
      ) : null}
    </Panel>
  );
}
