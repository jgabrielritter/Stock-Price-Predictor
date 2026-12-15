/** Static site configuration. NEXT_PUBLIC_* values are inlined at build time. */

/**
 * Origin of the FinSight API, without the /api/v1 prefix (the generated paths include it).
 * An empty value means the same origin as the page: a shared deployment serves both behind one
 * reverse proxy (deploy/Caddyfile), so the browser makes no cross-origin requests.
 */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
/** How the API location is named in messages. */
export const API_BASE_LABEL = API_BASE_URL || "this site's /api path (same origin)";

export const REPOSITORY_URL = "https://github.com/jgabrielritter/Stock-Price-Predictor";
/** Documentation links point at the default branch; they resolve once this work is merged. */
export const DOCS_BASE_URL = `${REPOSITORY_URL}/blob/main/docs`;

export const DOCUMENTS = [
  { file: "ARCHITECTURE.md", title: "Architecture", summary: "System design, layers and conventions" },
  { file: "FINANCIAL_METHODOLOGY.md", title: "Financial methodology", summary: "Formulas and edge-case rules for every metric" },
  { file: "FORECASTING.md", title: "Forecasting", summary: "Models, walk-forward evaluation and mandatory baselines" },
  { file: "REPORTS.md", title: "Reports", summary: "CSV, Excel and PDF exports, export gating and checksums" },
  { file: "DATA_SOURCES.md", title: "Data sources", summary: "SEC EDGAR, price sources, licensing, integrity checks" },
  { file: "SEC_INGESTION.md", title: "SEC ingestion", summary: "Configuring and running the SEC pipeline, validation rules" },
  { file: "MARKET_DATA.md", title: "Market data", summary: "CSV price import, the optional Tiingo adapter, price checks" },
  { file: "API_CONTRACTS.md", title: "API contracts", summary: "Endpoints, error format and conventions" },
  { file: "DEPLOYMENT.md", title: "Deployment", summary: "Running a shared deployment: Compose, Caddy, demo, backups" },
  { file: "SECURITY.md", title: "Security", summary: "Threat model, controls, dependency audit, residual risks" },
  { file: "PERFORMANCE.md", title: "Performance", summary: "Measurements on scaled synthetic data, query plans, caching" },
  { file: "ROADMAP.md", title: "Roadmap", summary: "Phases, exit criteria and open decisions" },
  { file: "PROJECT_AUDIT.md", title: "Project audit", summary: "What the original repository contained and why it was replaced" },
] as const;
