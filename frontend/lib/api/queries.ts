"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type AnalyticsView,
  type CompanyQuery,
  type ComparisonQuery,
  type StatementKey,
  type FactFilters,
  type PortfolioInput,
  type PortfolioPatch,
  type PriceImportRequest,
  type TransactionInput,
  type CorrelationQuery,
  type RateImportRequest,
  type SecurityRiskQuery,
  type ForecastRunCreate,
  type ReportCreate,
  addTransaction,
  createForecastRun,
  createReport,
  deleteForecastRun,
  deleteReport,
  fetchForecastCatalog,
  fetchForecastRun,
  fetchForecastRuns,
  fetchReportCatalog,
  fetchReports,
  fetchCorrelation,
  fetchPortfolioRisk,
  fetchRates,
  fetchSecurityRisk,
  importRates,
  createPortfolio,
  deletePortfolio,
  fetchApiHealth,
  fetchHoldings,
  fetchPerformance,
  fetchPortfolio,
  fetchPortfolios,
  fetchSecurities,
  fetchTransactions,
  importPrices,
  updatePortfolio,
  voidTransaction,
  fetchCompanies,
  fetchCompany,
  fetchCompanyMetrics,
  fetchComparison,
  fetchDataQuality,
  fetchDataSources,
  fetchDatabaseHealth,
  fetchFactLineage,
  fetchFacts,
  fetchFilings,
  fetchMetricDefinitions,
  fetchPipelineRuns,
  fetchStatement,
} from "./client";

const STATUS_REFRESH_MS = 30_000;

export const queryKeys = {
  apiHealth: ["health", "api"] as const,
  databaseHealth: ["health", "database"] as const,
  metricDefinitions: ["metrics", "definitions"] as const,
  dataSources: ["data-sources"] as const,
  pipelineRuns: (page: number, pageSize: number) => ["pipeline", "runs", page, pageSize] as const,
  companies: (query: CompanyQuery) => ["companies", query] as const,
  company: (cik: string) => ["company", cik] as const,
  filings: (cik: string, page: number, pageSize: number, form?: string) =>
    ["company", cik, "filings", page, pageSize, form ?? ""] as const,
  facts: (cik: string, filters: FactFilters) => ["company", cik, "facts", filters] as const,
  factLineage: (cik: string, factId: number) => ["company", cik, "lineage", factId] as const,
  dataQuality: (cik: string) => ["company", cik, "data-quality"] as const,
  statement: (cik: string, statement: StatementKey, view: AnalyticsView) =>
    ["company", cik, "statement", statement, view] as const,
  companyMetrics: (cik: string, view: AnalyticsView) => ["company", cik, "metrics", view] as const,
  comparison: (query: ComparisonQuery) => ["comparison", query] as const,
  securities: ["securities"] as const,
  portfolios: ["portfolios"] as const,
  portfolio: (id: number) => ["portfolio", id] as const,
  transactions: (id: number) => ["portfolio", id, "transactions"] as const,
  holdings: (id: number) => ["portfolio", id, "holdings"] as const,
  performance: (id: number) => ["portfolio", id, "performance"] as const,
  portfolioRisk: (id: number, window: number) => ["portfolio", id, "risk", window] as const,
  rates: ["reference-rates"] as const,
  securityRisk: (query: SecurityRiskQuery) => ["risk", "security", query] as const,
  correlation: (query: CorrelationQuery) => ["risk", "correlation", query] as const,
  forecastCatalog: ["forecasts", "models"] as const,
  forecastRuns: ["forecasts", "runs"] as const,
  forecastRun: (id: number) => ["forecasts", "runs", id] as const,
  reportCatalog: ["reports", "types"] as const,
  reports: ["reports", "list"] as const,
};

export const useApiHealth = () =>
  useQuery({
    queryKey: queryKeys.apiHealth,
    queryFn: fetchApiHealth,
    refetchInterval: STATUS_REFRESH_MS,
  });

export const useDatabaseHealth = () =>
  useQuery({
    queryKey: queryKeys.databaseHealth,
    queryFn: fetchDatabaseHealth,
    refetchInterval: STATUS_REFRESH_MS,
  });

