/**
 * The nine FinSight destinations. `phase` is the roadmap phase that delivers the module;
 * `available` is true only for pages that already show real, working functionality.
 */

export type ModuleId =
  | "overview"
  | "companies"
  | "comparisons"
  | "portfolios"
  | "risk"
  | "forecasting"
  | "reports"
  | "data-sources"
  | "settings";

export type NavGroup = "Analysis" | "Investing" | "Output and system";

export type ModuleEntry = {
  id: ModuleId;
  href: string;
  label: string;
  title: string;
  description: string;
  group: NavGroup;
  phase: number;
  available: boolean;
};

export const MODULES: readonly ModuleEntry[] = [
  {
    id: "overview",
    href: "/",
    label: "Overview",
    title: "Overview",
    description:
      "System readiness, data availability and the state of each analytical module.",
    group: "Analysis",
    phase: 1,
    available: true,
  },
  {
    id: "companies",
    href: "/companies",
    label: "Companies",
    title: "Companies",
    description:
      "Companies ingested from SEC EDGAR: profiles, statements, ratios with their formulas, normalized facts with their source filings, and data quality.",
    group: "Analysis",
    phase: 2,
    available: true,
  },
  {
    id: "comparisons",
    href: "/comparisons",
    label: "Comparisons",
    title: "Comparisons",
    description:
      "Side-by-side metrics for two to six ingested companies, with fiscal-period alignment warnings.",
    group: "Analysis",
    phase: 3,
    available: true,
  },
  {
    id: "portfolios",
    href: "/portfolios",
    label: "Portfolios",
    title: "Portfolios",
    description:
      "Transaction ledgers, cost basis, realized and unrealized gains, and benchmark-relative returns.",
    group: "Investing",
    phase: 4,
    available: true,
  },
  {
    id: "risk",
    href: "/risk",
    label: "Risk analytics",
    title: "Risk analytics",
    description:
      "Historical volatility, drawdown, beta, correlation, Sharpe ratio, downside and concentration for securities and portfolios.",
    group: "Investing",
    phase: 5,
    available: true,
  },
  {
    id: "forecasting",
    href: "/forecasting",
    label: "Forecasting",
    title: "Forecasting",
    description:
      "Revenue, earnings and return forecasts, validated walk-forward against naive baselines, with explicit scenarios.",
    group: "Investing",
    phase: 6,
    available: true,
  },
  {
    id: "reports",
    href: "/reports",
    label: "Reports",
    title: "Reports",
    description:
      "CSV, Excel and PDF exports that match the app's values and carry their sources, methodology and limitations.",
    group: "Output and system",
    phase: 7,
    available: true,
  },
  {
    id: "data-sources",
    href: "/data-sources",
    label: "Data sources",
    title: "Data sources",
    description:
      "Registered data sources, their configuration, and the history of every ingestion run.",
    group: "Output and system",
    phase: 1,
    available: true,
  },
  {
    id: "settings",
    href: "/settings",
    label: "Settings",
    title: "Settings",
    description: "Environment and configuration status for this FinSight instance.",
    group: "Output and system",
    phase: 1,
    available: true,
  },
];

export const NAV_GROUPS: readonly NavGroup[] = ["Analysis", "Investing", "Output and system"];

export function getModule(id: ModuleId): ModuleEntry {
  const entry = MODULES.find((module) => module.id === id);
  if (!entry) throw new Error(`Unknown module: ${id}`);
  return entry;
}

export function isActive(href: string, pathname: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
