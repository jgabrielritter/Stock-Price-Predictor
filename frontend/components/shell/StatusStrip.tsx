"use client";

import Link from "next/link";

import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { apiStatus, databaseStatus, financialDataStatus } from "@/features/system/status";
import { useApiHealth, useDatabaseHealth, useDataSources } from "@/lib/api/queries";

/** Persistent, compact system status. Infrastructure and data are reported as separate facts. */
export function StatusStrip() {
  const api = apiStatus(useApiHealth());
  const database = databaseStatus(useDatabaseHealth());
  const data = financialDataStatus(useDataSources());
  return (
    <Link
      href="/"
      aria-label="System status"
      className="hidden items-center gap-5 rounded-sm px-2 py-1 text-sm hover:bg-raised md:flex"
    >
      <span className="flex items-center gap-2">
        <span className="text-faint">API</span>
        <StatusIndicator tone={api.tone} label={api.label} />
      </span>
      <span className="flex items-center gap-2">
        <span className="text-faint">Database</span>
        <StatusIndicator tone={database.tone} label={database.label} />
      </span>
      <span className="flex items-center gap-2">
        <span className="text-faint">Financial data</span>
        <StatusIndicator tone={data.tone} label={data.label} />
      </span>
    </Link>
  );
}
