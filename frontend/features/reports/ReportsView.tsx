"use client";

import { useState, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { PrimaryButton, SecondaryButton, SelectField, TextField, WriteErrors } from "@/features/portfolios/fields";
import { isLocalOnlyRefusal, writeErrorLines } from "@/features/portfolios/labels";
import {
  reportDownloadUrl,
  type Report,
  type ReportCatalog,
  type ReportFormat,
  type ReportParams,
  type ReportType,
} from "@/lib/api/client";
import {
  useCompanies,
  useCreateReport,
  useDeleteReport,
  useForecastRuns,
  usePortfolios,
  useReportCatalog,
  useReports,
  useSecurities,
} from "@/lib/api/queries";
import { formatDate, formatDateTime } from "@/lib/format";

import { ReportReady } from "./ExportMenu";
import { FORMAT_LABELS, FORMATS, TYPE_LABELS, formatBytes } from "./labels";

const COMPANY_QUERY = { sort: "name" as const, page: 1, pageSize: 200 };
const VIEWS = { annual: "Annual", quarterly: "Quarterly", ttm: "Trailing twelve months" } as const;
type ViewKey = keyof typeof VIEWS;
const WINDOWS = ["63", "126", "252", "504"] as const;
const MAX_COMPARED = 6;

type SubjectState = {
  cik: string;
  ciks: string[];
  view: ViewKey;
  portfolioId: string;
  symbol: string;
  benchmark: string;
  window: (typeof WINDOWS)[number];
  runId: string;
};

const INITIAL: SubjectState = {
  cik: "",
  ciks: [],
  view: "annual",
  portfolioId: "",
  symbol: "",
  benchmark: "SPY",
  window: "252",
  runId: "",
};

type Options = {
  companies: { cik: string; name: string }[] | null;
  portfolios: { id: number; name: string }[] | null;
  symbols: string[] | null;
  runs: { id: number; label: string }[] | null;
};

/** The request a form state stands for, or why it cannot be sent yet. Null options are still loading. */
export function reportParams(
  type: ReportType,
  state: SubjectState,
  options: Options,
): { params: ReportParams | null; problem: string | null } {
  switch (type) {
    case "company_summary": {
      const cik = state.cik || options.companies?.[0]?.cik;
      if (options.companies && options.companies.length === 0) return { params: null, problem: "No company data has been ingested yet." };
      return { params: cik ? { type, cik, view: state.view, periods: 5 } : null, problem: null };
    }
    case "comparison": {
      if (options.companies && options.companies.length === 0) return { params: null, problem: "No company data has been ingested yet." };
      if (state.ciks.length < 2) return { params: null, problem: "Choose two to six companies." };
      return { params: { type, ciks: state.ciks, view: state.view }, problem: null };
    }
    case "portfolio":
    case "portfolio_risk": {
      if (options.portfolios && options.portfolios.length === 0) {
        return { params: null, problem: "No portfolios yet. Create one on the Portfolios page." };
      }
      const id = Number(state.portfolioId || options.portfolios?.[0]?.id || 0);
      if (!id) return { params: null, problem: null };
      return {
        params: type === "portfolio" ? { type, portfolio_id: id } : { type, portfolio_id: id, window: Number(state.window) },
        problem: null,
      };
    }
    case "security_risk": {
      if (options.symbols && options.symbols.length === 0) {
        return { params: null, problem: "No prices stored. Import a CSV on the Portfolios page." };
      }
      const symbol = state.symbol || options.symbols?.[0];
      const benchmark = state.benchmark.trim().toUpperCase() || "SPY";
      return { params: symbol ? { type, symbol, window: Number(state.window), benchmark } : null, problem: null };
    }
    case "forecast": {
      if (options.runs && options.runs.length === 0) {
        return { params: null, problem: "No forecast runs yet. Run one on the Forecasting page." };
      }
      const id = Number(state.runId || options.runs?.[0]?.id || 0);
      return { params: id ? { type, run_id: id } : null, problem: null };
    }
  }
}

function WindowField({ state, update }: { state: SubjectState; update: (next: Partial<SubjectState>) => void }) {
  return (
    <SelectField
      id="report-window"
      label="Window (daily returns)"
      value={state.window}
      onChange={(event) => update({ window: event.target.value as SubjectState["window"] })}
    >
      {WINDOWS.map((w) => (
        <option key={w} value={w}>
          {w}
        </option>
      ))}
    </SelectField>
  );
}

function SubjectFields({
  type,
  state,
  options,
  update,
}: {
  type: ReportType;
  state: SubjectState;
  options: Options;
  update: (next: Partial<SubjectState>) => void;
}) {
  const companies = options.companies ?? [];
  const viewField = (
    <SelectField id="report-view" label="View" value={state.view} onChange={(event) => update({ view: event.target.value as ViewKey })}>
      {Object.entries(VIEWS).map(([key, label]) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </SelectField>
  );
  switch (type) {
    case "company_summary":
      return (
        <>
          <SelectField id="report-company" label="Company" value={state.cik || companies[0]?.cik || ""} onChange={(event) => update({ cik: event.target.value })}>
            {companies.map((c) => (
              <option key={c.cik} value={c.cik}>
                {c.name}
              </option>
            ))}
          </SelectField>
          {viewField}
        </>
      );
    case "comparison":
      return (
        <>
          <fieldset className="sm:col-span-2">
            <legend className="text-sm text-faint">Companies (two to six)</legend>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {companies.map((c) => {
                const checked = state.ciks.includes(c.cik);
                return (
                  <label key={c.cik} className="flex items-center gap-2 text-sm text-ink">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!checked && state.ciks.length >= MAX_COMPARED}
                      onChange={() => update({ ciks: checked ? state.ciks.filter((x) => x !== c.cik) : [...state.ciks, c.cik] })}
                    />
                    {c.name}
                  </label>
                );
              })}
            </div>
          </fieldset>
          {viewField}
        </>
      );
    case "portfolio":
    case "portfolio_risk":
      return (
        <>
          <SelectField
            id="report-portfolio"
            label="Portfolio"
            value={state.portfolioId || String(options.portfolios?.[0]?.id ?? "")}
            onChange={(event) => update({ portfolioId: event.target.value })}
          >
            {(options.portfolios ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </SelectField>
          {type === "portfolio_risk" ? <WindowField state={state} update={update} /> : null}
        </>
      );
    case "security_risk":
      return (
        <>
          <SelectField id="report-symbol" label="Security" value={state.symbol || options.symbols?.[0] || ""} onChange={(event) => update({ symbol: event.target.value })}>
            {(options.symbols ?? []).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </SelectField>
          <TextField id="report-benchmark" label="Benchmark" value={state.benchmark} maxLength={16} onChange={(event) => update({ benchmark: event.target.value })} />
          <WindowField state={state} update={update} />
        </>
      );
    case "forecast":
      return (
        <SelectField
          id="report-run"
          label="Forecast run"
          value={state.runId || String(options.runs?.[0]?.id ?? "")}
          onChange={(event) => update({ runId: event.target.value })}
        >
          {(options.runs ?? []).map((r) => (
            <option key={r.id} value={r.id}>
              {r.label}
            </option>
          ))}
        </SelectField>
      );
  }
}

function CreateReport({ catalog, localRefused }: { catalog: ReportCatalog; localRefused: boolean }) {
  const create = useCreateReport();
  const companies = useCompanies(COMPANY_QUERY);
  const portfolios = usePortfolios();
  const securities = useSecurities();
  const runs = useForecastRuns();
  const [type, setType] = useState<ReportType>("company_summary");
  const [format, setFormat] = useState<ReportFormat>("xlsx");
  const [state, setState] = useState<SubjectState>(INITIAL);
  const info = catalog.types.find((t) => t.type === type);
  // A shared deployment serves reports on its demo portfolios, which it lists read-only.
  const demoPortfolios = (type === "portfolio" || type === "portfolio_risk") && (portfolios.data?.items.length ?? 0) > 0;
  const blocked = Boolean(info?.local_only) && localRefused && !demoPortfolios;

  const options: Options = {
    companies: companies.data ? companies.data.items.filter((c) => c.normalized_fact_count > 0) : null,
    portfolios: portfolios.data ? portfolios.data.items : null,
    symbols: securities.data ? securities.data.items.filter((s) => s.coverage.length > 0).map((s) => s.symbol) : null,
    runs: runs.data
      ? runs.data.items.map((r) => ({
          id: r.id,
          label: `#${r.id} ${r.subject.name ?? r.subject.symbol ?? r.subject.cik ?? ""} · ${r.model} · as of ${r.as_of}`,
        }))
      : null,
  };
  const { params, problem } = reportParams(type, state, options);

  function update(next: Partial<SubjectState>) {
    setState((current) => ({ ...current, ...next }));
    create.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (params) create.mutate({ format, params });
  }

  return (
    <Panel title="New report" description={info?.description}>
      <form onSubmit={submit} aria-label="Create a report" className="space-y-4">
        <div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <SelectField
            id="report-type"
            label="Report"
            value={type}
            onChange={(event) => {
              setType(event.target.value as ReportType);
              create.reset();
            }}
          >
            {catalog.types.map((t) => (
              <option key={t.type} value={t.type}>
                {TYPE_LABELS[t.type]}
                {t.local_only ? " (local only)" : ""}
              </option>
            ))}
          </SelectField>
          {blocked ? null : <SubjectFields type={type} state={state} options={options} update={update} />}
          <SelectField
            id="report-format"
            label="Format"
            value={format}
            onChange={(event) => {
              setFormat(event.target.value as ReportFormat);
              create.reset();
            }}
          >
            {FORMATS.map((f) => (
              <option key={f} value={f}>
                {FORMAT_LABELS[f]}
              </option>
            ))}
          </SelectField>
        </div>
        {blocked ? (
          <p className="max-w-prose text-sm text-warn">
            {TYPE_LABELS[type]} reports are available only when the API runs locally in development mode, because FinSight has no
            login yet.
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <PrimaryButton pending={create.isPending} disabled={create.isPending || !params}>
              {create.isPending ? "Generating…" : "Create report"}
            </PrimaryButton>
            {problem ? <p className="text-sm text-muted">{problem}</p> : null}
          </div>
        )}
        {create.data ? <ReportReady report={create.data} /> : null}
        {create.isError ? <WriteErrors title="The report was not generated" lines={writeErrorLines(create.error)} /> : null}
      </form>
    </Panel>
  );
}

function DeleteReport({ report }: { report: Report }) {
  const remove = useDeleteReport();
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return (
      <SecondaryButton onClick={() => setConfirming(true)} aria-label={`Delete report #${report.id}`}>
        Delete
      </SecondaryButton>
    );
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={() => remove.mutate(report.id)}
        disabled={remove.isPending}
        className="rounded-sm border border-fail/60 bg-fail/10 px-3 py-1.5 text-sm text-ink hover:bg-fail/20 disabled:opacity-60"
      >
        Delete report #{report.id}
      </button>
      <SecondaryButton onClick={() => setConfirming(false)}>Keep it</SecondaryButton>
      {remove.isError ? <span className="text-sm text-fail">{writeErrorLines(remove.error)[0]}</span> : null}
    </span>
  );
}

function History({ reports }: { reports: Report[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Stored reports, most recent first</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-3 font-normal">Report</th>
            <th scope="col" className="px-3 py-2 font-normal">Format</th>
            <th scope="col" className="px-3 py-2 font-normal">Data as of</th>
            <th scope="col" className="px-3 py-2 font-normal">Created</th>
            <th scope="col" className="px-3 py-2 font-normal">SHA-256</th>
            <th scope="col" className="px-3 py-2 font-normal">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {reports.map((report) => (
            <tr key={report.id} className="border-b border-line/60 align-top">
              <th scope="row" className="py-2 pr-3 text-left font-normal">
                <p className="font-medium text-ink">{report.title}</p>
                <p className="text-xs text-muted">
                  {TYPE_LABELS[report.report_type]} · {report.subject}
                </p>
                {report.notices.map((notice) => (
                  <p key={notice} className="mt-1 max-w-prose text-xs text-warn">
                    {notice}
                  </p>
                ))}
              </th>
              <td className="whitespace-nowrap px-3 py-2 text-muted">
                {FORMAT_LABELS[report.file_format]}, {formatBytes(report.size_bytes)}
              </td>
              <td className="whitespace-nowrap px-3 py-2 text-muted">{report.data_as_of ? formatDate(report.data_as_of) : "Not stated"}</td>
              <td className="whitespace-nowrap px-3 py-2 text-muted">{formatDateTime(report.created_at)}</td>
              <td className="px-3 py-2">
                <code className="font-mono text-xs text-muted" title={report.sha256}>
                  {report.sha256.slice(0, 12)}…
                </code>
              </td>
              <td className="px-3 py-2">
                <span className="inline-flex flex-wrap items-center gap-2">
                  <a
                    href={reportDownloadUrl(report)}
                    download={report.file_name}
                    aria-label={`Download report #${report.id}`}
                    className="whitespace-nowrap rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
                  >
                    Download
                  </a>
                  <DeleteReport report={report} />
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ReportsView() {
  const catalog = useReportCatalog();
  const reports = useReports();
  const historyLocal = reports.isError && isLocalOnlyRefusal(reports.error);
  const items = reports.data?.items ?? [];

  return (
    <div className="space-y-6">
      <p className="max-w-prose text-sm text-muted">
        Reports are built by the API from the same calculations as the pages, so every value matches what you see. Each file
        carries its sources, methodology and limitations, and is stored exactly as generated with its SHA-256.
      </p>
      {catalog.isPending ? <LoadingRows label="Loading report types" /> : null}
      {catalog.isError ? <ErrorNotice error={catalog.error} onRetry={() => void catalog.refetch()} /> : null}
      {catalog.data ? (
        <>
          <CreateReport catalog={catalog.data} localRefused={historyLocal} />
          <p className="max-w-prose text-xs text-muted">{catalog.data.export_policy}</p>
        </>
      ) : null}
      <Panel title="Stored reports" description="Every generated file is kept until you delete it, so a report can be downloaded again exactly as it was produced.">
        {reports.isPending ? <LoadingRows label="Loading stored reports" /> : null}
        {historyLocal ? (
          <p className="text-sm text-muted">
            The report history is kept only when the API runs locally in development mode, because FinSight has no login yet.
          </p>
        ) : null}
        {reports.isError && !historyLocal ? <ErrorNotice error={reports.error} onRetry={() => void reports.refetch()} /> : null}
        {reports.data && items.length === 0 ? (
          <EmptyNotice title="No reports yet">Create one above, or use Export on a company, comparison, portfolio, risk or forecast page.</EmptyNotice>
        ) : null}
        {items.length > 0 ? <History reports={items} /> : null}
      </Panel>
    </div>
  );
}
