import type { ReactNode } from "react";

type PanelProps = {
  title: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  headingLevel?: "h2" | "h3";
};

export function Panel({ title, description, actions, children, headingLevel = "h2" }: PanelProps) {
  const Heading = headingLevel;
  return (
    <section
      aria-label={title}
      className="rounded-md border border-line bg-panel"
    >
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <Heading className="text-base font-semibold text-ink">{title}</Heading>
          {description ? <p className="mt-1 max-w-prose text-sm text-muted">{description}</p> : null}
        </div>
        {actions}
      </header>
      <div className="px-5 py-4">{children}</div>
    </section>
  );
}
