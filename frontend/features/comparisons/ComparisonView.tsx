"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { AlignmentWarning, AnalyticsView, Comparison, ComparisonQuery } from "@/lib/api/client";
import { useCompanies, useCompany, useComparison } from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import {
  METRIC_CATEGORY_LABELS,
  METRIC_CATEGORY_ORDER,
  VIEWS,
  VIEW_LABELS,
  metricCellText,
  reasonText,
} from "../analytics/labels";
import { MetricExplainer } from "../analytics/MetricExplainer";
import { ViewToggle } from "../analytics/ViewToggle";

const MAX_COMPANIES = 6;
const QUARTERS = ["Q1", "Q2", "Q3", "Q4"] as const;
type Quarter = (typeof QUARTERS)[number];
const INPUT = "mt-1 rounded-sm border border-line-strong bg-base px-3 py-1.5 text-sm text-ink";

/** CIKs from the address bar: digits only, zero-padded to ten, unique, at most six. */
export function parseCikList(raw: string | null): string[] {
  if (!raw) return [];
  const ciks = raw
    .split(",")
    .map((part) => part.trim())
    .filter((part) => /^\d{1,10}$/.test(part))
    .map((part) => part.padStart(10, "0"));
  return [...new Set(ciks)].slice(0, MAX_COMPANIES);
}

type ComparisonState = {
  ciks: string[];
  view: AnalyticsView;
  fiscalYear?: number;
  quarter?: Quarter;
};

function readState(params: URLSearchParams): ComparisonState {
  const view = VIEWS.find((candidate) => candidate === params.get("view")) ?? "annual";
  const year = Number.parseInt(params.get("fy") ?? "", 10);
  const quarter = QUARTERS.find((candidate) => candidate === params.get("fp"));
  return {
    ciks: parseCikList(params.get("ciks")),
    view,
    fiscalYear: year >= 1900 && year <= 2200 ? year : undefined,
    quarter,
  };
}

function writeState(state: ComparisonState): string {
  const params = new URLSearchParams();
  if (state.ciks.length) params.set("ciks", state.ciks.join(","));
  if (state.view !== "annual") params.set("view", state.view);
  if (state.fiscalYear !== undefined) params.set("fy", String(state.fiscalYear));
  if (state.quarter && state.view !== "annual") params.set("fp", state.quarter);
  const query = params.toString();
  return query ? `?${query.replaceAll("%2C", ",")}` : "";
}

/** The comparison request, or null when the chosen period is incomplete. */
function toQuery(state: ComparisonState): ComparisonQuery {
  if (state.fiscalYear === undefined) return { ciks: state.ciks, view: state.view };
  if (state.view === "annual") return { ciks: state.ciks, view: state.view, fiscalYear: state.fiscalYear, fiscalPeriod: "FY" };
  return {
    ciks: state.ciks,
    view: state.view,
    fiscalYear: state.fiscalYear,
    fiscalPeriod: state.quarter ?? "Q4",
  };
}

function SelectedCompany({ cik, onRemove }: { cik: string; onRemove: () => void }) {
  const query = useCompany(cik);
  const name = query.data?.name ?? (query.isError ? "Not registered" : "Loading");
  return (
    <li className="inline-flex items-center gap-2 rounded-sm border border-line-strong py-1 pr-1 pl-3 text-sm">
      <span className="text-ink">{name}</span>
      <span className="text-xs text-faint">{cik}</span>
      <button
        type="button"
        onClick={onRemove}
        className="rounded-sm px-2 py-0.5 text-muted hover:bg-raised hover:text-ink"
      >
        <span aria-hidden>×</span>
        <span className="sr-only">Remove {name}</span>
      </button>
    </li>
  );
}

