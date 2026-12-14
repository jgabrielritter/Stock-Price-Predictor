import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import type {
  ApiHealth,
  DatabaseHealth,
  DataSource,
  IngestionRun,
  IngestionRunPage,
} from "@/lib/api/client";

export function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchInterval: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

type Route = { status: number; body: unknown } | "network-error";

/**
 * Stub global fetch with per-path responses (path = URL pathname, e.g. /api/v1/health). A key
 * may start with a method ("POST /api/v1/portfolios"); that key wins over the bare path.
 */
export function stubApi(routes: Record<string, Route>) {
  const fetchMock = vi.fn(async (input: Request | string) => {
    const url = new URL(typeof input === "string" ? input : input.url);
    const method = typeof input === "string" ? "GET" : input.method;
    const route = routes[`${method} ${url.pathname}`] ?? routes[url.pathname];
    if (route === undefined) throw new Error(`Unexpected request in test: ${url.pathname}`);
    if (route === "network-error") throw new TypeError("Failed to fetch");
    const isProblem = route.status >= 400 && typeof route.body === "object" && route.body !== null && "title" in route.body;
    if (route.status === 204) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(route.body), {
      status: route.status,
      headers: { "Content-Type": isProblem ? "application/problem+json" : "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

// Response fixtures shaped by the generated API types. These describe system state only;
// they contain no financial data.

export const apiHealthy: ApiHealth = {
  status: "ok",
  service: "finsight-api",
  version: "0.1.0",
  methodology_version: "0.2",
  environment: "test",
  build_sha: null,
  checked_at: "2026-12-09T12:00:00Z",
  configuration: {
    status: "incomplete",
    issues: [
      {
        setting: "SEC_USER_AGENT",
        severity: "warning",
        message: "Not set.",
        required_for: "SEC EDGAR ingestion (Phase 2)",
      },
    ],
  },
  scope_note: "API process only.",
};

export const databaseHealthy: DatabaseHealth = {
  status: "healthy",
  detail: "Connected, and the schema is at the latest migration.",
  checked_at: "2026-12-09T12:00:00Z",
  database: { configured: true, reachable: true, latency_ms: 2.5, server_version: "16.16", error: null },
  migrations: { current_revision: "0001", head_revision: "0001", up_to_date: true },
};

export const databaseUnavailable: DatabaseHealth = {
  status: "unavailable",
  detail: "The database could not be reached.",
  checked_at: "2026-12-09T12:00:00Z",
  database: { configured: true, reachable: false, latency_ms: null, server_version: null, error: "OperationalError" },
  migrations: { current_revision: null, head_revision: null, up_to_date: null },
};

export const databaseMigrationsPending: DatabaseHealth = {
  ...databaseHealthy,
  status: "migrations_pending",
  detail: "No migrations have been applied to this database.",
  migrations: { current_revision: null, head_revision: "0001", up_to_date: false },
};

export const secSource: DataSource = {
  id: 1,
  code: "sec_edgar",
  provider: "U.S. Securities and Exchange Commission",
  source_name: "SEC EDGAR",
  source_type: "regulatory_filings",
  enabled: false,
  configuration: {
    documentation_url: "https://www.sec.gov/edgar/sec-api-documentation",
    attribution: "Source: U.S. Securities and Exchange Commission, EDGAR",
    required_settings: ["SEC_USER_AGENT"],
  },
  created_at: "2026-12-09T12:00:00Z",
  updated_at: "2026-12-09T12:00:00Z",
  status: {
    ingestion: "ready",
    configuration: "incomplete",
    configuration_messages: ["SEC_USER_AGENT: Not set."],
    data_available: false,
    last_run: null,
    last_successful_run_at: null,
    retrieval_health: "unknown",
    retrieval_health_reason: "No ingestion run has completed yet.",
    last_attempted_retrieval_at: null,
    last_successful_retrieval_at: null,
    record_counts: {
      companies: 0,
      filings: 0,
      raw_facts: 0,
      normalized_facts: 0,
      ticker_map_entries: 0,
    },
    open_validation_issues: { failed: 0, warning: 0, companies_affected: 0 },
    freshness: null,
    recent_errors: [],
  },
};

/** After a partial run over SYNTHETIC fixtures: counts are test values, not SEC data. */
export const secSourceIngested: DataSource = {
  ...secSource,
  enabled: true,
  status: {
    ...secSource.status,
    configuration: "complete",
    configuration_messages: [],
    data_available: true,
    last_run: {
      id: 7,
      status: "partial",
      started_at: "2026-12-01T10:00:00Z",
      completed_at: "2026-12-01T10:05:00Z",
    },
    last_successful_run_at: null,
    retrieval_health: "degraded",
    retrieval_health_reason: "The latest completed run was partial.",
    last_attempted_retrieval_at: "2026-12-01T10:04:00Z",
    last_successful_retrieval_at: "2026-12-01T10:04:00Z",
    record_counts: {
      companies: 3,
      filings: 12,
      raw_facts: 52,
      normalized_facts: 61,
      ticker_map_entries: 4,
    },
    open_validation_issues: { failed: 2, warning: 5, companies_affected: 2 },
    freshness: {
      max_age_days: 7,
      stale_companies: 0,
      companies_without_facts: 1,
      newest_facts_retrieved_at: "2026-12-01T10:04:00Z",
      oldest_facts_retrieved_at: "2026-12-01T10:03:00Z",
      latest_period_end: "2024-09-28",
    },
    recent_errors: [
      {
        run_id: 7,
        status: "partial",
        completed_at: "2026-12-01T10:05:00Z",
        error_summary: "9990000003: SEC has no companyfacts (XBRL financial data) for this CIK (HTTP 404).",
      },
    ],
  },
};

/** An ingestion run with every Phase 2 counter; override fields per test. */
export function makeRun(overrides: Partial<IngestionRun> = {}): IngestionRun {
  return {
    id: 7,
    data_source_id: 1,
    data_source_code: "sec_edgar",
    run_type: "company_ingest",
    status: "partial",
    started_at: "2026-12-01T10:00:00Z",
    completed_at: "2026-12-01T10:05:00Z",
    duration_seconds: 300,
    records_processed: 1200,
    records_failed: 3,
    error_summary: null,
    execution_metadata: {},
    companies_processed: 3,
    companies_failed: 0,
    filings_processed: 12,
    raw_facts_retrieved: 53,
    raw_facts_inserted: 52,
    normalized_facts_created: 61,
    records_skipped: 1,
    validation_warnings: 5,
    validation_failures: 2,
    api_requests: 6,
    ...overrides,
  };
}

export const emptyRuns: IngestionRunPage = { page: 1, page_size: 20, total: 0, items: [] };

export const databaseUnavailableProblem = {
  type: "urn:finsight:problem:database-unavailable",
  title: "Database unavailable",
  status: 503,
  detail: "The database could not be reached or rejected the request.",
  instance: "/api/v1/data-sources",
  request_id: "abc",
};

export const healthyRoutes = {
  "/api/v1/health": { status: 200, body: apiHealthy },
  "/api/v1/health/database": { status: 200, body: databaseHealthy },
  "/api/v1/data-sources": { status: 200, body: { items: [secSource] } },
  "/api/v1/pipeline/runs": { status: 200, body: emptyRuns },
} as const;
