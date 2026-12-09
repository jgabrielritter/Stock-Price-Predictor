import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("risk");

export const metadata: Metadata = { title: "Risk analytics" };

const plan = {
  capabilities: [
    "Historical volatility, maximum drawdown and downside statistics",
    "Beta and correlation against a benchmark",
    "Sharpe ratio using a published risk-free rate",
    "Holding and sector concentration",
  ],
  dependsOn: [
    "Market prices (phase 4)",
    "A risk-free rate series such as the 3-month Treasury bill",
  ],
};

export default function RiskPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan} />
    </div>
  );
}
