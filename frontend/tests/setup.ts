import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

export const navigation = { pathname: "/", push: vi.fn() };

vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
  useRouter: () => ({ push: navigation.push }),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  navigation.pathname = "/";
  navigation.push.mockReset();
});
