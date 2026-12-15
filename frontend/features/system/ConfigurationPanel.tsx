"use client";

import { Panel } from "@/components/ui/Panel";
import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { useApiHealth } from "@/lib/api/queries";
import { API_BASE_LABEL } from "@/lib/site";

export function ConfigurationPanel() {
  const query = useApiHealth();
  return (
    <div className="space-y-6">
      <Panel
        title="Instance"
        description="Read from the running API. Configuration is changed through environment variables, not in the browser."
      >
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-faint">API base URL</dt>
            <dd className="mt-1 break-all font-mono text-xs text-ink">{API_BASE_LABEL}</dd>
          </div>
          <div>
            <dt className="text-faint">Environment</dt>
            <dd className="mt-1 text-ink">{query.data?.environment ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-faint">API version</dt>
            <dd className="mt-1 text-ink">{query.data?.version ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-faint">Methodology version</dt>
            <dd className="mt-1 text-ink">{query.data?.methodology_version ?? "—"}</dd>
          </div>
        </dl>
      </Panel>

      <Panel
        title="Configuration checks"
        description="Settings are reported by name only; their values never leave the server."
      >
        {query.isPending ? <LoadingRows label="Loading configuration" /> : null}
        {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.data ? (
          query.data.configuration.issues.length === 0 ? (
            <StatusIndicator tone="ok" label="All required settings are present" />
          ) : (
            <ul className="divide-y divide-line">
              {query.data.configuration.issues.map((issue) => (
                <li key={issue.setting} className="py-3 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-3">
                    <code className="font-mono text-sm text-ink">{issue.setting}</code>
                    <StatusIndicator
                      tone={issue.severity === "error" ? "fail" : "warn"}
                      label={issue.severity === "error" ? "Required now" : "Required later"}
                    />
                  </div>
                  <p className="mt-1 text-sm text-muted">{issue.message}</p>
                  <p className="text-sm text-faint">Needed for: {issue.required_for}</p>
                </li>
              ))}
            </ul>
          )
        ) : null}
      </Panel>

      <Panel title="Display preferences" description="Not built yet.">
        <p className="text-sm text-muted">
          Number formatting, negative-value style and default reporting period will be configurable
          in a later phase. Values currently use US formatting and UTC timestamps.
        </p>
      </Panel>
    </div>
  );
}
