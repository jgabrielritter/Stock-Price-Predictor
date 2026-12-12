"use client";

import type { AnalyticsView } from "@/lib/api/client";

import { VIEWS, VIEW_LABELS, VIEW_SHORT_LABELS } from "./labels";

type SegmentedProps<T extends string> = {
  legend: string;
  name: string;
  options: readonly T[];
  labels: Record<T, string>;
  titles?: Record<T, string>;
  value: T;
  onChange: (value: T) => void;
};

/** A segmented control built on native radio buttons, so arrow keys move between options. */
export function Segmented<T extends string>({
  legend,
  name,
  options,
  labels,
  titles,
  value,
  onChange,
}: SegmentedProps<T>) {
  return (
    <fieldset>
      <legend className="sr-only">{legend}</legend>
      <div className="inline-flex rounded-sm border border-line-strong p-0.5">
        {options.map((option) => (
          <label
            key={option}
            title={titles?.[option]}
            className="relative cursor-pointer rounded-[3px] px-3 py-1 text-sm text-muted has-[:checked]:bg-raised has-[:checked]:text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ok-soft hover:text-ink"
          >
            <input
              type="radio"
              name={name}
              value={option}
              checked={value === option}
              onChange={() => onChange(option)}
              className="absolute inset-0 cursor-pointer appearance-none opacity-0"
            />
            {labels[option]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function ViewToggle({
  name,
  value,
  onChange,
}: {
  name: string;
  value: AnalyticsView;
  onChange: (view: AnalyticsView) => void;
}) {
  return (
    <Segmented
      legend="Period view"
      name={name}
      options={VIEWS}
      labels={VIEW_SHORT_LABELS}
      titles={VIEW_LABELS}
      value={value}
      onChange={onChange}
    />
  );
}
