"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { FactFilters, NormalizedFact } from "@/lib/api/client";
import { useFacts } from "@/lib/api/queries";
import { formatExact, formatFactValue } from "@/lib/format";

import { SourcePanel } from "./FactSource";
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
            <SourcePanel
              cik={cik}
              title={`Source: ${selected.metric_display_name}, ${fiscalLabel(selected)}`}
              factIds={[selected.id]}
              onClose={() => setSelected(null)}
            />
          ) : null}
          <p className="mt-3 text-xs text-faint">Normalization version {query.data.normalization_version}</p>
        </>
      ) : null}
    </Panel>
  );
}
