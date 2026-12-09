import Link from "next/link";

import { StatusIndicator } from "@/components/ui/StatusIndicator";
import { MODULES } from "@/lib/navigation";

/** Module list: a three-column grid on wide screens that stacks on phones (nothing scrolls off). */
export function ModuleDirectory() {
  const modules = MODULES.filter((module) => module.id !== "overview");
  return (
    <ul aria-label="Analytical modules" className="divide-y divide-line">
      {modules.map((module) => (
        <li
          key={module.id}
          className="grid gap-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-[10rem_1fr_7rem] sm:gap-4"
        >
          <Link
            href={module.href}
            className="self-start rounded-sm font-medium text-ink underline-offset-4 hover:underline"
          >
            {module.label}
          </Link>
          <p className="text-sm text-muted">{module.description}</p>
          <div className="sm:justify-self-end">
            {module.available ? (
              <StatusIndicator tone="ok" label="Available" />
            ) : (
              <StatusIndicator tone="planned" label={`Phase ${module.phase}`} />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
