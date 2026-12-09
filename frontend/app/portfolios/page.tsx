import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("portfolios");

export const metadata: Metadata = { title: "Portfolios" };

const plan = {
  capabilities: [
    "Portfolios built from a transaction ledger: buys, sells, dividends, deposits, fees and splits",
    "FIFO or average cost basis, realized and unrealized gains",
    "Time-weighted and money-weighted returns compared with a benchmark",
  ],
  dependsOn: [
    "A licensed market-price source. None is selected yet; FinSight will not show prices until one is",
    "Authentication before portfolios can be stored on a shared deployment",
  ],
};

export default function PortfoliosPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan} />
    </div>
  );
}
