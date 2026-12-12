"use client";

import { useEffect, useRef } from "react";

import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { useFactLineage } from "@/lib/api/queries";
import { formatDate, formatExact, formatFactValue } from "@/lib/format";

import { derivationLabel, fiscalLabel, periodLabel } from "./labels";

/** One normalized fact with the original SEC facts and filings behind it. */
function FactLineageDetails({ cik, factId }: { cik: string; factId: number }) {
  const query = useFactLineage(cik, factId);
  if (query.isPending) return <LoadingRows label="Loading source facts" />;
  if (query.isError) return <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />;

  const { fact } = query.data;
  return (
    <article aria-label={`${fact.metric_display_name}, ${fiscalLabel(fact)}`} className="space-y-3 text-sm">
      <h4 className="font-medium text-ink">
        {fact.metric_display_name}, {fiscalLabel(fact)}:{" "}
        <span className="tabular-nums">{formatFactValue(fact.value, fact.unit)}</span>
      </h4>
      <p className="text-muted">
        {periodLabel(fact)} · {derivationLabel(fact.derivation)}
      </p>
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
    </article>
  );
}

type SourcePanelProps = {
  cik: string;
  title: string;
  description?: string;
  factIds: readonly number[];
  onClose: () => void;
};

/**
 * The lineage view for a displayed value: every normalized fact behind it (four for a trailing
 * twelve months value), each with its SEC concept, published value and filing. Focus moves to
 * the heading when it opens so keyboard and screen reader users land on it.
 */
export function SourcePanel({ cik, title, description, factIds, onClose }: SourcePanelProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [title]);
  return (
    <section
      aria-label="Source of the selected value"
      className="mt-4 rounded-sm border border-line-strong bg-raised/40 px-4 py-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 ref={heading} tabIndex={-1} className="text-sm font-semibold text-ink outline-none">
            {title}
          </h3>
          {description ? <p className="mt-1 text-sm text-muted">{description}</p> : null}
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
        >
          Close source
        </button>
      </div>
      {factIds.length === 0 ? (
        <p className="mt-3 text-sm text-muted">No reported facts are behind this value.</p>
      ) : (
        <div className="mt-4 space-y-6">
          {factIds.map((factId) => (
            <FactLineageDetails key={factId} cik={cik} factId={factId} />
          ))}
        </div>
      )}
    </section>
  );
}
