import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { MetricDefinitions } from "@/features/metrics/MetricDefinitions";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("companies");

export const metadata: Metadata = { title: "Companies" };

const plan = {
  capabilities: [
    "Search companies by name, ticker or SEC CIK",
    "Income statement, balance sheet and cash flow by fiscal year, quarter and trailing twelve months",
    "Profitability, liquidity, leverage, efficiency, growth and cash-flow ratios with their inputs",
    "Lineage for every value: the filing, XBRL concept and derivation behind it",
  ],
  dependsOn: [
    "SEC EDGAR ingestion (phase 2), which needs an SEC contact address configured",
    "Statement normalization and validation (phase 2)",
  ],
};

export default function CompaniesPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan}>
        <MetricDefinitions />
      </ModulePlaceholder>
    </div>
  );
}
