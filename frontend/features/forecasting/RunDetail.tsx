"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { Segmented } from "@/features/analytics/ViewToggle";
import { SecondaryButton, WriteErrors } from "@/features/portfolios/fields";
import { writeErrorLines } from "@/features/portfolios/labels";
import { SourceBadge } from "@/features/portfolios/PricesPanel";
import type { ForecastEvaluation, ForecastRunDetail, ForecastSeries } from "@/lib/api/client";
import { useDeleteForecastRun } from "@/lib/api/queries";
import { formatCount, formatDate, formatDateTime, formatMultiple, formatPercent } from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import { ForecastChart, type ForecastChartPoint } from "./ForecastChart";
import { horizonLabel, seriesLabel, TARGET_LABELS, valueFormatter, VERDICT_LABELS, VERDICT_TONES } from "./labels";

const VIEWS = ["chart", "table"] as const;
const VIEW_LABELS = { chart: "Chart", table: "Table" } as const;
const HISTORY_SHOWN = { quarterly: 16, daily: 24 } as const;

function find(run: ForecastRunDetail, name: string, scenario = "base"): ForecastSeries | undefined {
  return run.series.find((s) => s.series === name && s.scenario === scenario);
}

/** The baseline with the lowest backtest MAE: the one the model most needs to beat. */
export function strongestBaseline(run: ForecastRunDetail): string | null {
  const scored = run.evaluations.filter((e) => e.role === "baseline" && e.mae !== null);
  scored.sort((a, b) => a.mae! - b.mae!);
  return scored[0]?.series ?? run.evaluations.find((e) => e.role === "baseline")?.series ?? null;
}

function shortLabel(run: ForecastRunDetail, label: string): string {
  return run.target === "log_return" ? `+${run.horizon}d` : label;
}

export function chartPoints(run: ForecastRunDetail, baseline: string | null): ForecastChartPoint[] {
  const history = run.inputs.history.slice(-HISTORY_SHOWN[run.frequency]);
  const model = find(run, run.model)?.points ?? [];
  const base = baseline ? (find(run, baseline)?.points ?? []) : [];
  const points: ForecastChartPoint[] = history.map((h) => ({
    label: h.label,
    history: h.value,
    model: null,
    lower: null,
    upper: null,
    baseline: null,
    forecast: false,
  }));
  const bridge = points[points.length - 1];
  if (bridge) {
    // Join the forecast lines to the last actual; the band starts there for multi-step paths.
    bridge.model = bridge.history;
    bridge.baseline = baseline ? bridge.history : null;
    if (model.length > 1 && model[0]?.lower != null) {
      bridge.lower = bridge.history;
      bridge.upper = bridge.history;
    }
  }
  model.forEach((p, index) => {
    points.push({
      label: shortLabel(run, p.target_label),
      history: null,
      model: p.point,
      lower: p.lower ?? null,
      upper: p.upper ?? null,
      baseline: base[index]?.point ?? null,
      forecast: true,
    });
  });
  return points;
}

