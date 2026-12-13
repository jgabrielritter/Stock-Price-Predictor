"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { EmptyNotice, ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import type { AnalyticsView, CompanyMetrics, MetricInputValue, MetricSeries } from "@/lib/api/client";
import { useCompanyMetrics } from "@/lib/api/queries";
import { MISSING, formatCurrencyCompact, formatDate, formatExact } from "@/lib/format";

import { SourcePanel } from "../companies/FactSource";
import {
  INPUT_ROLE_LABELS,
  INPUT_STATUS_LABELS,
  METRIC_CATEGORY_LABELS,
  METRIC_CATEGORY_ORDER,
  VIEW_LABELS,
  formatMetricValue,
  lineItemName,
  metricCellText,
  metricStatus,
  periodTitle,
  reasonText,
} from "./labels";
import { MetricExplainer } from "./MetricExplainer";
import { TrendChart } from "./TrendChart";
import { ViewToggle } from "./ViewToggle";

type Source = { title: string; factIds: number[] };

function byCategory(metrics: readonly MetricSeries[]): [string, MetricSeries[]][] {
  const groups = new Map<string, MetricSeries[]>();
  for (const metric of metrics) groups.set(metric.category, [...(groups.get(metric.category) ?? []), metric]);
  return [...groups.entries()].sort(
    ([a], [b]) => METRIC_CATEGORY_ORDER.indexOf(a) - METRIC_CATEGORY_ORDER.indexOf(b),
  );
}

function inputValueText(input: MetricInputValue, currency: string | null): string {
  if (input.value === null) return MISSING;
  return currency ? formatCurrencyCompact(input.value, currency) : formatExact(input.value);
}

