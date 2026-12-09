"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { MODULES, NAV_GROUPS, isActive } from "@/lib/navigation";

export function SideNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname() ?? "/";
  return (
    <nav aria-label="Main" className="flex flex-col gap-6">
      {NAV_GROUPS.map((group) => (
        <div key={group}>
          <p className="px-3 pb-2 text-xs font-medium text-faint">{group}</p>
          <ul className="space-y-0.5">
            {MODULES.filter((module) => module.group === group).map((module) => {
              const active = isActive(module.href, pathname);
              return (
                <li key={module.id}>
                  <Link
                    href={module.href}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center justify-between gap-3 rounded-sm border-l-2 px-3 py-2 text-sm ${
                      active
                        ? "border-ok bg-raised font-medium text-ink"
                        : "border-transparent text-muted hover:bg-raised/60 hover:text-ink"
                    }`}
                  >
                    <span>{module.label}</span>
                    {module.available ? (
                      <span aria-hidden className="size-1.5 rounded-full bg-ok" />
                    ) : (
                      <span className="text-xs text-faint">
                        <span className="sr-only">In development, </span>Phase {module.phase}
                      </span>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}
