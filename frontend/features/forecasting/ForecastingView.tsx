"use client";

import { useState, type FormEvent } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { Segmented } from "@/features/analytics/ViewToggle";
import { PrimaryButton, SelectField, TextField, WriteErrors } from "@/features/portfolios/fields";
import { isLocalOnlyRefusal, writeErrorLines } from "@/features/portfolios/labels";
import type { ForecastCatalog, ForecastRunSummary, ForecastTarget } from "@/lib/api/client";
import {
  useCompanies,
  useCreateForecastRun,
  useForecastCatalog,
  useForecastRun,
  useForecastRuns,
  useSecurities,
} from "@/lib/api/queries";
import { formatDate } from "@/lib/format";

import { horizonLabel, seriesLabel, TARGET_LABELS, TARGET_TITLES, TARGETS, VERDICT_LABELS, VERDICT_TONES } from "./labels";
import { RunDetail } from "./RunDetail";

const COMPANY_QUERY = { sort: "name" as const, page: 1, pageSize: 200 };

function subjectLabel(run: ForecastRunSummary): string {
  return run.subject.kind === "company" ? (run.subject.name ?? run.subject.cik ?? "") : (run.subject.symbol ?? "");
}

function CreateRun({ catalog, onCreated }: { catalog: ForecastCatalog; onCreated: (id: number) => void }) {
  const companies = useCompanies(COMPANY_QUERY);
  const securities = useSecurities();
  const create = useCreateForecastRun();
  const [target, setTarget] = useState<ForecastTarget>("revenue");
  const info = catalog.targets.find((t) => t.target === target)!;
  const [model, setModel] = useState(info.models[0]?.name ?? "");
  const [horizon, setHorizon] = useState(String(info.default_horizon));
  const [cik, setCik] = useState("");
  const [symbol, setSymbol] = useState("");
  const [asOf, setAsOf] = useState("");
  const [bull, setBull] = useState("5");
  const [bear, setBear] = useState("-5");

  const companyOptions = (companies.data?.items ?? []).filter((c) => c.normalized_fact_count > 0);
  const symbolOptions = (securities.data?.items ?? []).filter((s) => s.coverage.length > 0).map((s) => s.symbol);
  const chosenCik = cik || companyOptions[0]?.cik || "";
  const chosenSymbol = symbol || symbolOptions[0] || "";

  function changeTarget(next: ForecastTarget) {
    const nextInfo = catalog.targets.find((t) => t.target === next)!;
    setTarget(next);
    setModel(nextInfo.models[0]?.name ?? "");
    setHorizon(String(nextInfo.default_horizon));
    create.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const company = info.subject === "company";
    create.mutate(
      {
        target,
        model,
        horizon: Number(horizon),
        cik: company ? chosenCik : null,
        symbol: company ? null : chosenSymbol,
        as_of: asOf || null,
        // Scenarios apply to fundamentals only; the API ignores them for returns.
        bull_growth_pp: info.scenarios ? Number(bull) : 5,
        bear_growth_pp: info.scenarios ? Number(bear) : -5,
      },
      { onSuccess: (run) => onCreated(run.id) },
    );
  }

  const noSubjects = info.subject === "company" ? companies.data && companyOptions.length === 0 : securities.data && symbolOptions.length === 0;
  const description = info.models.find((m) => m.name === model)?.description;

  return (
    <Panel
      title="New forecast"
      description="Runs the model and its mandatory baselines walk-forward over the history known on the as-of date, then stores the forecast with its evaluation."
      actions={
        <Segmented
          legend="Target"
          name="forecast-target"
          options={TARGETS}
          labels={TARGET_LABELS}
          titles={TARGET_TITLES}
          value={target}
          onChange={changeTarget}
        />
      }
    >
      {noSubjects ? (
        <EmptyNotice title={info.subject === "company" ? "No company data ingested" : "No prices stored"}>
          {info.subject === "company"
            ? "Fundamental forecasts need a company's SEC filings. Ingest one from the Data sources page or with the CLI."
            : "Return forecasts need daily prices. Import a CSV on the Portfolios page."}
        </EmptyNotice>
      ) : (
        <form onSubmit={submit} aria-label="Run a forecast" className="space-y-4">
          <div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {info.subject === "company" ? (
              <SelectField id="forecast-company" label="Company" value={chosenCik} onChange={(event) => setCik(event.target.value)}>
                {companyOptions.map((c) => (
                  <option key={c.cik} value={c.cik}>
                    {c.name}
                  </option>
                ))}
              </SelectField>
            ) : (
              <SelectField id="forecast-symbol" label="Security" value={chosenSymbol} onChange={(event) => setSymbol(event.target.value)}>
                {symbolOptions.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </SelectField>
            )}
            <SelectField id="forecast-model" label="Model" value={model} onChange={(event) => setModel(event.target.value)}>
              {info.models.map((m) => (
                <option key={m.name} value={m.name}>
                  {seriesLabel(m.name)}
                </option>
              ))}
            </SelectField>
            <SelectField id="forecast-horizon" label="Horizon" value={horizon} onChange={(event) => setHorizon(event.target.value)}>
              {info.horizons.map((h) => (
                <option key={h} value={h}>
                  {horizonLabel(h, info.horizon_unit)}
                </option>
              ))}
            </SelectField>
            <TextField
              id="forecast-as-of"
              label="As of (optional)"
              type="date"
              value={asOf}
              onChange={(event) => setAsOf(event.target.value)}
              hint="Only data known on this date. Empty means today."
            />
          </div>
          {info.scenarios ? (
            <fieldset className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <legend className="mb-2 text-sm text-muted">Scenario assumptions: growth adjustment in percentage points per year</legend>
              <TextField id="forecast-bull" label="Bull (pp)" type="number" step="0.5" min={-50} max={50} value={bull} onChange={(event) => setBull(event.target.value)} />
              <TextField id="forecast-bear" label="Bear (pp)" type="number" step="0.5" min={-50} max={50} value={bear} onChange={(event) => setBear(event.target.value)} />
            </fieldset>
          ) : null}
          {description ? <p className="max-w-prose text-xs text-muted">{description}</p> : null}
          <p className="max-w-prose text-xs text-muted">
            Baselines run alongside: {info.baselines.map((b) => seriesLabel(b.name)).join(" and ")}.
          </p>
          <PrimaryButton pending={create.isPending}>{create.isPending ? "Running…" : "Run forecast"}</PrimaryButton>
          {create.isError ? <WriteErrors title="The forecast was not run" lines={writeErrorLines(create.error)} /> : null}
        </form>
      )}
    </Panel>
  );
}

function RunList({ runs, selected, onSelect }: { runs: ForecastRunSummary[]; selected: number; onSelect: (id: number) => void }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Stored forecast runs, most recent first</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-3 font-normal">Run</th>
            <th scope="col" className="px-3 py-2 font-normal">Subject</th>
            <th scope="col" className="px-3 py-2 font-normal">Target</th>
            <th scope="col" className="px-3 py-2 font-normal">Model</th>
            <th scope="col" className="px-3 py-2 font-normal">Horizon</th>
            <th scope="col" className="px-3 py-2 font-normal">As of</th>
            <th scope="col" className="px-3 py-2 font-normal">Verdict</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id} className={`border-b border-line/60 ${run.id === selected ? "bg-raised" : ""}`}>
              <th scope="row" className="py-2 pr-3 text-left font-medium">
                <button
                  type="button"
                  aria-current={run.id === selected || undefined}
                  onClick={() => onSelect(run.id)}
                  className="whitespace-nowrap text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink"
                >
                  Open run #{run.id}
                </button>
              </th>
              <td className="px-3 py-2 text-ink">{subjectLabel(run)}</td>
              <td className="px-3 py-2 text-muted">{TARGET_LABELS[run.target]}</td>
              <td className="px-3 py-2 text-muted">{seriesLabel(run.model)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-muted">{horizonLabel(run.horizon, run.horizon_unit)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-muted">{formatDate(run.as_of)}</td>
              <td className="px-3 py-2">
                <StatusIndicator tone={VERDICT_TONES[run.verdict]} label={VERDICT_LABELS[run.verdict]} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SelectedRun({ id, onDeleted }: { id: number; onDeleted: () => void }) {
  const run = useForecastRun(id);
  if (run.data) return <RunDetail run={run.data} onDeleted={onDeleted} />;
  if (run.isError) return <ErrorNotice error={run.error} onRetry={() => void run.refetch()} />;
  return <LoadingRows label="Loading the forecast run" />;
}

export function ForecastingLocalOnlyNotice() {
  return (
    <div role="alert" className="rounded-md border border-warn/40 bg-warn/5 px-5 py-4">
      <p className="text-sm font-semibold text-warn">Forecasting is off on this deployment</p>
      <p className="mt-1 max-w-prose text-sm text-muted">
        Forecast runs are computed and stored only when the API runs with{" "}
        <code className="font-mono text-xs">FINSIGHT_ENV=development</code> (or test) on your own machine.
      </p>
    </div>
  );
}

export function ForecastingView() {
  const catalog = useForecastCatalog();
  const runs = useForecastRuns();
  const [chosen, setChosen] = useState<number | null>(null);
  if (catalog.isError && isLocalOnlyRefusal(catalog.error)) return <ForecastingLocalOnlyNotice />;
  const items = runs.data?.items ?? [];
  // A run just created is shown at once, before the refetched list includes it.
  const selected = chosen ?? items[0]?.id ?? 0;

  return (
    <div className="space-y-6">
      <p className="max-w-prose text-sm text-muted">
        Every forecast here is an estimate. It is shown with its model, training window, as-of date, the baselines it has to beat
        and its limitations. A model that does not beat its baselines out of sample is labelled so; prefer the baseline.
      </p>
      {catalog.isPending ? <LoadingRows label="Loading forecast models" /> : null}
      {catalog.isError ? <ErrorNotice error={catalog.error} onRetry={() => void catalog.refetch()} /> : null}
      {catalog.data ? <CreateRun catalog={catalog.data} onCreated={setChosen} /> : null}
      <Panel title="Stored runs" description="Runs are kept until you delete them, so forecasts can be compared with actuals as they arrive.">
        {runs.isPending ? <LoadingRows label="Loading forecast runs" /> : null}
        {runs.isError && !isLocalOnlyRefusal(runs.error) ? <ErrorNotice error={runs.error} onRetry={() => void runs.refetch()} /> : null}
        {runs.data && items.length === 0 ? (
          <EmptyNotice title="No forecasts yet">Run one above. Nothing is forecast until you ask.</EmptyNotice>
        ) : null}
        {items.length > 0 ? <RunList runs={items} selected={selected} onSelect={setChosen} /> : null}
      </Panel>
      {selected > 0 ? <SelectedRun key={selected} id={selected} onDeleted={() => setChosen(null)} /> : null}
    </div>
  );
}
