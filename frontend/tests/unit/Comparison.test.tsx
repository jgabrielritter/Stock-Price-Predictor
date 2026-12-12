/**
 * The comparison view and the overview's company list, rendered from API responses captured over
 * the SYNTHETIC SEC fixtures.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { IngestedCompanies } from "@/features/companies/IngestedCompanies";
import { ComparisonView, parseCikList } from "@/features/comparisons/ComparisonView";
import type { Comparison } from "@/lib/api/client";

import comparisonFixture from "../fixtures/analytics/SYNTHETIC_comparison_annual.json";
import definitions from "../fixtures/analytics/metric_definitions.json";
import { companyPage, devicesProfile, devicesSummary } from "../companyFixtures";
import { renderWithClient, stubApi } from "../utils";

const navigation = vi.hoisted(() => ({ search: "", replace: vi.fn() }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/comparisons",
  useRouter: () => ({ replace: navigation.replace }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

const comparison = comparisonFixture as Comparison;
const [devices, industrial] = comparison.companies;

const emptyPage = companyPage([]);
const onePage = companyPage([devicesSummary]);

beforeEach(() => {
  navigation.replace.mockReset();
  navigation.search = "";
});

describe("parseCikList", () => {
  it("keeps valid CIKs, zero-padded, unique and at most six", () => {
    expect(parseCikList("320193, 9990000001,abc,320193")).toEqual(["0000320193", "9990000001"]);
    expect(parseCikList("1,2,3,4,5,6,7")).toHaveLength(6);
    expect(parseCikList(null)).toEqual([]);
  });
});

describe("ComparisonView", () => {
  function stub() {
    return stubApi({
      "/api/v1/companies": { status: 200, body: onePage },
      [`/api/v1/companies/${devices!.cik}`]: { status: 200, body: { ...devicesProfile, cik: devices!.cik, name: devices!.name } },
      [`/api/v1/companies/${industrial!.cik}`]: { status: 200, body: { ...devicesProfile, cik: industrial!.cik, name: industrial!.name } },
      "/api/v1/comparisons": { status: 200, body: comparison },
      "/api/v1/metrics/definitions": { status: 200, body: definitions },
    });
  }

  it("asks for two companies before comparing", async () => {
    stub();
    renderWithClient(<ComparisonView />);
    expect(await screen.findByText("Choose at least two companies")).toBeInTheDocument();
  });

  it("shows alignment warnings with labels and the compared values", async () => {
    navigation.search = `ciks=${devices!.cik},${industrial!.cik}`;
    const fetchMock = stub();
    renderWithClient(<ComparisonView />);

    const warnings = await screen.findByRole("region", { name: "Alignment warnings" });
    expect(within(warnings).getByText("No common period")).toBeInTheDocument();
    expect(within(warnings).getByText("Fiscal years end in different months")).toBeInTheDocument();
    expect(within(warnings).getByText("Period missing for some companies")).toBeInTheDocument();

    const table = screen.getByRole("table", { name: /Metrics compared for FY2024/ });
    expect(within(table).getByText("FY2024 · ends 2024-09-28")).toBeInTheDocument();
    expect(within(table).getByText("Period not reported")).toBeInTheDocument();
    const gross = within(table).getByRole("row", { name: /^Gross margin How is/ });
    const [devicesCell, industrialCell] = within(gross).getAllByRole("cell");
    expect(devicesCell).toHaveTextContent("40.3%");
    expect(industrialCell).toHaveTextContent("Not applicable");
    expect(industrialCell).toHaveAttribute("title", expect.stringMatching(/does not report cost of revenue/));

    const request = fetchMock.mock.calls
      .map(([input]) => new URL(typeof input === "string" ? input : input.url))
      .find((url) => url.pathname === "/api/v1/comparisons");
    expect(request?.searchParams.get("ciks")).toBe(`${devices!.cik},${industrial!.cik}`);
    expect(request?.searchParams.get("view")).toBe("annual");
  });

  it("keeps the selection in the address", async () => {
    navigation.search = `ciks=${devices!.cik},${industrial!.cik}`;
    stub();
    const user = userEvent.setup();
    renderWithClient(<ComparisonView />);
    await screen.findByRole("table", { name: /Metrics compared/ });

    await user.click(screen.getByRole("radio", { name: "TTM" }));
    expect(navigation.replace).toHaveBeenLastCalledWith(
      `/comparisons?ciks=${devices!.cik},${industrial!.cik}&view=ttm`,
      { scroll: false },
    );
    await user.click(await screen.findByRole("button", { name: `Remove ${industrial!.name}` }));
    expect(navigation.replace).toHaveBeenLastCalledWith(`/comparisons?ciks=${devices!.cik}`, { scroll: false });
  });
});

describe("IngestedCompanies", () => {
  it("says no company is ingested instead of showing samples", async () => {
    stubApi({ "/api/v1/companies": { status: 200, body: emptyPage } });
    renderWithClient(<IngestedCompanies />);
    expect(await screen.findByText("No companies ingested yet")).toBeInTheDocument();
    expect(screen.queryByRole("listitem")).toBeNull();
  });

  it("lists ingested companies from the API, most recently ingested first", async () => {
    const fetchMock = stubApi({ "/api/v1/companies": { status: 200, body: onePage } });
    renderWithClient(<IngestedCompanies />);
    const first = onePage.items[0]!;
    expect(await screen.findByRole("link", { name: first.name })).toHaveAttribute(
      "href",
      `/companies/${first.cik}`,
    );
    const [input] = fetchMock.mock.calls[0]!;
    const url = new URL(typeof input === "string" ? input : input.url);
    expect(url.searchParams.get("sort")).toBe("last_ingested");
  });
});
