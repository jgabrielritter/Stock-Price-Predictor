"use client";

import Link from "next/link";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { useCompanies } from "@/lib/api/queries";
import { formatCount, formatDate } from "@/lib/format";

import { ingestionStatus } from "./labels";

const SHOWN = 6;

/**
 * The overview's company list: only companies actually ingested into this instance's database,
 * most recently ingested first. With none ingested it says so; it never shows sample companies.
 */
export function IngestedCompanies() {
  const query = useCompanies({ sort: "last_ingested", page: 1, pageSize: SHOWN });
  const total = query.data?.total ?? 0;

  return (
    <Panel
      title="Ingested companies"
      description="Companies whose SEC filings and financial facts are in this instance's database, most recently ingested first."
      actions={
        total > 0 ? (
          <Link href="/companies" className="rounded-sm text-sm text-ok-soft underline-offset-4 hover:underline">
            All {formatCount(total)} companies
          </Link>
        ) : undefined
      }
    >
      {query.isPending ? <LoadingRows label="Loading companies" rows={3} /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && total === 0 ? (
        <EmptyNotice title="No companies ingested yet">
          Statements, ratios and comparisons appear here once SEC data has been ingested. See the
          Data sources page for how ingestion is configured.
        </EmptyNotice>
      ) : null}
      {query.data && total > 0 ? (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {query.data.items.map((company) => {
            const status = ingestionStatus(company.last_ingestion_status);
            return (
              <li key={company.cik} className="rounded-sm border border-line px-4 py-3">
                <Link
                  href={`/companies/${company.cik}`}
                  className="font-medium text-ink underline-offset-4 hover:underline"
                >
                  {company.name}
                </Link>
                <p className="mt-1 text-sm text-muted">
                  CIK {company.cik}
                  {company.tickers.length > 0 ? ` · ${company.tickers.join(", ")}` : ""}
                </p>
                <p className="mt-1 text-xs text-faint">
                  {formatCount(company.normalized_fact_count)} normalized facts · latest period end{" "}
                  {formatDate(company.latest_period_end)}
                </p>
                <div className="mt-2">
                  <StatusIndicator tone={status.tone} label={status.label} />
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
    </Panel>
  );
}
