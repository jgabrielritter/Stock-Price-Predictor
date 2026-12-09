import Link from "next/link";
import type { ReactNode } from "react";

import { Panel } from "@/components/ui/Panel";
import type { ModuleEntry } from "@/lib/navigation";

export type ModulePlan = {
  capabilities: readonly string[];
  dependsOn: readonly string[];
};

/** Honest development status for a module that is not built. Shows no charts and no numbers. */
export function ModulePlaceholder({
  module,
  plan,
  children,
}: {
  module: ModuleEntry;
  plan: ModulePlan;
  children?: ReactNode;
}) {
  return (
    <div className="space-y-6">
      <Panel
        title="Not built yet"
        description={`This module is planned for phase ${module.phase}. Nothing here is computed or displayed until it is built on real, ingested data.`}
      >
        <div className="grid gap-6 md:grid-cols-2">
          <div>
            <h3 className="text-sm font-medium text-ink">What it will do</h3>
            <ul className="mt-2 list-disc space-y-1 pl-4 text-sm text-muted">
              {plan.capabilities.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="text-sm font-medium text-ink">What it depends on</h3>
            <ul className="mt-2 list-disc space-y-1 pl-4 text-sm text-muted">
              {plan.dependsOn.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <p className="mt-4 text-sm text-muted">
              Track progress on the{" "}
              <Link href="/data-sources" className="rounded-sm text-ok-soft underline-offset-4 hover:underline">
                data sources page
              </Link>
              .
            </p>
          </div>
        </div>
      </Panel>
      {children}
    </div>
  );
}
