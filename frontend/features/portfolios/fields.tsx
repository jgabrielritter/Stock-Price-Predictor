"use client";

import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

const INPUT =
  "mt-1 w-full rounded-sm border border-line-strong bg-base px-3 py-1.5 text-sm text-ink placeholder:text-faint";

export function TextField({
  id,
  label,
  hint,
  ...input
}: { id: string; label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="block text-sm text-faint">
        {label}
      </label>
      <input id={id} aria-describedby={hint ? `${id}-hint` : undefined} className={INPUT} {...input} />
      {hint ? (
        <p id={`${id}-hint`} className="mt-1 text-xs text-faint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function SelectField({
  id,
  label,
  children,
  ...select
}: { id: string; label: string; children: ReactNode } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="block text-sm text-faint">
        {label}
      </label>
      <select id={id} className={INPUT} {...select}>
        {children}
      </select>
    </div>
  );
}

export function PrimaryButton({
  children,
  pending,
  ...button
}: { children: ReactNode; pending?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="submit"
      disabled={pending}
      aria-busy={pending || undefined}
      className="rounded-sm border border-ok/60 bg-ok/15 px-3 py-1.5 text-sm font-medium text-ink hover:bg-ok/25 disabled:cursor-wait disabled:opacity-60"
      {...button}
    >
      {children}
    </button>
  );
}

export function SecondaryButton({
  children,
  ...button
}: { children: ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className="rounded-sm border border-line-strong px-3 py-1.5 text-sm text-ink hover:bg-raised disabled:opacity-60"
      {...button}
    >
      {children}
    </button>
  );
}

/** Why a write was refused, listing every problem the API reported. */
export function WriteErrors({ title, lines }: { title: string; lines: string[] }) {
  const [first, ...rest] = lines;
  return (
    <div role="alert" className="rounded-sm border border-fail/40 bg-fail/5 px-4 py-3 text-sm">
      <p className="font-semibold text-fail">{title}</p>
      {first ? <p className="mt-1 text-muted">{first}</p> : null}
      {rest.length > 0 ? (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-muted">
          {rest.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
