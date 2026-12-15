/**
 * Centralized, typed API client. Types come from lib/api/schema.d.ts, which is generated from
 * the backend's OpenAPI document (scripts/generate-api-types.sh); never edit them by hand.
 */

import createClient from "openapi-fetch";

import { API_BASE_LABEL, API_BASE_URL } from "@/lib/site";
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
export type CompanySummary = Schemas["CompanySummary"];
export type CompanyPage = Schemas["CompanyPage"];
export type CompanyProfile = Schemas["CompanyProfile"];
export type Filing = Schemas["FilingOut"];
export type FilingPage = Schemas["FilingPage"];
export type NormalizedFact = Schemas["NormalizedFactOut"];
export type FactPage = Schemas["FactPage"];
export type FactLineage = Schemas["FactLineage"];
export type DataQualityReport = Schemas["DataQualityReport"];
export type StatementAvailability = Schemas["StatementAvailability"];
export type StatementKey = Schemas["StatementTable"]["statement"];
export type AnalyticsView = Schemas["StatementTable"]["view"];
export type StatementTable = Schemas["StatementTable"];
export type StatementCell = Schemas["StatementCell"];
export type PeriodOut = Schemas["PeriodOut"];
export type CompanyMetrics = Schemas["CompanyMetrics"];
export type MetricSeries = Schemas["MetricSeries"];
export type MetricResult = Schemas["MetricResultOut"];
export type MetricInputValue = Schemas["MetricInputValueOut"];
export type Comparison = Schemas["Comparison"];
export type AlignmentWarning = Schemas["AlignmentWarning"];
export type DisplayFormat = MetricSeries["display_format"];
export type Security = Schemas["SecurityOut"];
export type PriceCoverage = Schemas["PriceCoverage"];
export type PriceSourceRef = Schemas["PriceSourceRef"];
export type PriceImportRequest = Schemas["PriceImportRequest"];
export type PriceImportResult = Schemas["PriceImportResult"];
export type Portfolio = Schemas["PortfolioOut"];
export type PortfolioInput = Schemas["PortfolioIn"];
export type PortfolioPatch = Schemas["PortfolioPatch"];
export type Transaction = Schemas["TransactionOut"];
export type TransactionInput = Schemas["TransactionIn"];
export type TransactionType = TransactionInput["txn_type"];
export type Holdings = Schemas["Holdings"];
export type Holding = Schemas["HoldingOut"];
export type PortfolioWarning = Schemas["PortfolioWarning"];
export type PortfolioPerformance = Schemas["Performance"];
export type PerformancePoint = Schemas["PerformancePoint"];
export type RateSeriesList = Schemas["RateSeriesList"];
export type RateSeriesCoverage = Schemas["RateSeriesCoverage"];
export type RateImportRequest = Schemas["RateImportRequest"];
export type RateImportResult = Schemas["RateImportResult"];
export type SecurityRisk = Schemas["SecurityRisk"];
export type PortfolioRisk = Schemas["PortfolioRisk"];
export type CorrelationMatrix = Schemas["CorrelationMatrix"];
export type RiskMeasure = Schemas["RiskMeasure"];
export type ReturnMeasures = Schemas["ReturnMeasures"];
export type RiskWindow = Schemas["RiskWindow"];
export type RiskFreeRef = Schemas["RiskFreeRef"];
export type BenchmarkRef = Schemas["BenchmarkRef"];
export type RiskWarning = Schemas["RiskWarning"];
export type ConcentrationOut = Schemas["ConcentrationOut"];
export type ForecastCatalog = Schemas["ForecastCatalog"];
export type ForecastTargetInfo = Schemas["TargetInfo"];
export type ForecastTarget = ForecastTargetInfo["target"];
export type ForecastRunCreate = Schemas["ForecastRunCreate"];
export type ForecastRunSummary = Schemas["ForecastRunSummary"];
export type ForecastRunDetail = Schemas["ForecastRunDetail"];
export type ForecastSeries = Schemas["ForecastSeries"];
export type ForecastEvaluation = Schemas["Evaluation"];
export type ForecastVerdict = ForecastRunSummary["verdict"];
export type ReportCatalog = Schemas["ReportCatalog"];
export type ReportTypeInfo = Schemas["ReportTypeInfo"];
export type ReportCreate = Schemas["ReportCreate"];
export type ReportParams = ReportCreate["params"];
export type ReportFormat = ReportCreate["format"];
export type ReportType = ReportTypeInfo["type"];
export type Report = Schemas["ReportOut"];
export type SecurityRiskQuery = { symbol: string; window: number; benchmark: string };
export type CorrelationQuery = { symbols: string[]; window: number };
export type ComparisonQuery = {
  ciks: string[];
  view: AnalyticsView;
  fiscalYear?: number;
  fiscalPeriod?: "FY" | "Q1" | "Q2" | "Q3" | "Q4";
};

