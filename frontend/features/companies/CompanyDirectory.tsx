"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { CompanySort } from "@/lib/api/client";
import { useCompanies } from "@/lib/api/queries";
import { formatCount, formatDate } from "@/lib/format";

import { Pagination } from "./Pagination";
import { ingestionStatus } from "./labels";

const PAGE_SIZE = 25;

const SORTS: { value: CompanySort; label: string }[] = [
  { value: "name", label: "Name" },
  { value: "cik", label: "CIK" },
  { value: "latest_filing_date", label: "Latest filing" },
  { value: "last_ingested", label: "Last ingested" },
];

export function CompanyDirectory() {
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<CompanySort>("name");
  const [page, setPage] = useState(1);
  const query = useCompanies({ q: search, sort, page, pageSize: PAGE_SIZE });
  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.total / PAGE_SIZE)) : 1;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearch(draft.trim());
    setPage(1);
  }

  return (
    <Panel
      title="Company directory"
      description="Companies whose SEC filings have been ingested. Only companies collected by an ingestion run appear here."
    >
      <form onSubmit={submit} className="mb-4 flex flex-wrap items-end gap-3" role="search">
        <div className="min-w-0 flex-1 basis-64">
          <label htmlFor="company-search" className="block text-sm text-faint">
            Name, ticker or CIK
          </label>
          <input
            id="company-search"
            type="search"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            maxLength={100}
            className="mt-1 w-full rounded-sm border border-line-strong bg-canvas px-3 py-1.5 text-sm text-ink"
          />
        </div>
        <button
          type="submit"
          className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
        >
          Search companies
        </button>
        <div>
          <label htmlFor="company-sort" className="block text-sm text-faint">
            Sort by
          </label>
          <select
            id="company-sort"
            value={sort}
            onChange={(event) => {
              setSort(event.target.value as CompanySort);
              setPage(1);
            }}
            className="mt-1 rounded-sm border border-line-strong bg-canvas px-3 py-1.5 text-sm text-ink"
          >
            {SORTS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </form>

      {query.isPending ? <LoadingRows label="Loading companies" rows={5} /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.total === 0 && search ? (
        <EmptyNotice title="No company matches this search">
          Nothing registered matches “{search}”. Only ingested companies are searchable; ingest a
          company by CIK or ticker with the SEC command-line tool first.
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total === 0 && !search ? (
        <EmptyNotice title="No companies ingested yet">
          Companies appear after an SEC ingestion run, for example{" "}
          <code className="font-mono text-xs">python -m app.cli sec ingest --cik 320193</code>.
          Ingestion needs <code className="font-mono text-xs">SEC_USER_AGENT</code> set to a
          contact address you control.
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total > 0 ? (
        <>
          <p className="mb-2 text-sm text-muted">
            {formatCount(query.data.total)} compan{query.data.total === 1 ? "y" : "ies"}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[48rem] text-left text-sm">
              <caption className="sr-only">Companies</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Company</th>
                  <th scope="col" className="py-2 pr-4 font-medium">CIK</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Tickers</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Latest filing</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Filings</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Normalized facts</th>
                  <th scope="col" className="py-2 font-medium">Last ingestion</th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((company) => {
                  const status = ingestionStatus(company.last_ingestion_status);
                  return (
                    <tr key={company.cik} className="border-b border-line last:border-b-0">
                      <td className="py-2 pr-4">
                        <Link
                          href={`/companies/${company.cik}`}
                          className="rounded-sm text-ink underline-offset-4 hover:underline"
                        >
                          {company.name}
                        </Link>
                      </td>
                      <td className="py-2 pr-4 font-mono text-xs text-muted">{company.cik}</td>
                      <td className="py-2 pr-4 text-muted">{company.tickers.join(", ") || "—"}</td>
                      <td className="py-2 pr-4 text-muted">{formatDate(company.latest_filing_date)}</td>
                      <td className="py-2 pr-4 text-right">{formatCount(company.filing_count)}</td>
                      <td className="py-2 pr-4 text-right">
                        {formatCount(company.normalized_fact_count)}
                      </td>
                      <td className="py-2">
                        <StatusIndicator tone={status.tone} label={status.label} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination page={page} totalPages={totalPages} onChange={setPage} />
        </>
      ) : null}
    </Panel>
  );
}
