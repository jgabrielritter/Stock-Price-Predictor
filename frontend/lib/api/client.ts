/**
 * Centralized, typed API client. Types come from lib/api/schema.d.ts, which is generated from
 * the backend's OpenAPI document (scripts/generate-api-types.sh); never edit them by hand.
 */

import createClient from "openapi-fetch";

import { API_BASE_URL } from "@/lib/site";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type ApiHealth = Schemas["ApiHealth"];
export type DatabaseHealth = Schemas["DatabaseHealth"];
export type MetricDefinition = Schemas["MetricDefinitionOut"];
export type MetricDefinitionList = Schemas["MetricDefinitionList"];
export type DataSource = Schemas["DataSourceOut"];
export type IngestionRun = Schemas["IngestionRunOut"];
export type IngestionRunPage = Schemas["IngestionRunPage"];
export type Problem = Schemas["Problem"];

export const api = createClient<paths>({
  baseUrl: API_BASE_URL,
  // Resolve fetch at call time so tests can stub the global.
  fetch: (request) => globalThis.fetch(request),
});

/** Why a request failed: the API could not be reached, or it answered with an error. */
export class ApiError extends Error {
  constructor(
    readonly kind: "unreachable" | "http",
    message: string,
    readonly status?: number,
    readonly problem?: Problem,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isProblem(value: unknown): value is Problem {
  return typeof value === "object" && value !== null && "title" in value && "status" in value;
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Unwrap an openapi-fetch result, converting failures into ApiError. */
export async function request<T>(call: () => Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await call();
  } catch {
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_URL}.`);
  }
  if (result.data !== undefined) return result.data;
  const { error, response } = result;
  if (isProblem(error)) {
    throw new ApiError("http", error.detail ?? error.title, response.status, error);
  }
  throw new ApiError("http", `The API responded with HTTP ${response.status}.`, response.status);
}

export const fetchApiHealth = () => request(() => api.GET("/api/v1/health"));

/** The database health endpoint answers 503 with a full DatabaseHealth body when unhealthy. */
export async function fetchDatabaseHealth(): Promise<DatabaseHealth> {
  const call = () => api.GET("/api/v1/health/database");
  let result: Awaited<ReturnType<typeof call>>;
  try {
    result = await call();
  } catch {
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_URL}.`);
  }
  if (result.data) return result.data;
  if (result.error && "status" in result.error && "database" in result.error) return result.error;
  throw new ApiError(
    "http",
    `The API responded with HTTP ${result.response.status}.`,
    result.response.status,
  );
}

export const fetchMetricDefinitions = () => request(() => api.GET("/api/v1/metrics/definitions"));

export const fetchDataSources = () => request(() => api.GET("/api/v1/data-sources"));

export const fetchPipelineRuns = (page: number, pageSize: number) =>
  request(() =>
    api.GET("/api/v1/pipeline/runs", { params: { query: { page, page_size: pageSize } } }),
  );
