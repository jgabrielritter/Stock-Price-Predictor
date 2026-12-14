import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { RiskView } from "@/features/risk/RiskView";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("risk");

export const metadata: Metadata = { title: "Risk analytics" };

export default function RiskPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <RiskView />
    </div>
  );
}
