"use client";

import { useId, useState, type FormEvent } from "react";

import { WriteErrors } from "@/features/portfolios/fields";
import { writeErrorLines } from "@/features/portfolios/labels";
import { reportDownloadUrl, type Report, type ReportFormat, type ReportParams } from "@/lib/api/client";
import { useCreateReport } from "@/lib/api/queries";

import { FORMAT_LABELS, FORMATS, formatBytes } from "./labels";

/** The download link and notices for a report that was just generated. */
export function ReportReady({ report }: { report: Report }) {
  return (
    <div role="status" className="space-y-1 text-sm">
      <p className="text-muted">
        Ready:{" "}
        <a href={reportDownloadUrl(report)} download={report.file_name} className="text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
          Download {FORMAT_LABELS[report.file_format]} ({formatBytes(report.size_bytes)})
        </a>
      </p>
      {report.notices.map((notice) => (
        <p key={notice} className="max-w-prose text-xs text-warn">
          {notice}
        </p>
      ))}
    </div>
  );
}

/**
 * Generates a stored report for what the page shows, in the chosen format. The file is built
 * by the API from the same calculations as the page, so its values match it.
 */
export function ExportMenu({ params, label }: { params: ReportParams; label: string }) {
  const id = useId();
  const create = useCreateReport();
  const [format, setFormat] = useState<ReportFormat>("xlsx");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    create.mutate({ format, params });
  }

  return (
    <div className="min-w-0 space-y-2">
      <form onSubmit={submit} aria-label={label} className="flex flex-wrap items-end gap-2">
        <div>
          <label htmlFor={`${id}-format`} className="block text-xs text-faint">
            Format
          </label>
          <select
            id={`${id}-format`}
            value={format}
            onChange={(event) => {
              setFormat(event.target.value as ReportFormat);
              create.reset();
            }}
            className="mt-1 rounded-sm border border-line-strong bg-base px-2 py-1 text-sm text-ink"
          >
            {FORMATS.map((f) => (
              <option key={f} value={f}>
                {FORMAT_LABELS[f]}
              </option>
            ))}
          </select>
        </div>
        <button
          type="submit"
          disabled={create.isPending}
          aria-busy={create.isPending || undefined}
          className="rounded-sm border border-line-strong px-3 py-1 text-sm text-ink hover:bg-raised disabled:cursor-wait disabled:opacity-60"
        >
          {create.isPending ? "Exporting…" : label}
        </button>
      </form>
      {create.data ? <ReportReady report={create.data} /> : null}
      {create.isError ? <WriteErrors title="The report was not generated" lines={writeErrorLines(create.error)} /> : null}
    </div>
  );
}
