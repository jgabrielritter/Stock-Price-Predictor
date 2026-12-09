import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import type { ApiHealth, DatabaseHealth, DataSource, IngestionRunPage } from "@/lib/api/client";

export function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchInterval: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

type Route = { status: number; body: unknown } | "network-error";

/** Stub global fetch with per-path responses (path = URL pathname, e.g. /api/v1/health). */
export function stubApi(routes: Record<string, Route>) {
  const fetchMock = vi.fn(async (input: Request | string) => {
    const url = new URL(typeof input === "string" ? input : input.url);
    const route = routes[url.pathname];
    if (route === undefined) throw new Error(`Unexpected request in test: ${url.pathname}`);
    if (route === "network-error") throw new TypeError("Failed to fetch");
    const isProblem = route.status >= 400 && typeof route.body === "object" && route.body !== null && "title" in route.body;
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
  methodology_version: "0.1",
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
    ingestion: "not_implemented",
    configuration: "incomplete",
    configuration_messages: ["SEC_USER_AGENT: Not set."],
    data_available: false,
    last_run: null,
    last_successful_run_at: null,
  },
};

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
