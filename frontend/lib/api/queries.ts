"use client";

import { useQuery } from "@tanstack/react-query";

import {
  fetchApiHealth,
  fetchDataSources,
  fetchDatabaseHealth,
  fetchMetricDefinitions,
  fetchPipelineRuns,
} from "./client";

const STATUS_REFRESH_MS = 30_000;

export const queryKeys = {
  apiHealth: ["health", "api"] as const,
  databaseHealth: ["health", "database"] as const,
  metricDefinitions: ["metrics", "definitions"] as const,
  dataSources: ["data-sources"] as const,
  pipelineRuns: (page: number, pageSize: number) => ["pipeline", "runs", page, pageSize] as const,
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