function CompanyPicker({
  selected,
  onAdd,
  onRemove,
}: {
  selected: string[];
  onAdd: (cik: string) => void;
  onRemove: (cik: string) => void;
}) {
  const [search, setSearch] = useState("");
  const query = useCompanies({ q: search.trim() || undefined, sort: "name", page: 1, pageSize: 8 });
  const full = selected.length >= MAX_COMPANIES;
  const options = (query.data?.items ?? []).filter((company) => !selected.includes(company.cik));

  return (
    <div className="space-y-4">
      {selected.length > 0 ? (
        <ul aria-label="Selected companies" className="flex flex-wrap gap-2">
          {selected.map((cik) => (
            <SelectedCompany key={cik} cik={cik} onRemove={() => onRemove(cik)} />
          ))}
        </ul>
      ) : null}
      <div>
        <label htmlFor="compare-search" className="block text-sm text-faint">
          Add a company (name, ticker or CIK)
        </label>
        <input
          id="compare-search"
          type="search"
          value={search}
          disabled={full}
          onChange={(event) => setSearch(event.target.value)}
          className={`${INPUT} w-full max-w-md disabled:opacity-60`}
        />
        {full ? <p className="mt-1 text-xs text-faint">Up to six companies can be compared.</p> : null}
      </div>
      {!full ? (
        query.isError ? (
          <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />
        ) : query.data && query.data.total === 0 && !search.trim() ? (
          <EmptyNotice title="No companies ingested yet">
            Comparisons use ingested SEC data only. Ingest companies first; see the Data sources
            page.
          </EmptyNotice>
        ) : (
          <ul aria-label="Companies to add" className="flex flex-wrap gap-2">
            {options.map((company) => (
              <li key={company.cik}>
                <button
                  type="button"
                  onClick={() => {
                    onAdd(company.cik);
                    setSearch("");
                  }}
                  className="rounded-sm border border-line px-3 py-1 text-sm text-muted hover:border-line-strong hover:text-ink"
                >
                  <span aria-hidden>+</span> <span className="sr-only">Add</span> {company.name}
                  {company.tickers[0] ? <span className="text-faint"> {company.tickers[0]}</span> : null}
                </button>
              </li>
            ))}
            {query.data && options.length === 0 && search.trim() ? (
              <li className="text-sm text-muted">No other registered company matches “{search.trim()}”.</li>
            ) : null}
          </ul>
        )
      ) : null}
    </div>
  );
}

const WARNING_TITLES: Record<AlignmentWarning["code"], string> = {
  fiscal_year_ends_differ: "Fiscal years end in different months",
  period_ends_differ: "Period end dates differ",
  currencies_differ: "Reporting currencies differ",
  period_missing: "Period missing for some companies",
  no_common_period: "No common period",
};

