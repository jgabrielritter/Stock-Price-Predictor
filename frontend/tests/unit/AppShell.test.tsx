import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AppShell } from "@/components/shell/AppShell";

import { navigation } from "../setup";
import { healthyRoutes, renderWithClient, stubApi } from "../utils";

describe("AppShell", () => {
  it("renders all nine destinations and marks the current page", () => {
    stubApi(healthyRoutes);
    navigation.pathname = "/data-sources";
    renderWithClient(<AppShell><p>content</p></AppShell>);

    const nav = screen.getByRole("navigation", { name: "Main" });
    const links = within(nav).getAllByRole("link");
    expect(links).toHaveLength(9);
    expect(within(nav).getByRole("link", { name: /Data sources/ })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: /Companies/ })).not.toHaveAttribute("aria-current");
    expect(within(nav).getByRole("link", { name: /Reports/ })).not.toHaveTextContent("Phase");
    expect(within(nav).getByRole("link", { name: /Forecasting/ })).not.toHaveTextContent("Phase");
    expect(within(nav).getByRole("link", { name: /Risk analytics/ })).not.toHaveTextContent("Phase");
    expect(screen.getByText("content")).toBeInTheDocument();
  });

  it("opens and closes the mobile menu", async () => {
    stubApi(healthyRoutes);
    const user = userEvent.setup();
    renderWithClient(<AppShell><p>content</p></AppShell>);

    const toggle = screen.getByRole("button", { name: "Menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(screen.getByRole("button", { name: "Close menu" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("navigation", { name: "Main" })).toHaveLength(2);

    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Menu" })).toHaveAttribute("aria-expanded", "false");

    await user.click(screen.getByRole("button", { name: "Menu" }));
    const mobileNav = screen.getAllByRole("navigation", { name: "Main" })[1];
    await user.click(within(mobileNav).getByRole("link", { name: /Settings/ }));
    expect(screen.getByRole("button", { name: "Menu" })).toBeInTheDocument();
  });

  it("shows infrastructure and data status separately in the status strip", async () => {
    stubApi(healthyRoutes);
    renderWithClient(<AppShell><p>content</p></AppShell>);
    const strip = screen.getByRole("link", { name: "System status" });
    expect(await within(strip).findByText("Online")).toBeInTheDocument();
    expect(await within(strip).findByText("Healthy")).toBeInTheDocument();
    expect(await within(strip).findByText("None ingested yet")).toBeInTheDocument();
  });
});