export const useMetricDefinitions = () =>
  useQuery({
    queryKey: queryKeys.metricDefinitions,
    queryFn: fetchMetricDefinitions,
    staleTime: Infinity,
  });

export const useDataSources = () =>
  useQuery({
    queryKey: queryKeys.dataSources,
    queryFn: fetchDataSources,
    refetchInterval: STATUS_REFRESH_MS,
  });

export const usePipelineRuns = (page = 1, pageSize = 20) =>
  useQuery({
    queryKey: queryKeys.pipelineRuns(page, pageSize),
    queryFn: () => fetchPipelineRuns(page, pageSize),
  });

export const useCompanies = (query: CompanyQuery) =>
  useQuery({
    queryKey: queryKeys.companies(query),
    queryFn: () => fetchCompanies(query),
    placeholderData: keepPreviousData,
  });

export const useCompany = (cik: string) =>
  useQuery({ queryKey: queryKeys.company(cik), queryFn: () => fetchCompany(cik) });

export const useFilings = (cik: string, page: number, pageSize: number, form?: string) =>
  useQuery({
    queryKey: queryKeys.filings(cik, page, pageSize, form),
    queryFn: () => fetchFilings(cik, page, pageSize, form),
    placeholderData: keepPreviousData,
  });

export const useFacts = (cik: string, filters: FactFilters) =>
  useQuery({
    queryKey: queryKeys.facts(cik, filters),
    queryFn: () => fetchFacts(cik, filters),
    placeholderData: keepPreviousData,
  });

export const useFactLineage = (cik: string, factId: number | null) =>
  useQuery({
    queryKey: queryKeys.factLineage(cik, factId ?? 0),
    queryFn: () => fetchFactLineage(cik, factId ?? 0),
    enabled: factId !== null,
  });

export const useDataQuality = (cik: string) =>
  useQuery({ queryKey: queryKeys.dataQuality(cik), queryFn: () => fetchDataQuality(cik) });

export const useStatement = (cik: string, statement: StatementKey, view: AnalyticsView) =>
  useQuery({
    queryKey: queryKeys.statement(cik, statement, view),
    queryFn: () => fetchStatement(cik, statement, view),
    placeholderData: keepPreviousData,
  });

export const useCompanyMetrics = (cik: string, view: AnalyticsView) =>
  useQuery({
    queryKey: queryKeys.companyMetrics(cik, view),
    queryFn: () => fetchCompanyMetrics(cik, view),
    placeholderData: keepPreviousData,
  });

/** Disabled until at least two companies are chosen. */
export const useComparison = (query: ComparisonQuery) =>
  useQuery({
    queryKey: queryKeys.comparison(query),
    queryFn: () => fetchComparison(query),
    enabled: query.ciks.length >= 2,
    placeholderData: keepPreviousData,
  });

// ----------------------------------------------------------------------- Phase 4 (local only)

export const useSecurities = () =>
  useQuery({ queryKey: queryKeys.securities, queryFn: fetchSecurities });

export const usePortfolios = () =>
  useQuery({ queryKey: queryKeys.portfolios, queryFn: fetchPortfolios });

export const usePortfolio = (id: number) =>
  useQuery({ queryKey: queryKeys.portfolio(id), queryFn: () => fetchPortfolio(id), enabled: id > 0 });

export const useTransactions = (id: number) =>
  useQuery({ queryKey: queryKeys.transactions(id), queryFn: () => fetchTransactions(id), enabled: id > 0 });

export const useHoldings = (id: number) =>
  useQuery({ queryKey: queryKeys.holdings(id), queryFn: () => fetchHoldings(id), enabled: id > 0 });

export const usePerformance = (id: number) =>
  useQuery({ queryKey: queryKeys.performance(id), queryFn: () => fetchPerformance(id), enabled: id > 0 });

/**
 * Anything priced or valued may change after a price import or a ledger change. The refetches
 * run in the background: the mutation counts as done once the server has stored the change, so a
 * form can clear itself at once instead of after the slowest refetch (risk), when the owner may
 * already be typing the next entry.
 */
function useInvalidateValuations() {
  const client = useQueryClient();
  return () => {
    for (const queryKey of [queryKeys.securities, queryKeys.portfolios, ["portfolio"], queryKeys.dataSources, ["risk"]]) {
      void client.invalidateQueries({ queryKey });
    }
  };
}