function AlignmentWarnings({ comparison }: { comparison: Comparison }) {
  const names = new Map(comparison.companies.map((company) => [company.cik, company.name]));
  if (comparison.alignment_warnings.length === 0) {
    return (
      <div aria-label="Alignment" role="region" className="rounded-sm border border-line px-4 py-3">
        <StatusIndicator tone="ok" label="No alignment warnings" />
        <p className="mt-1 text-sm text-muted">
          Every company reports {comparison.fiscal_period === "FY" ? "this fiscal year" : "this fiscal quarter"},
          in the same currency, with fiscal years ending within a month of each other.
        </p>
      </div>
    );
  }
  return (
    <div aria-label="Alignment warnings" role="region" className="rounded-sm border border-warn/50 px-4 py-3">
      <ul className="space-y-3">
        {comparison.alignment_warnings.map((warning) => (
          <li key={warning.code}>
            <StatusIndicator tone="warn" label={WARNING_TITLES[warning.code]} />
            <p className="mt-1 text-sm text-muted">{warning.message}</p>
            <p className="mt-0.5 text-xs text-faint">
              {warning.ciks.map((cik) => names.get(cik) ?? cik).join(", ")}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ComparisonTable({ comparison }: { comparison: Comparison }) {
  const groups = METRIC_CATEGORY_ORDER.map(
    (category) => [category, comparison.metrics.filter((metric) => metric.category === category)] as const,
  ).filter(([, metrics]) => metrics.length > 0);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm">
        <caption className="sr-only">
          Metrics compared for {comparison.fiscal_period === "FY" ? "" : `${comparison.fiscal_period} `}FY
          {comparison.fiscal_year}, {VIEW_LABELS[comparison.view].toLowerCase()}
        </caption>
        <thead>
          <tr className="border-b border-line align-bottom text-faint">
            <th scope="col" className="sticky left-0 bg-panel py-2 pr-4 text-left font-medium">Metric</th>
            {comparison.companies.map((company) => (
              <th key={company.cik} scope="col" className="py-2 pl-4 text-right font-medium">
                <Link
                  href={`/companies/${company.cik}`}
                  className="block text-ink underline-offset-4 hover:underline"
                >
                  {company.name}
                </Link>
                <span className="block text-xs font-normal text-faint">
                  {company.period
                    ? `${company.period.label} · ends ${formatDate(company.period.period_end)}`
                    : "Period not reported"}
                </span>
                <span className="block text-xs font-normal text-faint">
                  FYE {company.fiscal_year_end ?? "unknown"} · {company.currency ?? "no currency"}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        {groups.map(([category, metrics]) => (
          <tbody key={category}>
            <tr>
              <th
                scope="colgroup"
                colSpan={comparison.companies.length + 1}
                className="sticky left-0 bg-panel pt-4 pb-1 text-left text-xs font-medium text-faint"
              >
                {METRIC_CATEGORY_LABELS[category]}
              </th>
            </tr>
            {metrics.map((metric) => (
              <tr key={metric.metric_id} className="border-b border-line last:border-b-0">
                <th scope="row" className="sticky left-0 bg-panel py-2 pr-4 text-left font-normal whitespace-nowrap">
                  <span className="inline-flex items-center gap-2 text-ink">
                    {metric.display_name}
                    <MetricExplainer metricId={metric.metric_id} displayName={metric.display_name} />
                  </span>
                </th>
                {metric.results.map(({ cik, result }) => {
                  const company = comparison.companies.find((item) => item.cik === cik);
                  const ok = result.status === "ok";
                  return (
                    <td
                      key={cik}
                      title={ok ? (result.value_exact ?? undefined) : reasonText(result.reason)}
                      className={`py-2 pl-4 text-right whitespace-nowrap ${ok ? "tabular-nums text-ink" : "text-xs text-faint"}`}
                    >
                      {metricCellText(result, metric.display_format, company?.currency ?? null)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function PeriodControls({
  state,
  onChange,
}: {
  state: ComparisonState;
  onChange: (next: Partial<ComparisonState>) => void;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      <ViewToggle name="compare-view" value={state.view} onChange={(view) => onChange({ view })} />
      <div>
        <label htmlFor="compare-year" className="block text-sm text-faint">Fiscal year</label>
        <input
          id="compare-year"
          type="number"
          inputMode="numeric"
          min={1900}
          max={2200}
          placeholder="Latest"
          value={state.fiscalYear ?? ""}
          onChange={(event) => {
            const year = Number.parseInt(event.target.value, 10);
            onChange({ fiscalYear: year >= 1900 && year <= 2200 ? year : undefined });
          }}
          className={`${INPUT} w-28`}
        />
      </div>
      {state.view !== "annual" ? (
        <div>
          <label htmlFor="compare-quarter" className="block text-sm text-faint">Fiscal quarter</label>
          <select
            id="compare-quarter"
            value={state.quarter ?? "Q4"}
            onChange={(event) =>
              onChange({ quarter: QUARTERS.find((quarter) => quarter === event.target.value) })
            }
            className={INPUT}
          >
            {QUARTERS.map((quarter) => (
              <option key={quarter} value={quarter}>{quarter}</option>
            ))}
          </select>
        </div>
      ) : null}
    </div>
  );
}

export function ComparisonView() {
  const router = useRouter();
  const pathname = usePathname() ?? "/comparisons";
  const params = useSearchParams();
  const state = readState(new URLSearchParams(params?.toString() ?? ""));
  const query = useComparison(toQuery(state));

  function update(next: Partial<ComparisonState>) {
    router.replace(`${pathname}${writeState({ ...state, ...next })}`, { scroll: false });
  }

  return (
    <div className="space-y-8">
      <Panel
        title="Companies"
        description="Choose two to six ingested companies. The selection is kept in the address, so a comparison can be bookmarked or shared."
      >
        <CompanyPicker
          selected={state.ciks}
          onAdd={(cik) => update({ ciks: [...state.ciks, cik] })}
          onRemove={(cik) => update({ ciks: state.ciks.filter((item) => item !== cik) })}
        />
      </Panel>

      <Panel
        title="Comparison"
        description="Metrics for the same fiscal period of each company. Fiscal periods are compared as reported; when fiscal years end in different months, the periods cover different calendar months and a warning says so."
        actions={state.ciks.length >= 2 ? <PeriodControls state={state} onChange={update} /> : undefined}
      >
        {state.ciks.length < 2 ? (
          <EmptyNotice title="Choose at least two companies">
            Add companies above to compare their metrics side by side.
          </EmptyNotice>
        ) : null}
        {state.ciks.length >= 2 && query.isPending ? <LoadingRows label="Loading comparison" rows={8} /> : null}
        {state.ciks.length >= 2 && query.isError ? (
          <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />
        ) : null}
        {state.ciks.length >= 2 && query.data ? (
          <div className="space-y-5">
            <p className="text-sm text-muted">
              Comparing{" "}
              <span className="text-ink">
                {query.data.fiscal_period === "FY" ? "" : `${query.data.fiscal_period} `}FY{query.data.fiscal_year}
              </span>
              , {VIEW_LABELS[query.data.view].toLowerCase()}
              {state.fiscalYear === undefined
                ? query.data.alignment_warnings.some((warning) => warning.code === "no_common_period")
                  ? " (the most recent period of any of them; they have none in common)"
                  : " (the latest period the companies have in common)"
                : ""}
              .
            </p>
            <AlignmentWarnings comparison={query.data} />
            <ComparisonTable comparison={query.data} />
            <p className="text-xs text-faint">
              Methodology version {query.data.methodology_version}. Values are not converted between
              currencies.
            </p>
            <ExportMenu
              params={{
                type: "comparison",
                ciks: state.ciks,
                view: query.data.view,
                fiscal_year: query.data.fiscal_year,
                fiscal_period: query.data.fiscal_period,
              }}
              label="Export comparison"
            />
          </div>
        ) : null}
      </Panel>
    </div>
  );
}
