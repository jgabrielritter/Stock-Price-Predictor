export type Tone = "ok" | "warn" | "fail" | "planned" | "pending";

const DOT: Record<Tone, string> = {
  ok: "bg-ok",
  warn: "bg-warn",
  fail: "bg-fail",
  planned: "border border-planned bg-transparent",
  pending: "bg-faint animate-pulse",
};

const TEXT: Record<Tone, string> = {
  ok: "text-ok-soft",
  warn: "text-warn",
  fail: "text-fail",
  planned: "text-muted",
  pending: "text-muted",
};

/** A coloured mark plus a text label. Colour is never the only carrier of meaning. */
export function StatusIndicator({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`inline-flex items-center gap-2 text-sm font-medium ${TEXT[tone]}`}>
      <span aria-hidden className={`size-2 shrink-0 rounded-full ${DOT[tone]}`} />
      {label}
    </span>
  );
}
