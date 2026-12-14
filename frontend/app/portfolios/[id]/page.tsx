import type { Metadata } from "next";

import { PortfolioDetail } from "@/features/portfolios/PortfolioDetail";

// Portfolio ids are only known per request, and the data is local-only and loads client-side.
export const instant = false;

type Params = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { id } = await params;
  return { title: `Portfolio ${id}` };
}

export default async function PortfolioPage({ params }: Params) {
  const { id } = await params;
  return <PortfolioDetail id={id} />;
}
