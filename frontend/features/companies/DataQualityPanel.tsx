"use client";

import { Panel } from "@/components/ui/Panel";
import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { useDataQuality } from "@/lib/api/queries";
import { formatCount, formatPercent } from "@/lib/format";

import { checkTone } from "./labels";

const UNMAPPED_SHOWN = 15;

export function DataQualityPanel({ cik }: { cik: string }) {
  const query = useDataQuality(cik);
  return (
    <Panel
      title="Data quality"
      description="Validation results from the latest ingestion, and SEC concepts that are stored but not mapped to a standardized metric."
    >
      {query.isPending ? <LoadingRows label="Loading data quality" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.data ? (
        <div className="space-y-5 text-sm">
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-faint">Metric coverage</dt>
              <dd className="mt-1 text-ink">{formatPercent(query.data.completeness)}</dd>
            </div>
            <div>
              <dt className="text-faint">Raw SEC facts stored</dt>
              <dd className="mt-1 text-ink">
                {formatCount(query.data.raw_fact_count)} ({formatCount(query.data.unmapped_raw_fact_count)} unmapped)
              </dd>
            </div>
            <div>
              <dt className="text-faint">Normalized observations</dt>
              <dd className="mt-1 text-ink">{formatCount(query.data.normalized_fact_count)}</dd>
            </div>
            <div>
              <dt className="text-faint">Valid / warning / invalid</dt>
              <dd className="mt-1 text-ink">
                {formatCount(query.data.observation_status.valid ?? 0)} /{" "}
                {formatCount(query.data.observation_status.warning ?? 0)} /{" "}
                {formatCount(query.data.observation_status.invalid ?? 0)}
              </dd>
            </div>
          </dl>

          {query.data.notes.length > 0 ? (
            <ul className="space-y-1 rounded-sm border border-warn/30 bg-warn/5 px-4 py-3 text-muted">
              {query.data.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          ) : null}

          {query.data.missing_metrics.length > 0 ? (
            <p className="text-muted">
              Not reported: {query.data.missing_metrics.join(", ").replaceAll("_", " ")}.
            </p>
          ) : null}

          <section aria-label="Validation results">
            <h3 className="font-medium text-ink">Validation results</h3>
            {query.data.validation_results.length === 0 ? (
              <p className="mt-1 text-muted">No validation results recorded for this company.</p>
            ) : (
              <ul className="mt-2 divide-y divide-line">
                {query.data.validation_results.map((result) => (
                  <li key={result.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2">
                    <StatusIndicator tone={checkTone(result.status)} label={result.status} />
                    <code className="font-mono text-xs text-faint">{result.validation_type}</code>
                    <span className="text-muted">{result.message}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-label="Unmapped concepts">
            <h3 className="font-medium text-ink">
              Concepts not mapped ({formatCount(query.data.unmapped_concept_total)})
            </h3>
            <p className="mt-1 text-muted">
              These SEC facts are stored unaltered but are not used by a standardized metric. Excluded
              concepts were reviewed and deliberately left out; unmapped ones have no mapping yet.
            </p>
            {query.data.unmapped_concepts.length > 0 ? (
              <ul className="mt-2 space-y-1">
                {query.data.unmapped_concepts.slice(0, UNMAPPED_SHOWN).map((concept) => (
                  <li key={`${concept.taxonomy}:${concept.concept}`} className="text-muted">
                    <code className="font-mono text-xs text-ink">
                      {concept.taxonomy}:{concept.concept}
                    </code>{" "}
                    · {concept.status} · {formatCount(concept.fact_count)} facts
                    {concept.reason ? ` · ${concept.reason}` : ""}
                  </li>
                ))}
              </ul>
            ) : null}
          </section>
          <p className="text-xs text-faint">
            Mapping version {query.data.mapping_version} · normalization version{" "}
            {query.data.normalization_version}
          </p>
        </div>
      ) : null}
    </Panel>
  );
}