function InputsTable({
  metric,
  periodIndex,
  currency,
  onSource,
}: {
  metric: MetricSeries;
  periodIndex: number;
  currency: string | null;
  onSource: (source: Source) => void;
}) {
  const result = metric.results[periodIndex];
  if (!result) return null;
  const period = periodTitle(result.fiscal_year, result.fiscal_period);
  return (
    <section aria-label={`Inputs for ${metric.display_name}, ${period}`} className="mt-4">
      <h4 className="text-sm font-medium text-ink">
        Inputs for {period}
      </h4>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full min-w-[44rem] text-left text-sm">
          <caption className="sr-only">Inputs for {metric.display_name}, {period}</caption>
          <thead>
            <tr className="border-b border-line text-faint">
              <th scope="col" className="py-2 pr-4 font-medium">Input</th>
              <th scope="col" className="py-2 pr-4 font-medium">Basis</th>
              <th scope="col" className="py-2 pr-4 font-medium">Period</th>
              <th scope="col" className="py-2 pr-4 text-right font-medium">Value</th>
              <th scope="col" className="py-2 pr-4 font-medium">Status</th>
              <th scope="col" className="py-2 font-medium"><span className="sr-only">Source</span></th>
            </tr>
          </thead>
          <tbody>
            {result.inputs.map((input) => {
              const inputPeriod = periodTitle(input.fiscal_year, input.fiscal_period);
              const name = lineItemName(input.line_item);
              return (
                <tr key={`${input.line_item}-${input.role}`} className="border-b border-line last:border-b-0">
                  <td className="py-2 pr-4 text-ink first-letter:uppercase">{name}</td>
                  <td className="py-2 pr-4 text-muted">{INPUT_ROLE_LABELS[input.role]}</td>
                  <td className="py-2 pr-4 text-muted">
                    {inputPeriod}
                    {input.period_end ? <span className="text-faint"> · {formatDate(input.period_end)}</span> : null}
                  </td>
                  <td className="py-2 pr-4 text-right tabular-nums" title={formatExact(input.value)}>
                    {inputValueText(input, currency)}
                  </td>
                  <td className="py-2 pr-4 text-muted">{INPUT_STATUS_LABELS[input.status]}</td>
                  <td className="py-2">
                    {input.fact_ids.length > 0 ? (
                      <button
                        type="button"
                        onClick={() =>
                          onSource({ title: `Source: ${name}, ${inputPeriod}`, factIds: input.fact_ids })
                        }
                        className="rounded-sm border border-line-strong px-2 py-1 text-xs text-ink hover:bg-raised"
                      >
                        Source <span className="sr-only">of {name} {inputPeriod}</span>
                      </button>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function MetricDetail({
  cik,
  metric,
  data,
}: {
  cik: string;
  metric: MetricSeries;
  data: CompanyMetrics;
}) {
  const [inputsFor, setInputsFor] = useState<number | null>(null);
  const [source, setSource] = useState<Source | null>(null);
  const format = (value: number | null) => formatMetricValue(value, metric.display_format, data.currency);
  const points = data.periods.map((period, index) => {
    const result = metric.results[index];
    return {
      label: period.label,
      value: result?.status === "ok" ? result.value : null,
      display: result ? (result.status === "ok" ? format(result.value) : metricCellText(result, metric.display_format, data.currency)) : MISSING,
    };
  });

  return (
    <section aria-label={`${metric.display_name} detail`} className="mt-6 border-t border-line pt-5">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-base font-semibold text-ink">{metric.display_name}</h3>
        <MetricExplainer metricId={metric.metric_id} displayName={metric.display_name} />
        <p className="w-full text-sm text-muted">{metric.formula}</p>
      </div>
      <div className="mt-4">
        <TrendChart
          title={`${metric.display_name}, ${VIEW_LABELS[data.view].toLowerCase()}`}
          points={points}
          formatTick={(value) => format(value)}
        />
      </div>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[40rem] text-left text-sm">
          <caption className="sr-only">{metric.display_name} by period</caption>
          <thead>
            <tr className="border-b border-line text-faint">
              <th scope="col" className="py-2 pr-4 font-medium">Period</th>
              <th scope="col" className="py-2 pr-4 text-right font-medium">Value</th>
              <th scope="col" className="py-2 pr-4 font-medium">Status</th>
              <th scope="col" className="py-2 font-medium"><span className="sr-only">Inputs</span></th>
            </tr>
          </thead>
          <tbody>
            {[...metric.results.keys()].reverse().map((index) => {
              const result = metric.results[index]!;
              const period = data.periods[index]!;
              const status = metricStatus(result.status);
              return (
                <tr key={period.label} className="border-b border-line last:border-b-0">
                  <th scope="row" className="py-2 pr-4 text-left font-normal text-ink">
                    {period.label}
                    <span className="ml-2 text-xs text-faint">{formatDate(period.period_end)}</span>
                  </th>
                  <td className="py-2 pr-4 text-right tabular-nums text-ink" title={result.value_exact ?? undefined}>
                    {result.status === "ok" ? format(result.value) : MISSING}
                  </td>
                  <td className="py-2 pr-4">
                    {status ? (
                      <span className="block">
                        <StatusIndicator tone={status.tone} label={status.label} />
                        <span className="block text-xs text-muted">{reasonText(result.reason)}</span>
                      </span>
                    ) : (
                      <span className="text-muted">Calculated</span>
                    )}
                  </td>
                  <td className="py-2">
                    <button
                      type="button"
                      aria-pressed={inputsFor === index}
                      onClick={() => {
                        setInputsFor(inputsFor === index ? null : index);
                        setSource(null);
                      }}
                      className="rounded-sm border border-line-strong px-2 py-1 text-xs text-ink hover:bg-raised aria-pressed:bg-raised"
                    >
                      Inputs <span className="sr-only">for {period.label}</span>
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {inputsFor !== null ? (
        <InputsTable metric={metric} periodIndex={inputsFor} currency={data.currency} onSource={setSource} />
      ) : null}
      {source ? (
        <SourcePanel cik={cik} title={source.title} factIds={source.factIds} onClose={() => setSource(null)} />
      ) : null}
    </section>
  );
}

function MetricsGrid({
  data,
  selected,
  onSelect,
}: {
  data: CompanyMetrics;
  selected: string;
  onSelect: (metricId: string) => void;
}) {
  const periods = data.periods.map((period, index) => ({ period, index })).reverse();
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm">
        <caption className="sr-only">Financial ratios, {VIEW_LABELS[data.view].toLowerCase()}</caption>
        <thead>
          <tr className="border-b border-line text-faint">
            <th scope="col" className="sticky left-0 bg-panel py-2 pr-4 text-left font-medium">Metric</th>
            {periods.map(({ period }) => (
              <th key={period.label} scope="col" className="py-2 pl-4 text-right font-medium whitespace-nowrap">
                <span className="block text-muted">{period.label}</span>
                <span className="block text-xs font-normal text-faint">{formatDate(period.period_end)}</span>
              </th>
            ))}
          </tr>
        </thead>
        {byCategory(data.metrics).map(([category, metrics]) => (
          <tbody key={category}>
            <tr>
              <th
                scope="colgroup"
                colSpan={periods.length + 1}
                className="sticky left-0 bg-panel pt-4 pb-1 text-left text-xs font-medium text-faint"
              >
                {METRIC_CATEGORY_LABELS[category] ?? category}
              </th>
            </tr>
            {metrics.map((metric) => (
              <tr key={metric.metric_id} className="border-b border-line last:border-b-0">
                <th scope="row" className="sticky left-0 bg-panel py-2 pr-4 text-left font-normal whitespace-nowrap">
                  <span className="inline-flex items-center gap-2">
                    <button
                      type="button"
                      aria-pressed={selected === metric.metric_id}
                      onClick={() => onSelect(metric.metric_id)}
                      className="rounded-sm text-ink underline-offset-4 hover:underline aria-pressed:font-medium aria-pressed:underline"
                    >
                      {metric.display_name}
                    </button>
                    <MetricExplainer metricId={metric.metric_id} displayName={metric.display_name} />
                  </span>
                </th>
                {periods.map(({ period, index }) => {
                  const result = metric.results[index];
                  if (!result) return <td key={period.label} />;
                  const ok = result.status === "ok";
                  return (
                    <td
                      key={period.label}
                      title={ok ? (result.value_exact ?? undefined) : reasonText(result.reason)}
                      className={`py-2 pl-4 text-right whitespace-nowrap ${ok ? "tabular-nums text-ink" : "text-xs text-faint"}`}
                    >
                      {metricCellText(result, metric.display_format, data.currency)}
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

export function CompanyRatios({ cik }: { cik: string }) {
  const [view, setView] = useState<AnalyticsView>("annual");
  const [selected, setSelected] = useState<string | null>(null);
  const query = useCompanyMetrics(cik, view);
  const data = query.data;
  const metric = data?.metrics.find((item) => item.metric_id === selected) ?? data?.metrics[0];

  return (
    <Panel
      title="Financial ratios"
      description="Ratios calculated from the standardized statements with the published formulas. A value that cannot be calculated says why instead of showing zero. Select a metric for its trend and the inputs behind each value."
      actions={<ViewToggle name="ratio-view" value={view} onChange={setView} />}
    >
      {query.isPending ? <LoadingRows label="Loading ratios" rows={8} /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {data && data.periods.length === 0 ? (
        <EmptyNotice title="No periods to calculate">
          No {VIEW_LABELS[view].toLowerCase()} periods have been normalized for this company.
        </EmptyNotice>
      ) : null}
      {data && data.periods.length > 0 && metric ? (
        <>
          <MetricsGrid data={data} selected={metric.metric_id} onSelect={setSelected} />
          <MetricDetail key={`${metric.metric_id}-${view}`} cik={cik} metric={metric} data={data} />
          <p className="mt-4 text-xs text-faint">
            Reporting currency: {data.currency ?? "none"} · Methodology version {data.methodology_version}
          </p>
        </>
      ) : null}
    </Panel>
  );
}
