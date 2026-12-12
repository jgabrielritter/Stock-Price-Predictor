/**
 * SYNTHETIC company responses for component tests. These mirror the backend's offline SEC test
 * fixtures (CIK 999000000x); they are not real companies and not SEC data.
 */

import type {
  CompanyPage,
  CompanyProfile,
  CompanySummary,
  DataQualityReport,
  FactLineage,
  FactPage,
  Filing,
  FilingPage,
  NormalizedFact,
} from "@/lib/api/client";

export const DEVICES = "9990000001";

export const devicesSummary: CompanySummary = {
  cik: DEVICES,
  name: "Fixture Devices Inc. (SYNTHETIC)",
  tickers: ["FXDV"],
  exchanges: ["Nasdaq"],
  sic_code: "3571",
  sic_description: "Electronic Computers",
  fiscal_year_end: "0928",
  filing_count: 6,
  normalized_fact_count: 55,
  latest_filing_date: "2025-01-15",
  latest_period_end: "2024-09-28",
  last_ingestion_status: "succeeded",
  last_successful_ingestion_at: "2026-12-01T10:04:00Z",
  facts_retrieved_at: "2026-12-01T10:04:00Z",
};

export const companyPage = (items: CompanySummary[], total = items.length): CompanyPage => ({
  page: 1,
  page_size: 25,
  total,
  items,
});

export const amendment: Filing = {
  id: 11,
  accession_number: "9990000001-25-000002",
  form: "10-K/A",
  filing_date: "2025-01-15",
  report_date: "2024-09-28",
  acceptance_datetime: null,
  primary_document: "fxdv-10ka.htm",
  primary_document_description: null,
  is_amendment: true,
  is_xbrl: true,
  is_inline_xbrl: true,
  archive_url: "https://www.sec.gov/Archives/edgar/data/9990000001/999000000125000002/",
  record_source: "submissions",
  raw_fact_count: 1,
};

export const filingPage: FilingPage = { page: 1, page_size: 25, total: 1, items: [amendment] };

export const devicesProfile: CompanyProfile = {
  ...devicesSummary,
  entity_type: "operating",
  state_of_incorporation: "DE",
  entity_metadata: {},
  reporting_taxonomies: ["dei", "us-gaap"],
  normalization_version: "sec-norm-1.1.0",
  metadata_retrieved_at: "2026-12-01T10:03:00Z",
  identifiers: [
    {
      identifier_type: "ticker",
      value: "FXDV",
      exchange: "Nasdaq",
      source: "sec_submissions",
      is_current: true,
      valid_from: null,
      valid_to: null,
      first_seen_at: "2026-12-01T10:03:00Z",
      last_seen_at: "2026-12-01T10:03:00Z",
    },
    {
      identifier_type: "name",
      value: "Fixture Gadgets Corp. (SYNTHETIC)",
      exchange: null,
      source: "sec_submissions_former_names",
      is_current: false,
      valid_from: "2010-01-01",
      valid_to: "2019-06-30",
      first_seen_at: "2026-12-01T10:03:00Z",
      last_seen_at: "2026-12-01T10:03:00Z",
    },
  ],
  latest_filings: [amendment],
  statements: [
    {
      statement: "income_statement",
      metrics_total: 10,
      metrics_available: ["revenue", "net_income"],
      metrics_missing: ["operating_expenses"],
      observation_count: 20,
      latest_period_end: "2024-09-28",
    },
    {
      statement: "balance_sheet",
      metrics_total: 9,
      metrics_available: ["total_assets"],
      metrics_missing: [],
      observation_count: 4,
      latest_period_end: "2024-09-28",
    },
    {
      statement: "cash_flow_statement",
      metrics_total: 6,
      metrics_available: [],
      metrics_missing: ["free_cash_flow"],
      observation_count: 0,
      latest_period_end: null,
    },
  ],
  freshness: {
    data_source: "sec_edgar",
    metadata_retrieved_at: "2026-12-01T10:03:00Z",
    facts_retrieved_at: "2026-12-01T10:04:00Z",
    latest_filing_date: "2025-01-15",
    latest_period_end: "2024-09-28",
    is_stale: false,
  },
  sec_company_url: `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${DEVICES}`,
};

