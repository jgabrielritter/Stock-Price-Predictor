import type { ReactNode } from "react";

import { ApiError } from "@/lib/api/client";

export function LoadingRows({ rows = 3, label }: { rows?: number; label: string }) {
  return (
    <div role="status" aria-live="polite" className="space-y-2">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} aria-hidden className="h-5 animate-pulse rounded-sm bg-raised" />
      ))}
    </div>
  );
}

function describeError(error: unknown): { title: string; detail: string } {
  if (error instanceof ApiError) {
    if (error.kind === "unreachable") {
      return {
        title: "API unreachable",
        detail: `${error.message} Check that the backend is running.`,
      };
    }
    return {
      title: error.problem?.title ?? `Request failed (HTTP ${error.status ?? "unknown"})`,
      detail: error.message,
    };
  }
  return { title: "Request failed", detail: "An unexpected error occurred." };
}

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { title, detail } = describeError(error);
  return (
    <div role="alert" className="rounded-sm border border-fail/40 bg-fail/5 px-4 py-3">
      <p className="text-sm font-semibold text-fail">{title}</p>
      {detail !== title ? <p className="mt-1 text-sm text-muted">{detail}</p> : null}
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyNotice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-sm border border-dashed border-line-strong px-4 py-6">
      <p className="text-sm font-semibold text-ink">{title}</p>
      <div className="mt-1 max-w-prose text-sm text-muted">{children}</div>
    </div>
  );
}
