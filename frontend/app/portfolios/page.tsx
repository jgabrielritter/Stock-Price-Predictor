import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { PortfoliosView } from "@/features/portfolios/PortfoliosView";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("portfolios");

export const metadata: Metadata = { title: "Portfolios" };

export default function PortfoliosPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <PortfoliosView />
    </div>
  );
}
