import type { Metadata } from "next";

import { Panel } from "@/components/ui/Panel";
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
          Financial analysis built on documented, attributable data. Every figure will trace back
          to an SEC filing and a published formula; where data is missing, FinSight says so
          instead of filling the gap.
        </p>
        <p className="mt-3 text-sm text-faint">
          This is the phase 1 foundation: the application, API and database are in place. No
          financial data has been collected yet.
        </p>
      </header>

      <ReadinessLedger />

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
