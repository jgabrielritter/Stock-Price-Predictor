"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { FactFilters, NormalizedFact } from "@/lib/api/client";
import { useFactLineage, useFacts } from "@/lib/api/queries";
import { formatDate, formatExact, formatFactValue } from "@/lib/format";

import { Pagination } from "./Pagination";
import {
  FREQUENCY_LABELS,
  STATEMENT_LABELS,
  derivationLabel,
  fiscalLabel,
  observationStatus,
  periodLabel,
} from "./labels";

const PAGE_SIZE = 50;
const SELECT = "mt-1 rounded-sm border border-line-strong bg-canvas px-3 py-1.5 text-sm text-ink";

type Filters = Omit<FactFilters, "page" | "pageSize">;

function FactLineagePanel({ cik, fact, onClose }: { cik: string; fact: NormalizedFact; onClose: () => void }) {
  const query = useFactLineage(cik, fact.id);
  return (
    <section
      aria-label="Source of the selected value"
      className="mt-4 rounded-sm border border-line-strong bg-raised/40 px-4 py-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ink">
            Source: {fact.metric_display_name}, {fiscalLabel(fact)}
          </h3>
          <p className="mt-1 text-sm text-muted">
            {formatFactValue(fact.value, fact.unit)} · {derivationLabel(fact.derivation)}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
        >
          Close source
        </button>
      </div>
      {query.isPending ? <LoadingRows label="Loading source facts" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data ? (
        <div className="mt-3 space-y-3 text-sm">
          <p className="text-muted">{query.data.selection_policy}</p>
          {typeof query.data.derivation_details.formula === "string" ? (
            <p className="text-muted">
              Formula: <code className="font-mono text-xs">{query.data.derivation_details.formula}</code>
            </p>
          ) : null}
          {fact.is_restated ? (
            <p className="text-warn">
              Restated. First reported as {formatExact(query.data.first_reported_value)} in{" "}
              {query.data.first_reported_accession ?? "an earlier filing"}.
            </p>
          ) : null}
          {fact.validation_messages.length > 0 ? (
            <ul className="space-y-1 text-muted">
              {fact.validation_messages.map((message) => (
                <li key={message.code}>
                  <code className="font-mono text-xs">{message.code}</code>: {message.message}
                </li>
              ))}
            </ul>
          ) : null}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[52rem] text-left text-sm">
              <caption className="sr-only">Original SEC facts</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Role</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Concept</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Value as published</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Period</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Filing</th>
                  <th scope="col" className="py-2 font-medium">Filed</th>
                </tr>
              </thead>
              <tbody>
                {query.data.lineage.map((entry) => (
                  <tr key={`${entry.role}-${entry.raw_fact.id}`} className="border-b border-line last:border-b-0">
                    <td className="py-2 pr-4 text-muted">{entry.role}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-ink">
                      {entry.raw_fact.taxonomy}:{entry.raw_fact.concept}
                    </td>
                    <td className="py-2 pr-4 text-right">
                      {formatExact(entry.raw_fact.value)} {entry.raw_fact.unit}
                    </td>
                    <td className="py-2 pr-4 text-muted">{periodLabel(entry.raw_fact)}</td>
                    <td className="py-2 pr-4">
                      <a
                        href={entry.filing.archive_url}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-sm text-ok-soft underline-offset-4 hover:underline"
                      >
                        {entry.filing.form} {entry.filing.accession_number}
                      </a>
                    </td>
                    <td className="py-2 text-muted">{formatDate(entry.raw_fact.filed_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-faint">{query.data.attribution}</p>
        </div>
      ) : null}
    </section>
  );
}

export function FactsExplorer({ cik }: { cik: string }) {
  const [filters, setFilters] = useState<Filters>({});
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<NormalizedFact | null>(null);
  const query = useFacts(cik, { ...filters, page, pageSize: PAGE_SIZE });
  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.total / PAGE_SIZE)) : 1;
  const filtered = Object.values(filters).some((value) => value !== undefined);

  function update(next: Filters) {
    setFilters((current) => ({ ...current, ...next }));
    setPage(1);
    setSelected(null);
  }

  return (
    <Panel
      title="Normalized financial facts"
      description="Standardized values from SEC XBRL facts, unrounded, in their reported unit and currency. Select a value to see the SEC facts and filings behind it."
    >
      <div className="mb-4 flex flex-wrap gap-3">
        <div>
          <label htmlFor="facts-statement" className="block text-sm text-faint">Statement</label>
          <select
            id="facts-statement"
            className={SELECT}
            value={filters.statement ?? ""}
            onChange={(event) =>
              update({ statement: (event.target.value || undefined) as Filters["statement"] })
            }
          >
            <option value="">All statements</option>
            {Object.entries(STATEMENT_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="facts-frequency" className="block text-sm text-faint">Frequency</label>
          <select
            id="facts-frequency"
            className={SELECT}
            value={filters.frequency ?? ""}
            onChange={(event) =>
              update({ frequency: (event.target.value || undefined) as Filters["frequency"] })
            }
          >
            <option value="">All frequencies</option>
            {Object.entries(FREQUENCY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="facts-year" className="block text-sm text-faint">Fiscal year</label>
          <input
            id="facts-year"
            type="number"
            inputMode="numeric"
            min={1900}
            max={2200}
            className={`${SELECT} w-28`}
            value={filters.fiscalYear ?? ""}
            onChange={(event) => {
              const year = Number.parseInt(event.target.value, 10);
              update({ fiscalYear: year >= 1900 && year <= 2200 ? year : undefined });
            }}
          />
        </div>
      </div>

      {query.isPending ? <LoadingRows label="Loading financial facts" rows={6} /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.total === 0 ? (
        <EmptyNotice title={filtered ? "No facts match these filters" : "No normalized facts"}>
          {filtered
            ? "Clear or change the filters to see other periods and statements."
            : "No financial facts have been normalized for this company. It may file no XBRL data, or its facts have not been retrieved yet; see data quality below."}
        </EmptyNotice>
      ) : null}
      {query.data && query.data.total > 0 ? (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[56rem] text-left text-sm">
              <caption className="sr-only">Normalized financial facts</caption>
              <thead>
                <tr className="border-b border-line text-faint">
                  <th scope="col" className="py-2 pr-4 font-medium">Metric</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Fiscal period</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Dates</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Value</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Basis</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                  <th scope="col" className="py-2 font-medium"><span className="sr-only">Source</span></th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((fact) => {
                  const status = observationStatus(fact.validation_status);
                  return (
                    <tr key={fact.id} className="border-b border-line last:border-b-0">
                      <td className="py-2 pr-4 text-ink">{fact.metric_display_name}</td>
                      <td className="py-2 pr-4 text-muted">{fiscalLabel(fact)}</td>
                      <td className="py-2 pr-4 text-muted">{periodLabel(fact)}</td>
                      <td className="py-2 pr-4 text-right tabular-nums" title={formatExact(fact.value)}>
                        {formatFactValue(fact.value, fact.unit)}
                      </td>
                      <td className="py-2 pr-4 text-muted">
                        {derivationLabel(fact.derivation)}
                        {fact.is_restated ? <span className="text-warn"> · restated</span> : null}
                      </td>
                      <td className="py-2 pr-4">
                        <StatusIndicator tone={status.tone} label={status.label} />
                      </td>
                      <td className="py-2">
                        <button
                          type="button"
                          onClick={() => setSelected(fact)}
                          aria-pressed={selected?.id === fact.id}
                          className="rounded-sm border border-line-strong px-2 py-1 text-xs text-ink hover:bg-raised"
                        >
                          Source{" "}
                          <span className="sr-only">
                            of {fact.metric_display_name} {fiscalLabel(fact)}
                          </span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination
            page={page}
            totalPages={totalPages}
            onChange={(next) => {
              setPage(next);
              setSelected(null);
            }}
          />
          {selected ? (
            <FactLineagePanel cik={cik} fact={selected} onClose={() => setSelected(null)} />
          ) : null}
          <p className="mt-3 text-xs text-faint">Normalization version {query.data.normalization_version}</p>
        </>
      ) : null}
    </Panel>
  );
}
