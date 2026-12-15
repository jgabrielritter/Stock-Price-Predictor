import type { ReportFormat, ReportType } from "@/lib/api/client";

export const FORMATS: readonly ReportFormat[] = ["xlsx", "pdf", "csv"];

export const FORMAT_LABELS: Record<ReportFormat, string> = {
  csv: "CSV",
  xlsx: "Excel",
  pdf: "PDF",
};

export const TYPE_LABELS: Record<ReportType, string> = {
  company_summary: "Company summary",
  comparison: "Comparison",
  portfolio: "Portfolio",
  security_risk: "Security risk",
  portfolio_risk: "Portfolio risk",
  forecast: "Forecast",
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