const baseFact: NormalizedFact = {
  id: 101,
  metric: "revenue",
  metric_display_name: "Revenue",
  statement: "income_statement",
  period_type: "duration",
  frequency: "annual",
  fiscal_year: 2024,
  fiscal_period: "FY",
  period_start: "2023-10-01",
  period_end: "2024-09-28",
  unit: "USD",
  currency: "USD",
  value: 421_500_000,
  derivation: "reported",
  concept: "us-gaap:Revenues",
  is_restated: true,
  restatement_type: "amended_filing",
  observation_count: 2,
  validation_status: "warning",
  validation_messages: [{ code: "restated", message: "First reported as 420000000." }],
  normalization_version: "sec-norm-1.1.0",
  source: {
    accession_number: amendment.accession_number,
    form: "10-K/A",
    filed_date: "2025-01-15",
    filing_url: amendment.archive_url,
  },
};

export const revenueFy = baseFact;

export const invalidFact: NormalizedFact = {
  ...baseFact,
  id: 102,
  fiscal_year: 2020,
  value: null,
  is_restated: false,
  restatement_type: "none",
  validation_status: "invalid",
  validation_messages: [
    { code: "conflicting_values_in_same_filing", message: "Two values in one filing." },
  ],
};

export const epsFact: NormalizedFact = {
  ...baseFact,
  id: 103,
  metric: "eps_diluted",
  metric_display_name: "Diluted EPS",
  unit: "USD/shares",
  value: 1.24,
  is_restated: false,
  restatement_type: "none",
  validation_status: "valid",
  validation_messages: [],
};

export const factPage = (items: NormalizedFact[]): FactPage => ({
  page: 1,
  page_size: 50,
  total: items.length,
  normalization_version: "sec-norm-1.1.0",
  items,
});

export const revenueLineage: FactLineage = {
  fact: revenueFy,
  selection_policy: "latest_filed: the most recently filed value is displayed.",
  derivation_details: { selection_policy: "latest_filed" },
  first_reported_value: 420_000_000,
  first_reported_accession: "9990000001-24-000010",
  lineage: [
    {
      role: "selected",
      raw_fact: {
        id: 501,
        taxonomy: "us-gaap",
        concept: "Revenues",
        concept_label: "Revenues",
        unit: "USD",
        value: 421_500_000,
        period_start: "2023-10-01",
        period_end: "2024-09-28",
        filing_fiscal_year: 2024,
        filing_fiscal_period: "FY",
        form: "10-K/A",
        filed_date: "2025-01-15",
        accession_number: amendment.accession_number,
        frame: "CY2024",
        extra: null,
        ingested_at: "2026-12-01T10:04:00Z",
        source_document: {
          id: 3,
          document_type: "companyfacts",
          url: `https://data.sec.gov/api/xbrl/companyfacts/CIK${DEVICES}.json`,
          sha256: "a".repeat(64),
          first_retrieved_at: "2026-12-01T10:04:00Z",
          last_retrieved_at: "2026-12-01T10:04:00Z",
        },
      },
      filing: amendment,
    },
  ],
  normalization_history: [],
  attribution: "Source: U.S. Securities and Exchange Commission, EDGAR",
};

export const dataQuality: DataQualityReport = {
  cik: DEVICES,
  normalization_version: "sec-norm-1.1.0",
  mapping_version: "2026.12.2",
  raw_fact_count: 40,
  mapped_raw_fact_count: 36,
  unmapped_raw_fact_count: 4,
  normalized_fact_count: 55,
  observation_status: { valid: 50, warning: 4, invalid: 1 },
  completeness: 0.75,
  metrics: [],
  missing_metrics: ["operating_expenses"],
  statements: devicesProfile.statements,
  unmapped_concepts: [
    {
      taxonomy: "us-gaap",
      concept: "AccountsPayableCurrent",
      label: "Accounts payable",
      fact_count: 2,
      status: "unmapped",
      reason: null,
    },
    {
      taxonomy: "us-gaap",
      concept: "LongTermDebt",
      label: "Long-term debt",
      fact_count: 2,
      status: "excluded",
      reason: "Includes the current portion.",
    },
  ],
  unmapped_concept_total: 2,
  latest_run_id: 7,
  validation_results: [
    {
      id: 1,
      validation_type: "duplicate_facts",
      status: "warning",
      affected_records: 1,
      message: "1 duplicate fact was skipped.",
      details: {},
      created_at: "2026-12-01T10:04:00Z",
      cik: DEVICES,
      subject_type: "company",
    },
  ],
  freshness: devicesProfile.freshness,
  notes: [],
};
