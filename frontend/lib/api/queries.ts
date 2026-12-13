"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import {
  type AnalyticsView,
  type CompanyQuery,
  type ComparisonQuery,
  type StatementKey,
  type FactFilters,
  fetchApiHealth,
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