function Context({ run }: { run: ForecastRunDetail }) {
  const subject = run.subject.kind === "company" ? `${run.subject.name ?? run.subject.cik} (CIK ${run.subject.cik})` : run.subject.symbol;
  const rows: [string, string][] = [
    ["Subject", subject ?? "—"],
    ["Target", `${TARGET_LABELS[run.target]} (${run.unit === "USD" ? "USD" : "log return"})`],
    ["Model", `${seriesLabel(run.model)}, version ${run.model_version}`],
    ["Horizon", horizonLabel(run.horizon, run.horizon_unit)],
    ["As of", formatDate(run.as_of)],
    ["Training window", `${formatDate(run.train_start)} to ${formatDate(run.train_end)} (${formatCount(run.observations)} ${run.frequency === "quarterly" ? "quarters" : "daily returns"})`],
    ["Run at", formatDateTime(run.created_at)],
  ];
  return (
    <dl aria-label="Run details" className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
      {rows.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-xs text-faint">{label}</dt>
          <dd className="text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The API names series by id ("seasonal_naive_drift"); show their labels instead. */
function readable(text: string): string {
  return text.replace(/\b[a-z]+(?:_[a-z]+)+\b/g, (id) => seriesLabel(id));
}

function Verdict({ run }: { run: ForecastRunDetail }) {
  const tone = VERDICT_TONES[run.verdict];
  return (
    <div
      role="status"
      aria-label="Baseline comparison"
      className={`rounded-md border px-4 py-3 ${tone === "ok" ? "border-ok/40 bg-ok/5" : "border-warn/40 bg-warn/5"}`}
    >
      <StatusIndicator tone={tone} label={VERDICT_LABELS[run.verdict]} />
      <p className="mt-1 max-w-prose text-sm text-muted">{readable(run.verdict_detail.detail)}</p>
    </div>
  );
}

function ForecastTable({ run, format }: { run: ForecastRunDetail; format: (v: number | null | undefined) => string }) {
  const model = find(run, run.model)?.points ?? [];
  const baselines = run.series.filter((s) => s.role === "baseline" && s.scenario === "base");
  const bull = find(run, run.model, "bull")?.points ?? [];
  const bear = find(run, run.model, "bear")?.points ?? [];
  const scenarios = bull.length > 0;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Forecast by step: the model with its 80% interval, each baseline and the scenarios</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-3 font-normal">Period</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">{seriesLabel(run.model)}</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">80% interval</th>
            {baselines.map((b) => (
              <th key={b.series} scope="col" className="px-3 py-2 text-right font-normal">
                {seriesLabel(b.series)}
              </th>
            ))}
            {scenarios ? (
              <>
                <th scope="col" className="px-3 py-2 text-right font-normal">Bear</th>
                <th scope="col" className="px-3 py-2 text-right font-normal">Bull</th>
              </>
            ) : null}
          </tr>
        </thead>
        <tbody>
          {model.map((p, index) => (
            <tr key={p.step} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-3 text-left font-medium text-ink">
                {p.target_label}
              </th>
              <td className="px-3 py-2 text-right tabular-nums text-ink">{format(p.point)}</td>
              <td className="px-3 py-2 text-right tabular-nums text-muted">
                {p.lower != null && p.upper != null ? `${format(p.lower)} to ${format(p.upper)}` : "Too few errors"}
              </td>
              {baselines.map((b) => (
                <td key={b.series} className="px-3 py-2 text-right tabular-nums text-ink">
                  {format(b.points[index]?.point)}
                </td>
              ))}
              {scenarios ? (
                <>
                  <td className="px-3 py-2 text-right tabular-nums text-ink">{format(bear[index]?.point)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ink">{format(bull[index]?.point)}</td>
                </>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HistoryTable({
  run,
  format,
  open,
}: {
  run: ForecastRunDetail;
  format: (v: number | null | undefined) => string;
  open: boolean;
}) {
  return (
    <details className="text-sm" open={open}>
      <summary className="cursor-pointer text-muted hover:text-ink">
        Input history ({formatCount(run.inputs.history.length)} {run.frequency === "quarterly" ? "quarters" : `${run.horizon}-day returns`})
      </summary>
      <div className="mt-2 max-h-72 overflow-y-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">The values the model was trained on</caption>
          <thead>
            <tr className="border-b border-line text-left text-faint">
              <th scope="col" className="py-1 pr-3 font-normal">{run.frequency === "quarterly" ? "Quarter" : "Window ending"}</th>
              <th scope="col" className="py-1 pr-3 font-normal">Period end</th>
              <th scope="col" className="py-1 text-right font-normal">Value</th>
            </tr>
          </thead>
          <tbody>
            {run.inputs.history.map((h) => (
              <tr key={h.label} className="border-b border-line/60">
                <th scope="row" className="py-1 pr-3 text-left font-normal text-ink">{h.label}</th>
                <td className="py-1 pr-3 text-muted">{formatDate(h.period_end)}</td>
                <td className="py-1 text-right tabular-nums text-ink">{format(h.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function EvaluationTable({ run, format }: { run: ForecastRunDetail; format: (v: number | null | undefined) => string }) {
  const notBeaten = new Set(run.verdict_detail.not_beaten);
  const cell = "px-3 py-2 text-right tabular-nums text-ink";
  const mape = (e: ForecastEvaluation) =>
    e.mape !== null ? formatPercent(e.mape, 2) : <span className="text-xs text-faint" title={e.mape_note ?? undefined}>Not meaningful</span>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Out-of-sample errors of the model and each baseline over the same backtest origins</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-3 font-normal">Series</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">Forecasts</th>
            <th scope="col" className="px-3 py-2 text-right font-normal" title="Mean absolute error">MAE</th>
            <th scope="col" className="px-3 py-2 text-right font-normal" title="Root mean squared error">RMSE</th>
            <th scope="col" className="px-3 py-2 text-right font-normal" title="Mean of forecast minus actual">Bias</th>
            <th scope="col" className="px-3 py-2 text-right font-normal" title="Mean absolute scaled error: below 1 beats the in-sample naive error">MASE</th>
            <th scope="col" className="px-3 py-2 text-right font-normal" title="Mean absolute percentage error">MAPE</th>
          </tr>
        </thead>
        <tbody>
          {run.evaluations.map((e) => (
            <tr key={e.series} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-3 text-left font-medium text-ink">
                {seriesLabel(e.series)} <span className="text-xs font-normal text-faint">{e.role}</span>
                {notBeaten.has(e.series) ? <span className="ml-2 text-xs font-normal text-warn">not beaten</span> : null}
              </th>
              <td className={cell}>
                {formatCount(e.forecasts)} <span className="text-xs text-faint">/ {formatCount(e.origins)} origins</span>
              </td>
              <td className={cell}>{format(e.mae)}</td>
              <td className={cell}>{format(e.rmse)}</td>
              <td className={cell}>{format(e.bias)}</td>
              <td className={cell}>{e.mase !== null ? formatMultiple(e.mase, 2).replace("×", "") : "—"}</td>
              <td className={cell}>{mape(e)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Sensitivity({ run, format }: { run: ForecastRunDetail; format: (v: number | null | undefined) => string }) {
  if (!run.sensitivity) return null;
  const last = find(run, run.model)?.points.at(-1)?.target_label ?? "the last step";
  return (
    <section aria-labelledby="sensitivity-heading" className="space-y-2">
      <h3 id="sensitivity-heading" className="text-sm font-semibold text-ink">Sensitivity to the growth assumption</h3>
      <p className="max-w-prose text-xs text-muted">
        One-way: the model path with every step moved by a growth adjustment in percentage points per year. Scenarios use{" "}
        {run.assumptions.bear_growth_pp} (bear) and +{run.assumptions.bull_growth_pp} (bull).
      </p>
      <div className="overflow-x-auto">
        <table className="text-sm">
          <caption className="sr-only">Final value and horizon total under each growth adjustment</caption>
          <thead>
            <tr className="border-b border-line text-left text-faint">
              <th scope="col" className="py-2 pr-3 font-normal">Adjustment</th>
              <th scope="col" className="px-3 py-2 text-right font-normal">{last}</th>
              <th scope="col" className="px-3 py-2 text-right font-normal">Total over the horizon</th>
            </tr>
          </thead>
          <tbody>
            {run.sensitivity.map((row) => (
              <tr key={row.growth_pp} className="border-b border-line/60">
                <th scope="row" className="py-2 pr-3 text-left font-medium tabular-nums text-ink">
                  {row.growth_pp > 0 ? "+" : ""}
                  {row.growth_pp} pp
                </th>
                <td className="px-3 py-2 text-right tabular-nums text-ink">{format(row.final_value)}</td>
                <td className="px-3 py-2 text-right tabular-nums text-ink">{format(row.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Realized({ run, format }: { run: ForecastRunDetail; format: (v: number | null | undefined) => string }) {
  return (
    <section aria-labelledby="realized-heading" className="space-y-2">
      <h3 id="realized-heading" className="text-sm font-semibold text-ink">Forecast versus actual</h3>
      {run.realized.length === 0 ? (
        <p className="text-sm text-muted">No forecast period has an actual yet. This fills in as new filings or prices arrive.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Stored forecasts compared with the actuals now known</caption>
            <thead>
              <tr className="border-b border-line text-left text-faint">
                <th scope="col" className="py-2 pr-3 font-normal">Period</th>
                <th scope="col" className="px-3 py-2 font-normal">Series</th>
                <th scope="col" className="px-3 py-2 text-right font-normal">Forecast</th>
                <th scope="col" className="px-3 py-2 text-right font-normal">Actual</th>
                <th scope="col" className="px-3 py-2 text-right font-normal">Error</th>
              </tr>
            </thead>
            <tbody>
              {run.realized.map((r) => (
                <tr key={`${r.series}-${r.step}`} className="border-b border-line/60">
                  <th scope="row" className="py-2 pr-3 text-left font-normal text-ink">{r.target_label}</th>
                  <td className="px-3 py-2 text-muted">{seriesLabel(r.series)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ink">{format(r.point)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ink">{format(r.actual)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ink">{format(r.error)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function DeleteRun({ run, onDeleted }: { run: ForecastRunDetail; onDeleted: () => void }) {
  const remove = useDeleteForecastRun();
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return <SecondaryButton onClick={() => setConfirming(true)}>Delete run</SecondaryButton>;
  }
  return (
    <div className="space-y-2 rounded-md border border-fail/40 px-4 py-3" role="group" aria-label="Delete run">
      <p className="text-sm text-ink">
        Delete run #{run.id} ({seriesLabel(run.model)}, {TARGET_LABELS[run.target].toLowerCase()})? Its forecasts and evaluation are removed for good.
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={remove.isPending}
          onClick={() => remove.mutate(run.id, { onSuccess: onDeleted })}
          className="rounded-sm border border-fail/60 bg-fail/10 px-3 py-1.5 text-sm font-medium text-ink hover:bg-fail/20 disabled:opacity-60"
        >
          Delete run #{run.id}
        </button>
        <SecondaryButton onClick={() => setConfirming(false)}>Keep it</SecondaryButton>
      </div>
      {remove.isError ? <WriteErrors title="The run was not deleted" lines={writeErrorLines(remove.error)} /> : null}
    </div>
  );
}

export function RunDetail({ run, onDeleted }: { run: ForecastRunDetail; onDeleted: () => void }) {
  const [view, setView] = useState<(typeof VIEWS)[number]>("chart");
  const format = valueFormatter(run.target);
  const chartFormat = (value: number) => format(value);
  const baseline = strongestBaseline(run);
  return (
    <Panel
      title={`Run #${run.id}: ${TARGET_LABELS[run.target]} forecast`}
      description={run.statement}
      actions={<Segmented legend="Display" name="forecast-view" options={VIEWS} labels={VIEW_LABELS} value={view} onChange={setView} />}
    >
      <div className="space-y-6">
        <p className="inline-flex items-center gap-2 rounded-sm border border-line-strong px-2 py-0.5 text-xs font-medium uppercase tracking-wide text-muted">
          Estimate
        </p>
        <Context run={run} />
        <Verdict run={run} />
        {view === "chart" ? (
          <ForecastChart
            points={chartPoints(run, baseline)}
            modelName={seriesLabel(run.model)}
            baselineName={baseline ? seriesLabel(baseline) : null}
            formatValue={chartFormat}
            label={`${TARGET_LABELS[run.target]}: actual history and ${seriesLabel(run.model)} forecast`}
          />
        ) : null}
        <ForecastTable run={run} format={format} />
        <section aria-labelledby="evaluation-heading" className="space-y-2">
          <h3 id="evaluation-heading" className="text-sm font-semibold text-ink">Out-of-sample evaluation</h3>
          <p className="max-w-prose text-xs text-muted">{run.methodology}</p>
          <EvaluationTable run={run} format={format} />
        </section>
        <Sensitivity run={run} format={format} />
        <Realized run={run} format={format} />
        <section aria-labelledby="inputs-heading" className="space-y-2 text-sm">
          <h3 id="inputs-heading" className="text-sm font-semibold text-ink">Inputs</h3>
          {run.inputs.vintages != null ? (
            <p className="text-muted">
              SEC filings accepted on or before {formatDate(run.as_of)}; {formatCount(run.inputs.vintages)} filing dates replayed for point-in-time backtest origins.
              {run.inputs.restated_periods && run.inputs.restated_periods.length > 0
                ? ` Changed after first filing: ${run.inputs.restated_periods.join(", ")}.`
                : " No quarter changed after first filing."}
            </p>
          ) : null}
          {run.inputs.price_source ? (
            <p className="flex flex-wrap items-center gap-2 text-muted">
              Prices to {formatDate(run.inputs.last_price_date)} ({run.inputs.price_basis === "adjusted_close" ? "adjusted closes" : "unadjusted closes"}) from
              <SourceBadge userProvided={run.inputs.price_source.user_provided} name={run.inputs.price_source.source_name} />
            </p>
          ) : null}
          {Object.keys(run.params).length > 0 ? (
            <p className="text-muted">
              Fitted parameters:{" "}
              <span className="font-mono text-xs text-ink">
                {Object.entries(run.params)
                  .map(([key, value]) => `${key}=${value}`)
                  .join(", ")}
              </span>
            </p>
          ) : null}
          <HistoryTable key={view} run={run} format={format} open={view === "table"} />
        </section>
        <section aria-labelledby="limitations-heading" className="space-y-2">
          <h3 id="limitations-heading" className="text-sm font-semibold text-ink">Limitations</h3>
          <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
            {run.limitations.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </section>
        <ExportMenu params={{ type: "forecast", run_id: run.id }} label="Export forecast" />
        <DeleteRun run={run} onDeleted={onDeleted} />
      </div>
    </Panel>
  );
}
