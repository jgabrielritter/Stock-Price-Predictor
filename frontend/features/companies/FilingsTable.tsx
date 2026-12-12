"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { useFilings } from "@/lib/api/queries";
import { formatCount, formatDate } from "@/lib/format";

import { Pagination } from "./Pagination";

const PAGE_SIZE = 25;
const FORMS = ["10-K", "10-Q", "10-K/A", "10-Q/A", "8-K", "20-F", "40-F"];

export function FilingsTable({ cik }: { cik: string }) {
  const [page, setPage] = useState(1);
  const [form, setForm] = useState("");
  const query = useFilings(cik, page, PAGE_SIZE, form || undefined);
  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.total / PAGE_SIZE)) : 1;

  return (
    <Panel
      title="Filings"
      description="Filings listed in SEC submissions, newest first, with the number of XBRL facts each one supplied."
      actions={
        <div>
          <label htmlFor="filings-form" className="sr-only">Form type</label>
          <select
            id="filings-form"
            value={form}
            onChange={(event) => {
              setForm(event.target.value);
              setPage(1);
            }}
            className="rounded-sm border border-line-strong bg-canvas px-3 py-1.5 text-sm text-ink"
          >
            <option value="">All forms</option>
            {FORMS.map((value) => (
              <option key={value} value={value}>{value}</option>
            ))}
          </select>
        </div>
      }
    >
      {query.isPending ? <LoadingRows label="Loading filings" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.total === 0 ? (
        <EmptyNotice title={form ? `No ${form} filings` : "No filings recorded"}>
          {form ? "Choose another form type." : "Filings appear after the company's SEC metadata is ingested."}
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total > 0 ? (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[44rem] text-left text-sm">
              <caption className="sr-only">Filings</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Form</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Accession number</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Filed</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Report date</th>
                  <th scope="col" className="py-2 text-right font-medium">XBRL facts</th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((filing) => (
                  <tr key={filing.id} className="border-b border-line last:border-b-0">
                    <td className="py-2 pr-4 text-ink">
                      {filing.form}
                      {filing.is_amendment ? <span className="text-warn"> · amendment</span> : null}
                    </td>
                    <td className="py-2 pr-4">
                      <a
                        href={filing.archive_url}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-sm font-mono text-xs text-ok-soft underline-offset-4 hover:underline"
                      >
                        {filing.accession_number}
                      </a>
                      {filing.record_source === "companyfacts" ? (
                        <span className="ml-2 text-xs text-faint">(known from XBRL facts only)</span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-4 text-muted">{formatDate(filing.filing_date)}</td>
                    <td className="py-2 pr-4 text-muted">{formatDate(filing.report_date)}</td>
                    <td className="py-2 text-right">{formatCount(filing.raw_fact_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={page} totalPages={totalPages} onChange={setPage} />
        </>
      ) : null}
    </Panel>
  );
}
