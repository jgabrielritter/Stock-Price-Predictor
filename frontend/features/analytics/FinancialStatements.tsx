"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import type { AnalyticsView, PeriodOut, StatementCell, StatementKey, StatementTable } from "@/lib/api/client";
import { useStatement } from "@/lib/api/queries";
import { formatDate, formatExact } from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import { SourcePanel } from "../companies/FactSource";
import { STATEMENT_LABELS, derivationLabel } from "../companies/labels";
import { STATEMENT_KEYS, VIEW_LABELS, cellStatusLabel, formatStatementValue } from "./labels";
import { Segmented, ViewToggle } from "./ViewToggle";

type Selection = { title: string; description: string; factIds: number[] };

/** Newest period first, so the latest figures are visible without scrolling. */
function newestFirst<T>(items: readonly T[]): { item: T; index: number }[] {
  return items.map((item, index) => ({ item, index })).reverse();
}

function CellContent({
  cell,
  row,
  period,
  currency,
  onSelect,
}: {
  cell: StatementCell;
  row: StatementTable["rows"][number];
  period: PeriodOut;
  currency: string | null;
  onSelect: (selection: Selection) => void;
}) {
  const status = cellStatusLabel(cell.status);
  if (status) return <span className="text-xs text-faint">{status}</span>;
  const name = row.line_item.display_name;
  return (
    <span className="inline-flex items-center justify-end gap-1">
      <button
        type="button"
        title={`${formatExact(cell.value)} · ${derivationLabel(cell.derivation ?? "reported")}`}
        onClick={() =>
          onSelect({
            title: `Source: ${name}, ${period.label}`,
            description:
              cell.fact_ids.length > 1
                ? `${derivationLabel(cell.derivation ?? "")}. Each quarterly value is listed with its SEC source.`
                : derivationLabel(cell.derivation ?? "reported"),
            factIds: cell.fact_ids,
          })
        }
        className="rounded-sm px-1 tabular-nums text-ink underline decoration-line-strong decoration-dotted underline-offset-4 hover:decoration-ink"
      >
        {formatStatementValue(cell.value, row.line_item.unit_kind, currency)}
        <span className="sr-only">
          {" "}
          Source of {name} {period.label}
        </span>
      </button>
      {cell.is_restated ? (
        <span className="text-xs text-warn" title="Restated in a later filing">
          R <span className="sr-only">restated</span>
        </span>
      ) : null}
      {cell.has_warning ? (
        <span className="text-xs text-warn" title="A validation check raised a warning">
          ! <span className="sr-only">validation warning</span>
        </span>
      ) : null}
    </span>
  );
}

function StatementGrid({
  table,
  onSelect,
}: {
  table: StatementTable;
  onSelect: (selection: Selection) => void;
}) {
  const periods = newestFirst(table.periods);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[40rem] text-sm">
        <caption className="sr-only">
          {STATEMENT_LABELS[table.statement]}, {VIEW_LABELS[table.view].toLowerCase()}
        </caption>
        <thead>
          <tr className="border-b border-line text-faint">
            <th scope="col" className="sticky left-0 bg-panel py-2 pr-4 text-left font-medium">
              Line item
            </th>
            {periods.map(({ item: period }) => (
              <th key={period.label} scope="col" className="py-2 pl-4 text-right font-medium whitespace-nowrap">
                <span className="block text-muted">{period.label}</span>
                <span className="block text-xs font-normal text-faint">{formatDate(period.period_end)}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row) => (
            <tr key={row.line_item.metric} className="border-b border-line last:border-b-0">
              <th
                scope="row"
                title={row.line_item.description}
                className="sticky left-0 bg-panel py-2 pr-4 text-left font-normal text-ink whitespace-nowrap"
              >
                {row.line_item.display_name}
              </th>
              {periods.map(({ item: period, index }) => {
                const cell = row.cells[index];
                return (
                  <td key={period.label} className="py-2 pl-4 text-right whitespace-nowrap">
                    {cell ? (
                      <CellContent
                        cell={cell}
                        row={row}
                        period={period}
                        currency={table.currency}
                        onSelect={onSelect}
                      />
                    ) : null}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function FinancialStatements({ cik }: { cik: string }) {
  const [statement, setStatement] = useState<StatementKey>("income_statement");
  const [view, setView] = useState<AnalyticsView>("annual");
  const [selected, setSelected] = useState<Selection | null>(null);
  const query = useStatement(cik, statement, view);

  return (
    <Panel
      title="Financial statements"
      description="Standardized statements built from normalized SEC facts. Values are shown in the reporting currency and never filled in; select a value to see the SEC facts and filings behind it."
      actions={<ExportMenu params={{ type: "company_summary", cik, view, periods: 5 }} label="Export company summary" />}
    >
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Segmented
          legend="Statement"
          name="statement"
          options={STATEMENT_KEYS}
          labels={STATEMENT_LABELS}
          value={statement}
          onChange={(next) => {
            setStatement(next);
            setSelected(null);
          }}
        />
        <ViewToggle
          name="statement-view"
          value={view}
          onChange={(next) => {
            setView(next);
            setSelected(null);
          }}
        />
      </div>

      {query.isPending ? <LoadingRows label="Loading statement" rows={6} /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data && query.data.periods.length === 0 ? (
        <EmptyNotice title="No periods to show">
          No {VIEW_LABELS[view].toLowerCase()} values have been normalized for this statement.
          {view === "ttm" ? " Trailing twelve months needs four consecutive quarters." : ""}
        </EmptyNotice>
      ) : null}
      {query.data && query.data.periods.length > 0 ? (
        <>
          <StatementGrid table={query.data} onSelect={setSelected} />
          {selected ? (
            <SourcePanel
              cik={cik}
              title={selected.title}
              description={selected.description}
              factIds={selected.factIds}
              onClose={() => setSelected(null)}
            />
          ) : null}
          <div className="mt-3 space-y-1 text-xs text-faint">
            <p>R marks a value restated in a later filing; ! marks a value with a validation warning.</p>
            {query.data.notes.map((note) => (
              <p key={note}>{note}</p>
            ))}
          </div>
        </>
      ) : null}
    </Panel>
  );
}