export const useImportPrices = () => {
  const invalidate = useInvalidateValuations();
  return useMutation({
    mutationFn: (body: PriceImportRequest) => importPrices(body),
    onSuccess: invalidate,
  });
};

export const useCreatePortfolio = () => {
  const invalidate = useInvalidateValuations();
  return useMutation({
    mutationFn: (body: PortfolioInput) => createPortfolio(body),
    onSuccess: invalidate,
  });
};

export const useUpdatePortfolio = (id: number) => {
  const invalidate = useInvalidateValuations();
  return useMutation({
    mutationFn: (body: PortfolioPatch) => updatePortfolio(id, body),
    onSuccess: invalidate,
  });
};

export const useDeletePortfolio = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deletePortfolio(id),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.portfolios }),
  });
};

export const useAddTransaction = (id: number) => {
  const invalidate = useInvalidateValuations();
  return useMutation({
    mutationFn: (body: TransactionInput) => addTransaction(id, body),
    onSuccess: invalidate,
  });
};

export const useVoidTransaction = (id: number) => {
  const invalidate = useInvalidateValuations();
  return useMutation({
    mutationFn: ({ transactionId, reason }: { transactionId: number; reason: string }) =>
      voidTransaction(id, transactionId, reason),
    onSuccess: invalidate,
  });
};

// ----------------------------------------------------------------------- Phase 5 (local only)

export const useRates = () => useQuery({ queryKey: queryKeys.rates, queryFn: fetchRates });

export const useSecurityRisk = (query: SecurityRiskQuery) =>
  useQuery({
    queryKey: queryKeys.securityRisk(query),
    queryFn: () => fetchSecurityRisk(query),
    enabled: query.symbol.length > 0,
    placeholderData: keepPreviousData,
  });

export const usePortfolioRisk = (id: number, window: number) =>
  useQuery({
    queryKey: queryKeys.portfolioRisk(id, window),
    queryFn: () => fetchPortfolioRisk(id, window),
    enabled: id > 0,
    placeholderData: keepPreviousData,
  });

export const useCorrelation = (query: CorrelationQuery) =>
  useQuery({
    queryKey: queryKeys.correlation(query),
    queryFn: () => fetchCorrelation(query),
    enabled: query.symbols.length >= 2,
    placeholderData: keepPreviousData,
  });

export const useImportRates = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RateImportRequest) => importRates(body),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: queryKeys.rates }),
        client.invalidateQueries({ queryKey: ["risk"] }),
        client.invalidateQueries({ queryKey: ["portfolio"] }),
        client.invalidateQueries({ queryKey: queryKeys.dataSources }),
      ]),
  });
};

// ----------------------------------------------------------------------- Phase 6 (local only)

export const useForecastCatalog = () =>
  useQuery({ queryKey: queryKeys.forecastCatalog, queryFn: fetchForecastCatalog, staleTime: Infinity });

export const useForecastRuns = () =>
  useQuery({ queryKey: queryKeys.forecastRuns, queryFn: fetchForecastRuns });

export const useForecastRun = (id: number) =>
  useQuery({ queryKey: queryKeys.forecastRun(id), queryFn: () => fetchForecastRun(id), enabled: id > 0 });

export const useCreateForecastRun = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ForecastRunCreate) => createForecastRun(body),
    onSuccess: (run) => {
      client.setQueryData(queryKeys.forecastRun(run.id), run);
      void client.invalidateQueries({ queryKey: queryKeys.forecastRuns, exact: true });
    },
  });
};

export const useDeleteForecastRun = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteForecastRun(id),
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: queryKeys.forecastRun(id) });
      return client.invalidateQueries({ queryKey: queryKeys.forecastRuns, exact: true });
    },
  });
};

export const useReportCatalog = () =>
  useQuery({ queryKey: queryKeys.reportCatalog, queryFn: fetchReportCatalog, staleTime: Infinity });

export const useReports = (enabled = true) =>
  useQuery({ queryKey: queryKeys.reports, queryFn: fetchReports, enabled });

export const useCreateReport = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ReportCreate) => createReport(body),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.reports, exact: true }),
  });
};

export const useDeleteReport = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteReport(id),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.reports, exact: true }),
  });
};
