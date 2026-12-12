import type { Metadata } from "next";

import { CompanyProfile } from "@/features/companies/CompanyProfile";

// Any 10-digit CIK is a valid address, so this route renders per request; the shell's
// current-path highlighting and the CIK are only known then. Company data loads client-side.
export const instant = false;

type Params = { params: Promise<{ cik: string }> };

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { cik } = await params;
  return { title: `Company ${cik}` };
}

export default async function CompanyPage({ params }: Params) {
  const { cik } = await params;
  return <CompanyProfile cik={cik} />;
}
