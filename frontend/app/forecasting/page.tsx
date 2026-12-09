import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ModulePlaceholder } from "@/features/modules/ModulePlaceholder";
import { getModule } from "@/lib/navigation";

const moduleEntry = getModule("forecasting");

export const metadata: Metadata = { title: "Forecasting" };

const plan = {
  capabilities: [
    "Revenue and earnings forecasts validated walk-forward, never with random splits",
    "Every model shown next to a naive baseline it has to beat",
    "Bull, base and bear scenarios built from explicit, editable assumptions",
    "Forecast-versus-actual tracking",
  ],
  dependsOn: [
    "Point-in-time company data (phases 2 and 3)",
  ],
};

export default function ForecastingPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={moduleEntry} />
      <ModulePlaceholder module={moduleEntry} plan={plan} />
    </div>
  );
}
