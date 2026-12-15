import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ReportsView } from "@/features/reports/ReportsView";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("reports");

export const metadata: Metadata = { title: "Reports" };

export default function ReportsPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ReportsView />
    </div>
  );
}
