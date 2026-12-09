import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("comparisons");

export const metadata: Metadata = { title: "Comparisons" };

const plan = {
  capabilities: [
    "Compare two to six companies on growth, margins, returns, leverage and cash flow",
    "Warnings when fiscal years end in different months or periods do not align",
    "Calendar-aligned view for companies with different fiscal year ends",
  ],
  dependsOn: [
    "Company analytics (phase 3)",
  ],
};

export default function ComparisonsPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan} />
    </div>
  );
}
