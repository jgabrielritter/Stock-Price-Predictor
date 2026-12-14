import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ForecastingView } from "@/features/forecasting/ForecastingView";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("forecasting");

export const metadata: Metadata = { title: "Forecasting" };

export default function ForecastingPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ForecastingView />
    </div>
  );
}
