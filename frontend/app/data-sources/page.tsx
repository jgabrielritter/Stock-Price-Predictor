import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { DataSourcesPanel } from "@/features/system/DataSourcesPanel";
import { PipelineRunsPanel } from "@/features/system/PipelineRunsPanel";
import { getModule } from "@/lib/navigation";

export const metadata: Metadata = { title: "Data sources" };

export default function DataSourcesPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={getModule("data-sources")} />
      <DataSourcesPanel />
      <PipelineRunsPanel />
    </div>
  );
}
