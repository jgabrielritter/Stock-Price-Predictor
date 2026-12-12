import type { Metadata } from "next";

import { Panel } from "@/components/ui/Panel";
import { IngestedCompanies } from "@/features/companies/IngestedCompanies";
import { DocumentationLinks } from "@/features/system/DocumentationLinks";
import { ModuleDirectory } from "@/features/system/ModuleDirectory";
import { ReadinessLedger } from "@/features/system/ReadinessLedger";

export const metadata: Metadata = { title: "Overview" };

export default function OverviewPage() {
  return (
    <div className="space-y-8">
      <header className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink">FinSight</h1>
        <p className="mt-3 text-lg text-muted">
          Financial analysis built on documented, attributable data. Every figure traces back to
          an SEC filing and a published formula; where data is missing, FinSight says so instead
          of filling the gap.
        </p>
        <p className="mt-3 text-sm text-faint">
          Everything below reflects this instance&apos;s own database. Companies appear only after
          their SEC data has been ingested.
        </p>
      </header>

      <ReadinessLedger />

      <IngestedCompanies />

      <Panel
        title="Analytical modules"
        description="Each module opens once it can work on real data. Until then its page explains what it will do."
      >
        <ModuleDirectory />
      </Panel>

      <Panel title="Documentation" description="How FinSight is designed and how each number is defined.">
        <DocumentationLinks />
      </Panel>
    </div>
  );
}
