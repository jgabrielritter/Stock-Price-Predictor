import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { CompanyDirectory } from "@/features/companies/CompanyDirectory";
import { MetricDefinitions } from "@/features/metrics/MetricDefinitions";
import { getModule } from "@/lib/navigation";

export const metadata: Metadata = { title: "Companies" };

export default function CompaniesPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={getModule("companies")} />
      <CompanyDirectory />
      <MetricDefinitions />
    </div>
  );
}
