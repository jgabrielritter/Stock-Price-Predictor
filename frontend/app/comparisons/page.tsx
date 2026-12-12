import type { Metadata } from "next";
import { Suspense } from "react";

import { PageHeader } from "@/components/ui/PageHeader";
import { LoadingRows } from "@/components/ui/QueryStates";
import { ComparisonView } from "@/features/comparisons/ComparisonView";
import { getModule } from "@/lib/navigation";

export const metadata: Metadata = { title: "Comparisons" };

export default function ComparisonsPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={getModule("comparisons")} />
      {/* The selection lives in the address (?ciks=…&view=…), read on the client. */}
      <Suspense fallback={<LoadingRows label="Loading comparison" rows={4} />}>
        <ComparisonView />
      </Suspense>
    </div>
  );
}
