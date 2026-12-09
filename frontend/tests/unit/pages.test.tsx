import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ComparisonsPage from "@/app/comparisons/page";
import ForecastingPage from "@/app/forecasting/page";
import PortfoliosPage from "@/app/portfolios/page";
import ReportsPage from "@/app/reports/page";
import RiskPage from "@/app/risk/page";

const UNBUILT = [
  ["Comparisons", ComparisonsPage, "phase 3"],
  ["Portfolios", PortfoliosPage, "phase 4"],
  ["Risk analytics", RiskPage, "phase 5"],
  ["Forecasting", ForecastingPage, "phase 6"],
  ["Reports", ReportsPage, "phase 7"],
] as const;

describe("unbuilt module pages", () => {
  it.each(UNBUILT)("%s states that it is not built and shows no data", (title, Page, phase) => {
    const { container } = render(<Page />);
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByText(`In development, ${phase}`)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Not built yet" })).toBeInTheDocument();
    expect(container.querySelector("table, svg, canvas")).toBeNull();
    expect(container.textContent).not.toMatch(/\$\s?\d|\d+(\.\d+)?%/);
  });
});
