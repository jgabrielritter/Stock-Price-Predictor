import { DOCS_BASE_URL, DOCUMENTS } from "@/lib/site";

export function DocumentationLinks() {
  return (
    <ul className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
      {DOCUMENTS.map((doc) => (
        <li key={doc.file}>
          <a
            href={`${DOCS_BASE_URL}/${doc.file}`}
            target="_blank"
            rel="noreferrer"
            className="rounded-sm text-sm font-medium text-ok-soft underline-offset-4 hover:underline"
          >
            {doc.title}
          </a>
          <p className="text-sm text-muted">{doc.summary}</p>
        </li>
      ))}
    </ul>
  );
}