export type CompanySort = "name" | "cik" | "latest_filing_date" | "last_ingested";
export type CompanyQuery = { q?: string; sort: CompanySort; page: number; pageSize: number };
export type FactFilters = {
  metric?: string;
  statement?: NormalizedFact["statement"];
  frequency?: NormalizedFact["frequency"];
  fiscalYear?: number;
  page: number;
  pageSize: number;
};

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
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_LABEL}.`);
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
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_LABEL}.`);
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

export const fetchCompanies = ({ q, sort, page, pageSize }: CompanyQuery) =>
  request(() =>
    api.GET("/api/v1/companies", {
      params: { query: { q: q || undefined, sort, page, page_size: pageSize } },
    }),
  );

export const fetchCompany = (cik: string) =>
  request(() => api.GET("/api/v1/companies/{cik}", { params: { path: { cik } } }));

export const fetchFilings = (cik: string, page: number, pageSize: number, form?: string) =>
  request(() =>
    api.GET("/api/v1/companies/{cik}/filings", {
      params: { path: { cik }, query: { page, page_size: pageSize, form: form || undefined } },
    }),
  );

export const fetchFacts = (cik: string, filters: FactFilters) =>
  request(() =>
    api.GET("/api/v1/companies/{cik}/facts", {
      params: {
        path: { cik },
        query: {
          metric: filters.metric || undefined,
          statement: filters.statement,
          frequency: filters.frequency,
          fiscal_year: filters.fiscalYear,
          page: filters.page,
          page_size: filters.pageSize,
        },
      },
    }),
  );

export const fetchFactLineage = (cik: string, factId: number) =>
  request(() =>
    api.GET("/api/v1/companies/{cik}/facts/{fact_id}/source", {
      params: { path: { cik, fact_id: factId } },
    }),
  );

export const fetchDataQuality = (cik: string) =>
  request(() => api.GET("/api/v1/companies/{cik}/data-quality", { params: { path: { cik } } }));

export const fetchStatement = (cik: string, statement: StatementKey, view: AnalyticsView) =>
  request(() =>
    api.GET("/api/v1/companies/{cik}/statements/{statement}", {
      params: { path: { cik, statement }, query: { view } },
    }),
  );

export const fetchCompanyMetrics = (cik: string, view: AnalyticsView) =>
  request(() =>
    api.GET("/api/v1/companies/{cik}/metrics", { params: { path: { cik }, query: { view } } }),
  );

export const fetchComparison = ({ ciks, view, fiscalYear, fiscalPeriod }: ComparisonQuery) =>
  request(() =>
    api.GET("/api/v1/comparisons", {
      params: {
        query: {
          ciks: ciks.join(","),
          view,
          fiscal_year: fiscalYear,
          fiscal_period: fiscalPeriod,
        },
      },
    }),
  );

// ----------------------------------------------------------------------- Phase 4 (local only)

export const fetchSecurities = () => request(() => api.GET("/api/v1/securities"));

export const importPrices = (body: PriceImportRequest) =>
  request(() => api.POST("/api/v1/prices/imports", { body }));

export const fetchPortfolios = () => request(() => api.GET("/api/v1/portfolios"));

export const fetchPortfolio = (id: number) =>
  request(() =>
    api.GET("/api/v1/portfolios/{portfolio_id}", { params: { path: { portfolio_id: id } } }),
  );

export const createPortfolio = (body: PortfolioInput) =>
  request(() => api.POST("/api/v1/portfolios", { body }));

export const updatePortfolio = (id: number, body: PortfolioPatch) =>
  request(() =>
    api.PATCH("/api/v1/portfolios/{portfolio_id}", {
      params: { path: { portfolio_id: id } },
      body,
    }),
  );

