import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CompanyDirectory } from "@/features/companies/CompanyDirectory";
import { CompanyProfile } from "@/features/companies/CompanyProfile";

import {
  DEVICES,
  companyPage,
  dataQuality,
  devicesProfile,
  devicesSummary,
  epsFact,
  factPage,
  filingPage,
  invalidFact,
  revenueFy,
  revenueLineage,
} from "../companyFixtures";
import { databaseUnavailableProblem, renderWithClient, stubApi } from "../utils";

const notFound = {
  type: "urn:finsight:problem:not-found",
  title: "Not found",
  status: 404,
  detail: "Company 0000000042 is not registered.",
  instance: "/api/v1/companies/0000000042",
  request_id: "x",
};

function requestedQuery(fetchMock: ReturnType<typeof stubApi>, path: string): URLSearchParams[] {
  return fetchMock.mock.calls
    .map(([input]) => new URL(typeof input === "string" ? input : input.url))
    .filter((url) => url.pathname === path)
    .map((url) => url.searchParams);
}

describe("CompanyDirectory", () => {
  it("explains how companies arrive when none are ingested", async () => {
    stubApi({ "/api/v1/companies": { status: 200, body: companyPage([]) } });
    renderWithClient(<CompanyDirectory />);
    expect(await screen.findByText("No companies ingested yet")).toBeInTheDocument();
    expect(screen.getByText(/SEC_USER_AGENT/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("lists companies with links to their profiles", async () => {
    stubApi({ "/api/v1/companies": { status: 200, body: companyPage([devicesSummary]) } });
    renderWithClient(<CompanyDirectory />);
    const table = await screen.findByRole("table", { name: "Companies" });
    const link = within(table).getByRole("link", { name: devicesSummary.name });
    expect(link).toHaveAttribute("href", `/companies/${DEVICES}`);
    expect(within(table).getByText("FXDV")).toBeInTheDocument();
    expect(within(table).getByText("55")).toBeInTheDocument();
    expect(within(table).getByText("Succeeded")).toBeInTheDocument();
  });

  it("searches and sorts through the API, and says when nothing matches", async () => {
    const fetchMock = stubApi({ "/api/v1/companies": { status: 200, body: companyPage([]) } });
    const user = userEvent.setup();
    renderWithClient(<CompanyDirectory />);
    await screen.findByText("No companies ingested yet");
    await user.type(screen.getByLabelText("Name, ticker or CIK"), "zzz");
    await user.click(screen.getByRole("button", { name: "Search companies" }));
    expect(await screen.findByText("No company matches this search")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Sort by"), "latest_filing_date");
    const queries = requestedQuery(fetchMock, "/api/v1/companies");
    expect(queries.some((q) => q.get("q") === "zzz")).toBe(true);
    expect(queries.at(-1)?.get("sort")).toBe("latest_filing_date");
  });

  it("pages through results", async () => {
    const fetchMock = stubApi({
      "/api/v1/companies": { status: 200, body: companyPage([devicesSummary], 60) },
    });
    const user = userEvent.setup();
    renderWithClient(<CompanyDirectory />);
    expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
    expect(requestedQuery(fetchMock, "/api/v1/companies").at(-1)?.get("page")).toBe("2");
  });

  it("shows the API problem when the database is down", async () => {
    stubApi({ "/api/v1/companies": { status: 503, body: databaseUnavailableProblem } });
    renderWithClient(<CompanyDirectory />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Database unavailable");
  });
});

const profileRoutes = {
  [`/api/v1/companies/${DEVICES}`]: { status: 200, body: devicesProfile },
  [`/api/v1/companies/${DEVICES}/facts`]: {
    status: 200,
    body: factPage([revenueFy, invalidFact, epsFact]),
  },
  [`/api/v1/companies/${DEVICES}/facts/${revenueFy.id}/source`]: {
    status: 200,
    body: revenueLineage,
  },
  [`/api/v1/companies/${DEVICES}/filings`]: { status: 200, body: filingPage },
  [`/api/v1/companies/${DEVICES}/data-quality`]: { status: 200, body: dataQuality },
};

describe("CompanyProfile", () => {
  it("shows identification, availability and identifier history", async () => {
    stubApi(profileRoutes);
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: devicesProfile.name }),
    ).toBeInTheDocument();
    const availability = screen.getByRole("region", { name: "Financial data availability" });
    expect(within(availability).getByText(/2 of 10 metrics/)).toBeInTheDocument();
    expect(within(availability).getByText(/Missing: free cash flow/)).toBeInTheDocument();
    const history = screen.getByRole("table", { name: "Identifier history" });
    expect(within(history).getByText("Fixture Gadgets Corp. (SYNTHETIC)")).toBeInTheDocument();
    expect(within(history).getByText("Former")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View on SEC EDGAR" })).toHaveAttribute(
      "href",
      devicesProfile.sec_company_url,
    );
  });

  it("shows unrounded-source values, hides invalid ones and labels units", async () => {
    stubApi(profileRoutes);
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    const table = await screen.findByRole("table", { name: "Normalized financial facts" });
    expect(within(table).getByText("$421.50M")).toHaveAttribute("title", "421,500,000");
    expect(within(table).getByText("$1.24/share")).toBeInTheDocument();
    expect(within(table).getByText("Invalid")).toBeInTheDocument();
    expect(within(table).getByText("—")).toBeInTheDocument();
    expect(within(table).queryByText("$0")).not.toBeInTheDocument();
    expect(within(table).getByText(/restated/)).toBeInTheDocument();
  });

  it("drills down from a value to the SEC fact and filing behind it", async () => {
    stubApi(profileRoutes);
    const user = userEvent.setup();
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    await screen.findByRole("table", { name: "Normalized financial facts" });
    await user.click(screen.getByRole("button", { name: "Source of Revenue FY2024" }));
    const source = await screen.findByRole("region", { name: "Source of the selected value" });
    const lineage = await within(source).findByRole("table", { name: "Original SEC facts" });
    expect(within(lineage).getByText("us-gaap:Revenues")).toBeInTheDocument();
    expect(within(lineage).getByText("421,500,000 USD")).toBeInTheDocument();
    expect(
      within(lineage).getByRole("link", { name: "10-K/A 9990000001-25-000002" }),
    ).toHaveAttribute("href", revenueLineage.lineage[0]?.filing.archive_url);
    expect(within(source).getByText(/First reported as 420,000,000/)).toBeInTheDocument();
    expect(within(source).getByText(revenueLineage.attribution)).toBeInTheDocument();
    await user.click(within(source).getByRole("button", { name: "Close source" }));
    expect(screen.queryByRole("region", { name: "Source of the selected value" })).toBeNull();
  });

  it("passes fact filters to the API", async () => {
    const fetchMock = stubApi(profileRoutes);
    const user = userEvent.setup();
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    await screen.findByRole("table", { name: "Normalized financial facts" });
    await user.selectOptions(screen.getByLabelText("Statement"), "balance_sheet");
    await user.selectOptions(screen.getByLabelText("Frequency"), "quarterly");
    const last = requestedQuery(fetchMock, `/api/v1/companies/${DEVICES}/facts`).at(-1);
    expect(last?.get("statement")).toBe("balance_sheet");
    expect(last?.get("frequency")).toBe("quarterly");
  });

  it("lists filings and data-quality findings", async () => {
    stubApi(profileRoutes);
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    const filings = await screen.findByRole("table", { name: "Filings" });
    expect(within(filings).getByText("· amendment")).toBeInTheDocument();
    const quality = screen.getByRole("region", { name: "Data quality" });
    expect(await within(quality).findByText("75.0%")).toBeInTheDocument();
    expect(within(quality).getByText("us-gaap:LongTermDebt")).toBeInTheDocument();
    expect(within(quality).getByText(/excluded · 2 facts · Includes the current portion/)).toBeInTheDocument();
    expect(within(quality).getByText("1 duplicate fact was skipped.")).toBeInTheDocument();
  });

  it("says when a company is not registered", async () => {
    stubApi({ "/api/v1/companies/0000000042": { status: 404, body: notFound } });
    renderWithClient(<CompanyProfile cik="0000000042" />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Company not registered" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("is not registered");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("shows a no-data state for a company without facts", async () => {
    stubApi({
      ...profileRoutes,
      [`/api/v1/companies/${DEVICES}/facts`]: { status: 200, body: factPage([]) },
    });
    renderWithClient(<CompanyProfile cik={DEVICES} />);
    expect(await screen.findByText("No normalized facts")).toBeInTheDocument();
  });
});
