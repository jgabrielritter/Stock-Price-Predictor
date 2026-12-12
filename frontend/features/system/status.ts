/**
 * Pure mappings from API answers to display states. Infrastructure health and financial-data
 * availability are derived separately: a healthy API never implies that data exists.
 */

import type { Tone } from "@/components/ui/StatusIndicator";
import { ApiError, type ApiHealth, type DatabaseHealth, type DataSource } from "@/lib/api/client";

export type DisplayStatus = { tone: Tone; label: string };

type QueryLike<T> = { data?: T; error: unknown; isPending: boolean };

export function apiStatus(query: QueryLike<ApiHealth>): DisplayStatus {
  if (query.data) return { tone: "ok", label: "Online" };
  if (query.isPending) return { tone: "pending", label: "Checking" };
  if (query.error instanceof ApiError && query.error.kind === "http") {
    return { tone: "fail", label: `Error (HTTP ${query.error.status ?? "?"})` };
  }
  return { tone: "fail", label: "Unreachable" };
}

const DATABASE_LABELS: Record<DatabaseHealth["status"], DisplayStatus> = {
  healthy: { tone: "ok", label: "Healthy" },
  migrations_pending: { tone: "warn", label: "Migrations pending" },
  schema_mismatch: { tone: "fail", label: "Schema mismatch" },
  unavailable: { tone: "fail", label: "Unavailable" },
  not_configured: { tone: "fail", label: "Not configured" },
};

export function databaseStatus(query: QueryLike<DatabaseHealth>): DisplayStatus {
  if (query.data) return DATABASE_LABELS[query.data.status];
  if (query.isPending) return { tone: "pending", label: "Checking" };
  if (query.error instanceof ApiError && query.error.kind === "unreachable") {
    return { tone: "fail", label: "Unknown (API unreachable)" };
  }
  return { tone: "fail", label: "Unknown (API error)" };
}

export function financialDataStatus(query: QueryLike<{ items: DataSource[] }>): DisplayStatus {
  if (query.isPending && !query.data) return { tone: "pending", label: "Checking" };
  if (!query.data) return { tone: "fail", label: "Unknown" };
  const withData = query.data.items.filter((source) => source.status.data_available);
  if (withData.length === 0) return { tone: "planned", label: "None ingested yet" };
  return { tone: "ok", label: `${withData.length} source${withData.length === 1 ? "" : "s"} with data` };
}

/** Ingestion state of a source. A built, enabled source is only "ready" once configured. */
export function ingestionLabel(status: DataSource["status"]): DisplayStatus {
  switch (status.ingestion) {
    case "ready":
      return status.configuration === "complete"
        ? { tone: "ok", label: "Ingestion ready" }
        : { tone: "warn", label: "Ingestion needs configuration" };
    case "disabled":
      return { tone: "warn", label: "Ingestion disabled" };
    case "not_implemented":
      return { tone: "planned", label: "Ingestion not built yet" };
  }
}

const HEALTH: Record<DataSource["status"]["retrieval_health"], DisplayStatus> = {
  unknown: { tone: "planned", label: "No completed run" },
  ok: { tone: "ok", label: "Healthy" },
  degraded: { tone: "warn", label: "Degraded" },
  failing: { tone: "fail", label: "Failing" },
};

export function retrievalHealthLabel(health: DataSource["status"]["retrieval_health"]): DisplayStatus {
  return HEALTH[health];
}
