import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MetricDefinitions } from "@/features/metrics/MetricDefinitions";
import type { MetricDefinitionList } from "@/lib/api/client";

import { renderWithClient, stubApi } from "../utils";

const definitions: MetricDefinitionList = {
  methodology_version: "0.2",
  count: 1,
  note: "Definitions only.",
  items: [
    {
      id: "current_ratio",
      display_name: "Current ratio",
      category: "liquidity",
      description: "Ability to cover obligations due within a year with current assets.",
      formula: "Current assets / Current liabilities",
      required_inputs: [
        { line_item: "current_assets", display_name: "Current assets", basis: "period_end", optional: false },
        { line_item: "current_liabilities", display_name: "Current liabilities", basis: "period_end", optional: false },
      ],
      unit: "ratio",
      display_format: "multiple",
      unit_description: "Multiple, expressed as a decimal (1.5 means 1.5×).",
      calculation_notes: ["Both balances are taken at the same balance-sheet date."],
      limitations: ["Not applicable to unclassified balance sheets."],
      methodology_reference: "docs/FINANCIAL_METHODOLOGY.md#32-liquidity",
    },
  ],
};

describe("MetricDefinitions", () => {
  it("lists definitions and expands one to show its methodology", async () => {
    stubApi({ "/api/v1/metrics/definitions": { status: 200, body: definitions } });
    const user = userEvent.setup();
    renderWithClient(<MetricDefinitions />);

    const toggle = await screen.findByRole("button", { name: /Current ratio/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Current assets / Current liabilities")).not.toBeInTheDocument();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Current assets / Current liabilities")).toBeInTheDocument();
    expect(screen.getByText("Current assets, at period end")).toBeInTheDocument();
    expect(screen.getByText("Not applicable to unclassified balance sheets.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read the methodology section" })).toHaveAttribute(
      "href",
      expect.stringMatching(/FINANCIAL_METHODOLOGY\.md#32-liquidity$/),
    );
  });

  it("shows an error state with retry", async () => {
    stubApi({ "/api/v1/metrics/definitions": "network-error" });
    renderWithClient(<MetricDefinitions />);
    expect(await screen.findByRole("alert")).toHaveTextContent("API unreachable");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
