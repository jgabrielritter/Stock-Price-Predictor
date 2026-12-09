import Link from "next/link";

export default function NotFound() {
  return (
    <div className="max-w-xl space-y-3">
      <h1 className="text-2xl font-semibold text-ink">Page not found</h1>
      <p className="text-muted">This address is not part of FinSight.</p>
      <Link href="/" className="inline-block rounded-sm text-ok-soft underline-offset-4 hover:underline">
        Go to the overview
      </Link>
    </div>
  );
}
