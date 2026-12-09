import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/PageHeader";
import { ConfigurationPanel } from "@/features/system/ConfigurationPanel";
import { getModule } from "@/lib/navigation";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <div className="space-y-8">
      <PageHeader module={getModule("settings")} />
      <ConfigurationPanel />
    </div>
  );
}
