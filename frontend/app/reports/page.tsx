import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("reports");

export const metadata: Metadata = { title: "Reports" };

const plan = {
  capabilities: [
    "CSV, Excel and PDF exports of company, comparison, portfolio, risk and forecast analyses",
    "Each export states its sources, methodology version, assumptions and limitations",
    "Exports reconcile exactly with what the application displays",
  ],
  dependsOn: [
    "The modules whose results are being exported",
  ],
};

export default function ReportsPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan} />
    </div>
  );
}
