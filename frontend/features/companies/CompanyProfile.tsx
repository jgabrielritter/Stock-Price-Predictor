"use client";

import Link from "next/link";

import { Panel } from "@/components/ui/Panel";
import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { ApiError, type CompanyProfile as Profile } from "@/lib/api/client";
import { useCompany } from "@/lib/api/queries";
import { formatCount, formatDate, formatDateTime } from "@/lib/format";

import { CompanyRatios } from "../analytics/CompanyRatios";
import { FinancialStatements } from "../analytics/FinancialStatements";
import { DataQualityPanel } from "./DataQualityPanel";
import { FactsExplorer } from "./FactsExplorer";
import { FilingsTable } from "./FilingsTable";
import { STATEMENT_LABELS, ingestionStatus } from "./labels";

function Overview({ company }: { company: Profile }) {
  const status = ingestionStatus(company.last_ingestion_status);
  const rows: [string, string][] = [
    ["CIK", company.cik],
    ["Tickers", company.tickers.join(", ") || "None listed"],
    ["Exchanges", company.exchanges.filter(Boolean).join(", ") || "None listed"],
    ["Industry (SIC)", company.sic_code ? `${company.sic_code} ${company.sic_description ?? ""}` : "Not reported"],
    ["Fiscal year end (MMDD)", company.fiscal_year_end ?? "Not reported"],
    ["Entity type", company.entity_type ?? "Not reported"],
    ["State of incorporation", company.state_of_incorporation ?? "Not reported"],
    ["Latest filing", formatDate(company.latest_filing_date)],
    ["Latest period end", formatDate(company.latest_period_end)],
  ];
  return (
    <Panel
      title="Profile"
      description="Identification as reported in SEC submissions."
      actions={
        <a
          href={company.sec_company_url}
          target="_blank"
          rel="noreferrer"
          className="rounded-sm text-sm text-ok-soft underline-offset-4 hover:underline"
        >
          View on SEC EDGAR
        </a>
      }
    >
      <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt className="text-faint">{label}</dt>
            <dd className="mt-1 text-ink">{value}</dd>
          </div>
        ))}
        <div>
          <dt className="text-faint">Last ingestion</dt>
          <dd className="mt-1">
            <StatusIndicator tone={status.tone} label={status.label} />
          </dd>
        </div>
        <div>
          <dt className="text-faint">Facts retrieved</dt>
          <dd className="mt-1 text-ink">{formatDateTime(company.freshness.facts_retrieved_at)}</dd>
        </div>
        <div>
          <dt className="text-faint">Freshness</dt>
          <dd className="mt-1">
            {company.freshness.facts_retrieved_at === null ? (
              <StatusIndicator tone="planned" label="No financial data retrieved" />
            ) : company.freshness.is_stale ? (
              <StatusIndicator tone="warn" label="Stale: refresh recommended" />
            ) : (
              <StatusIndicator tone="ok" label="Current" />
            )}
          </dd>
        </div>
      </dl>
    </Panel>
  );
}

function Availability({ company }: { company: Profile }) {
  return (
    <Panel
      title="Financial data availability"
      description="Standardized metrics found in this company's XBRL facts, by statement. Missing metrics were not reported under a mapped concept."
    >
      <div className="grid gap-4 md:grid-cols-3">
        {company.statements.map((statement) => (
          <section
            key={statement.statement}
            aria-label={STATEMENT_LABELS[statement.statement]}
            className="rounded-sm border border-line px-4 py-3"
          >
            <h3 className="text-sm font-semibold text-ink">{STATEMENT_LABELS[statement.statement]}</h3>
            <p className="mt-1 text-sm text-muted">
              {statement.metrics_available.length} of {statement.metrics_total} metrics ·{" "}
              {formatCount(statement.observation_count)} observations
            </p>
            <p className="mt-1 text-xs text-faint">
              Latest period end: {formatDate(statement.latest_period_end)}
            </p>
            {statement.metrics_missing.length > 0 ? (
              <p className="mt-2 text-xs text-muted">
                Missing: {statement.metrics_missing.join(", ").replaceAll("_", " ")}
              </p>
            ) : null}
          </section>
        ))}
      </div>
    </Panel>
  );
}

function Identifiers({ company }: { company: Profile }) {
  return (
    <Panel
      title="Identifier history"
      description="Tickers and names seen in SEC sources. Former names and retired tickers are kept."
    >
      <div className="overflow-x-auto">
        <table className="w-full min-w-[40rem] text-left text-sm">
          <caption className="sr-only">Identifier history</caption>
          <thead>
            <tr className="border-b border-line text-faint">
              <th scope="col" className="py-2 pr-4 font-medium">Type</th>
              <th scope="col" className="py-2 pr-4 font-medium">Value</th>
              <th scope="col" className="py-2 pr-4 font-medium">Source</th>
              <th scope="col" className="py-2 pr-4 font-medium">Valid</th>
              <th scope="col" className="py-2 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {company.identifiers.map((identifier) => (
              <tr
                key={`${identifier.identifier_type}-${identifier.value}-${identifier.source}`}
                className="border-b border-line last:border-b-0"
              >
                <td className="py-2 pr-4 text-muted">{identifier.identifier_type}</td>
                <td className="py-2 pr-4 text-ink">
                  {identifier.value}
                  {identifier.exchange ? <span className="text-faint"> ({identifier.exchange})</span> : null}
                </td>
                <td className="py-2 pr-4 font-mono text-xs text-muted">{identifier.source}</td>
                <td className="py-2 pr-4 text-muted">
                  {identifier.valid_from || identifier.valid_to
                    ? `${formatDate(identifier.valid_from)} to ${formatDate(identifier.valid_to)}`
                    : "—"}
                </td>
                <td className="py-2">
                  <StatusIndicator
                    tone={identifier.is_current ? "ok" : "planned"}
                    label={identifier.is_current ? "Current" : "Former"}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export function CompanyProfile({ cik }: { cik: string }) {
  const query = useCompany(cik);

  if (query.isPending) return <LoadingRows label="Loading company" rows={6} />;
  if (query.isError) {
    const notFound = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="space-y-4">
        <header className="border-b border-line pb-6">
          <h1 className="text-2xl font-semibold tracking-tight text-ink">
            {notFound ? "Company not registered" : "Company"}
          </h1>
        </header>
        <ErrorNotice error={query.error} onRetry={notFound ? undefined : () => void query.refetch()} />
        <Link href="/companies" className="text-sm text-ok-soft underline-offset-4 hover:underline">
          Back to the company directory
        </Link>
      </div>
    );
  }

  const company = query.data;
  return (
    <div className="space-y-8">
      <header className="border-b border-line pb-6">
        <Link href="/companies" className="text-sm text-muted underline-offset-4 hover:underline">
          Companies
        </Link>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-ink">{company.name}</h1>
          <Link
            href={`/comparisons?ciks=${company.cik}`}
            className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
          >
            Compare with other companies
          </Link>
        </div>
        <p className="mt-2 text-muted">
          CIK {company.cik}
          {company.tickers.length > 0 ? ` · ${company.tickers.join(", ")}` : ""} · Source: U.S.
          Securities and Exchange Commission, EDGAR
        </p>
      </header>
      <Overview company={company} />
      <Availability company={company} />
      <FinancialStatements cik={company.cik} />
      <CompanyRatios cik={company.cik} />
      <FactsExplorer cik={company.cik} />
      <FilingsTable cik={company.cik} />
      <DataQualityPanel cik={company.cik} />
      <Identifiers company={company} />
    </div>
  );
}
