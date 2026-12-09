"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";

import { SideNav } from "./SideNav";
import { StatusStrip } from "./StatusStrip";

function Wordmark() {
  return (
    <Link href="/" className="flex items-baseline gap-2 rounded-sm px-1 text-ink">
      <span className="text-lg font-semibold tracking-tight">FinSight</span>
      <span className="text-xs text-faint">v0.1</span>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setMenuOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  return (
    <div className="flex min-h-dvh">
      <a
        href="#main"
        className="sr-only z-50 rounded-sm bg-raised px-3 py-2 focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col gap-8 overflow-y-auto border-r border-line bg-panel px-3 py-5 lg:flex">
        <div className="px-2">
          <Wordmark />
        </div>
        <SideNav />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-line bg-base/95 px-4 backdrop-blur lg:px-8">
          <div className="lg:hidden">
            <Wordmark />
          </div>
          <StatusStrip />
          <button
            type="button"
            className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised lg:hidden"
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            onClick={() => setMenuOpen((open) => !open)}
          >
            {menuOpen ? "Close menu" : "Menu"}
          </button>
        </header>

        {menuOpen ? (
          <div
            id="mobile-navigation"
            className="border-b border-line bg-panel px-3 py-4 lg:hidden"
          >
            <SideNav onNavigate={() => setMenuOpen(false)} />
          </div>
        ) : null}

        <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 lg:px-8">
          {children}
        </main>

        <footer className="border-t border-line px-4 py-4 text-xs text-faint lg:px-8">
          FinSight is an analytical and educational tool, not investment advice. No financial data
          is shown until it has been ingested from a documented source.
        </footer>
      </div>
    </div>
  );
}
