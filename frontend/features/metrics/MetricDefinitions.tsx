"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import type { MetricDefinition } from "@/lib/api/client";
import { useMetricDefinitions } from "@/lib/api/queries";
import { DOCS_BASE_URL } from "@/lib/site";

const CATEGORY_LABELS: Record<MetricDefinition["category"], string> = {
  profitability: "Profitability",
  liquidity: "Liquidity",
  leverage: "Leverage",
  efficiency: "Efficiency",
  growth: "Growth",
  cash_flow: "Cash flow",
};

export const BASIS_LABELS: Record<MetricDefinition["required_inputs"][number]["basis"], string> = {
  period: "for the period",
  period_end: "at period end",
  average_balance: "average of opening and closing",
  prior_period: "comparable prior period",
};

export function methodologyUrl(reference: string): string {
  const anchor = reference.split("#")[1] ?? "";
  return `${DOCS_BASE_URL}/FINANCIAL_METHODOLOGY.md#${anchor}`;
}

function DefinitionDetail({ definition }: { definition: MetricDefinition }) {
  return (
    <div className="grid gap-5 pb-4 text-sm md:grid-cols-2">
      <div className="space-y-4">
        <div>
          <h4 className="font-medium text-ink">Formula</h4>
          <p className="mt-1 leading-relaxed text-ink">{definition.formula}</p>
          <p className="mt-1 text-faint">{definition.unit_description}</p>
        </div>
        <div>
          <h4 className="font-medium text-ink">Inputs</h4>
          <ul className="mt-1 space-y-1 text-muted">
            {definition.required_inputs.map((input) => (
              <li key={`${input.line_item}-${input.basis}`}>
                {input.display_name}, {BASIS_LABELS[input.basis]}
                {input.optional ? " (optional)" : ""}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="space-y-4">
        <div>
          <h4 className="font-medium text-ink">How it is calculated</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-muted">
            {definition.calculation_notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="font-medium text-ink">Limitations</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-muted">
            {definition.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        </div>
        <a
          href={methodologyUrl(definition.methodology_reference)}
          target="_blank"
          rel="noreferrer"
          className="inline-block rounded-sm text-ok-soft underline-offset-4 hover:underline"
        >
          Read the methodology section
        </a>
      </div>
    </div>
  );
}

export function MetricDefinitions() {
  const query = useMetricDefinitions();
  const [open, setOpen] = useState<string | null>(null);

  return (
    <Panel
      title="Metric definitions"
      description="How each ratio is calculated. Definitions only; values for an ingested company are on its page and in Comparisons."
    >
      {query.isPending ? <LoadingRows rows={5} label="Loading metric definitions" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data ? (
        <ul className="divide-y divide-line">
          {query.data.items.map((definition) => {
            const expanded = open === definition.id;
            const panelId = `metric-${definition.id}`;
            return (
              <li key={definition.id}>
                <button
                  type="button"
                  aria-expanded={expanded}
                  aria-controls={panelId}
                  onClick={() => setOpen(expanded ? null : definition.id)}
                  className="flex w-full flex-wrap items-baseline justify-between gap-x-4 gap-y-1 rounded-sm py-3 text-left hover:bg-raised/50"
                >
                  <span className="font-medium text-ink">{definition.display_name}</span>
                  <span className="text-sm text-faint">{CATEGORY_LABELS[definition.category]}</span>
                  <span className="w-full text-sm text-muted">{definition.description}</span>
                </button>
                {expanded ? (
                  <div id={panelId}>
                    <DefinitionDetail definition={definition} />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
      {query.data ? (
        <p className="mt-4 text-xs text-faint">Methodology version {query.data.methodology_version}</p>
      ) : null}
    </Panel>
  );
}