/** DELETE answers 204 with no body, so it is checked by status rather than unwrapped. */
export async function deletePortfolio(id: number): Promise<void> {
  let response: Response;
  let error: unknown;
  try {
    ({ response, error } = await api.DELETE("/api/v1/portfolios/{portfolio_id}", {
      params: { path: { portfolio_id: id } },
    }));
  } catch {
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_LABEL}.`);
  }
  if (response.ok) return;
  if (isProblem(error)) {
    throw new ApiError("http", error.detail ?? error.title, response.status, error);
  }
  throw new ApiError("http", `The API responded with HTTP ${response.status}.`, response.status);
}

export const fetchTransactions = (id: number) =>
  request(() =>
    api.GET("/api/v1/portfolios/{portfolio_id}/transactions", {
      params: { path: { portfolio_id: id }, query: { include_voided: true } },
    }),
  );

export const addTransaction = (id: number, body: TransactionInput) =>
  request(() =>
    api.POST("/api/v1/portfolios/{portfolio_id}/transactions", {
      params: { path: { portfolio_id: id } },
      body,
    }),
  );

export const voidTransaction = (id: number, transactionId: number, reason: string) =>
  request(() =>
    api.POST("/api/v1/portfolios/{portfolio_id}/transactions/{transaction_id}/void", {
      params: { path: { portfolio_id: id, transaction_id: transactionId } },
      body: { reason },
    }),
  );

export const fetchHoldings = (id: number) =>
  request(() =>
    api.GET("/api/v1/portfolios/{portfolio_id}/holdings", {
      params: { path: { portfolio_id: id } },
    }),
  );

export const fetchPerformance = (id: number) =>
  request(() =>
    api.GET("/api/v1/portfolios/{portfolio_id}/performance", {
      params: { path: { portfolio_id: id } },
    }),
  );

// ----------------------------------------------------------------------- Phase 5 (local only)

export const fetchRates = () => request(() => api.GET("/api/v1/reference-rates"));

export const importRates = (body: RateImportRequest) =>
  request(() => api.POST("/api/v1/reference-rates/imports", { body }));

export const fetchSecurityRisk = ({ symbol, window, benchmark }: SecurityRiskQuery) =>
  request(() =>
    api.GET("/api/v1/risk/securities/{symbol}", {
      params: { path: { symbol }, query: { window, benchmark } },
    }),
  );

export const fetchPortfolioRisk = (id: number, window: number) =>
  request(() =>
    api.GET("/api/v1/risk/portfolios/{portfolio_id}", {
      params: { path: { portfolio_id: id }, query: { window } },
    }),
  );

export const fetchCorrelation = ({ symbols, window }: CorrelationQuery) =>
  request(() =>
    api.GET("/api/v1/risk/correlation", {
      params: { query: { symbols: symbols.join(","), window } },
    }),
  );

// ----------------------------------------------------------------------- Phase 6 (local only)

export const fetchForecastCatalog = () => request(() => api.GET("/api/v1/forecasts/models"));

export const fetchForecastRuns = () => request(() => api.GET("/api/v1/forecasts/runs"));

export const fetchForecastRun = (id: number) =>
  request(() => api.GET("/api/v1/forecasts/runs/{run_id}", { params: { path: { run_id: id } } }));

export const createForecastRun = (body: ForecastRunCreate) =>
  request(() => api.POST("/api/v1/forecasts/runs", { body }));

/** DELETE answers 204 with no body, so it is checked by status rather than unwrapped. */
export async function deleteForecastRun(id: number): Promise<void> {
  let response: Response;
  let error: unknown;
  try {
    ({ response, error } = await api.DELETE("/api/v1/forecasts/runs/{run_id}", {
      params: { path: { run_id: id } },
    }));
  } catch {
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_LABEL}.`);
  }
  if (response.ok) return;
  if (isProblem(error)) {
    throw new ApiError("http", error.detail ?? error.title, response.status, error);
  }
  throw new ApiError("http", `The API responded with HTTP ${response.status}.`, response.status);
}

// ----------------------------------------------------------------------- Phase 7 reports

export const fetchReportCatalog = () => request(() => api.GET("/api/v1/reports/types"));

export const fetchReports = () => request(() => api.GET("/api/v1/reports"));

export const createReport = (body: ReportCreate) => request(() => api.POST("/api/v1/reports", { body }));

/** Absolute URL of a stored report's file; the API sends it as an attachment. */
export const reportDownloadUrl = (report: Pick<Report, "download_path">) => `${API_BASE_URL}${report.download_path}`;

/** DELETE answers 204 with no body, so it is checked by status rather than unwrapped. */
export async function deleteReport(id: number): Promise<void> {
  let response: Response;
  let error: unknown;
  try {
    ({ response, error } = await api.DELETE("/api/v1/reports/{report_id}", {
      params: { path: { report_id: id } },
    }));
  } catch {
    throw new ApiError("unreachable", `The FinSight API could not be reached at ${API_BASE_LABEL}.`);
  }
  if (response.ok) return;
  if (isProblem(error)) {
    throw new ApiError("http", error.detail ?? error.title, response.status, error);
  }
  throw new ApiError("http", `The API responded with HTTP ${response.status}.`, response.status);
}
