import type { ModuleEntry } from "@/lib/navigation";

import { StatusIndicator } from "./StatusIndicator";

export function PageHeader({ module }: { module: ModuleEntry }) {
  return (
    <header className="border-b border-line pb-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">{module.title}</h1>
        {module.available ? (
          <StatusIndicator tone="ok" label="Available" />
        ) : (
          <StatusIndicator tone="planned" label={`In development, phase ${module.phase}`} />
        )}
      </div>
      <p className="mt-2 max-w-2xl text-muted">{module.description}</p>
    </header>
  );
}
