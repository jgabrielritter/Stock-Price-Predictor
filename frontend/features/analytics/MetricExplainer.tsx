"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { LoadingRows } from "@/components/ui/QueryStates";
import { useMetricDefinitions } from "@/lib/api/queries";

import { BASIS_LABELS, methodologyUrl } from "../metrics/MetricDefinitions";

/**
 * "How is this calculated?": a popover with the metric's published definition: formula, inputs,
 * calculation notes, limitations and a link to its methodology section. Escape or a click
 * outside closes it and returns focus to the button.
 *
 * The panel is portalled to the document body with fixed positioning, so scrolling tables and
 * sticky cells can neither clip it nor paint over it. Focus moves into it when it opens.
 */
const PANEL_WIDTH = 416;
const GAP = 6;
export function MetricExplainer({ metricId, displayName }: { metricId: string; displayName: string }) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null);
  const panelId = useId();
  const container = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const query = useMetricDefinitions();
  const definition = query.data?.items.find((item) => item.id === metricId);

  const place = useCallback(() => {
    const rect = button.current?.getBoundingClientRect();
    if (!rect) return;
    const width = Math.min(PANEL_WIDTH, window.innerWidth * 0.8);
    setPosition({
      top: rect.bottom + GAP,
      left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
    });
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    place();
    panel.current?.focus();
  }, [open, place]);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: MouseEvent) {
      const target = event.target as Node;
      if (!container.current?.contains(target) && !panel.current?.contains(target)) setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  return (
    <div
      ref={container}
      className="relative inline-block"
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.stopPropagation();
          setOpen(false);
          button.current?.focus();
        }
      }}
    >
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((current) => !current)}
        className="inline-flex size-5 items-center justify-center rounded-full border border-line-strong text-xs text-muted hover:border-ink hover:text-ink"
      >
        <span aria-hidden>?</span>
        <span className="sr-only">How is {displayName} calculated?</span>
      </button>
      {open
        ? createPortal(
            <div
              ref={panel}
              id={panelId}
              role="dialog"
              tabIndex={-1}
              aria-label={`How ${displayName} is calculated`}
              style={position ? { top: position.top, left: position.left } : { visibility: "hidden" }}
              className="fixed z-50 max-h-[60vh] w-[min(26rem,80vw)] space-y-3 overflow-y-auto rounded-md border border-line-strong bg-raised p-4 text-left text-sm font-normal whitespace-normal shadow-lg outline-none"
            >
              {query.isPending ? <LoadingRows label="Loading definition" rows={3} /> : null}
              {query.isError ? <p className="text-muted">The definition could not be loaded.</p> : null}
              {query.data && !definition ? (
                <p className="text-muted">No published definition was found for this metric.</p>
              ) : null}
              {definition ? (
                <>
                  <div>
                    <p className="font-medium text-ink">{definition.display_name}</p>
                    <p className="mt-1 text-ink">{definition.formula}</p>
                    <p className="mt-1 text-faint">{definition.unit_description}</p>
                  </div>
                  <div>
                    <p className="font-medium text-ink">Inputs</p>
                    <ul className="mt-1 space-y-0.5 text-muted">
                      {definition.required_inputs.map((input) => (
                        <li key={`${input.line_item}-${input.basis}`}>
                          {input.display_name}, {BASIS_LABELS[input.basis]}
                          {input.optional ? " (optional)" : ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <p className="font-medium text-ink">How it is calculated</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted">
                      {definition.calculation_notes.map((note) => (
                        <li key={note}>{note}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <p className="font-medium text-ink">Limitations</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted">
                      {definition.limitations.map((limitation) => (
                        <li key={limitation}>{limitation}</li>
                      ))}
                    </ul>
                  </div>
                  <a
                    href={methodologyUrl(definition.methodology_reference)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-block rounded-sm text-ok-soft underline-offset-4 hover:underline"
                  >
                    Read the methodology section
                  </a>
                </>
              ) : null}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
