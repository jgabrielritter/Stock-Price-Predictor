"use client";

import { useState } from "react";

import { Panel } from "@/components/ui/Panel";
import { ErrorNotice, LoadingRows } from "@/components/ui/QueryStates";
import { Segmented } from "@/features/analytics/ViewToggle";
import type { PortfolioRisk } from "@/lib/api/client";
import { usePortfolioRisk } from "@/lib/api/queries";
import { formatDate, formatMoney, formatPercent, parseDecimal } from "@/lib/format";
import { ExportMenu } from "@/features/reports/ExportMenu";

import { WINDOW_LABELS, WINDOW_TITLES, WINDOWS, type WindowOption } from "./labels";
import { ConcentrationGrid, ReturnMeasureGrid, RiskContext, RiskWarnings } from "./Measures";

function HoldingWeights({ risk }: { risk: PortfolioRisk }) {
  if (risk.holdings.length === 0) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <caption className="sr-only">Holding weights and sectors</caption>
        <thead>
          <tr className="border-b border-line text-left text-faint">
            <th scope="col" className="py-2 pr-4 font-normal">Symbol</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Market value</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">Weight</th>
            <th scope="col" className="py-2 font-normal">Sector (SIC division)</th>
          </tr>
        </thead>
        <tbody>
          {risk.holdings.map((holding) => (
            <tr key={holding.symbol} className="border-b border-line/60">
              <th scope="row" className="py-2 pr-4 text-left font-medium text-ink">{holding.symbol}</th>
              <td className="py-2 pr-4 text-right tabular-nums">
                {formatMoney(parseDecimal(holding.market_value), risk.base_currency)}
              </td>
              <td className="py-2 pr-4 text-right tabular-nums">{formatPercent(parseDecimal(holding.weight), 1)}</td>
              <td className="py-2 text-muted">
                {holding.division_name ? `${holding.division_name} (SIC ${holding.sic_code})` : "Unclassified"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PortfolioRiskPanel({ portfolioId }: { portfolioId: number }) {
  const [window, setWindow] = useState<WindowOption>("252");
  const query = usePortfolioRisk(portfolioId, Number(window));
  const risk = query.data;
  const sector = risk?.sector_concentration;
  return (
    <Panel
      title="Risk"
      description="Historical risk of the portfolio's time-weighted returns (deposits and withdrawals removed), and how concentrated its holdings are."
      actions={
        <Segmented
          legend="Window"
          name="portfolio-risk-window"
          options={WINDOWS}
          labels={WINDOW_LABELS}
          titles={WINDOW_TITLES}
          value={window}
          onChange={setWindow}
        />
      }
    >
      {query.isPending ? <LoadingRows label="Computing portfolio risk" /> : null}
      {query.isError ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : null}
      {risk && sector ? (
        <div className="space-y-5" aria-busy={query.isFetching || undefined}>
          <RiskContext window={risk.window} benchmark={risk.benchmark} riskFree={risk.risk_free} />
          <ReturnMeasureGrid measures={risk.measures} />
          <section aria-label="Concentration" className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">
              Concentration{risk.as_of ? <span className="font-normal text-faint"> at {formatDate(risk.as_of)}</span> : null}
            </h3>
            <ConcentrationGrid concentration={risk.concentration} label="Holding concentration" />
            <ConcentrationGrid concentration={sector.concentration} label="Sector concentration" />
            {sector.divisions.length > 0 || parseDecimal(sector.unclassified_weight) ? (
              <p className="text-sm text-muted">
                By sector:{" "}
                {sector.divisions.map((d) => `${d.division_name} ${formatPercent(parseDecimal(d.weight), 1)}`).join(" · ")}
                {parseDecimal(sector.unclassified_weight)
                  ? `${sector.divisions.length > 0 ? " · " : ""}Unclassified ${formatPercent(parseDecimal(sector.unclassified_weight), 1)}`
                  : ""}
              </p>
            ) : null}
            <HoldingWeights risk={risk} />
            <p className="text-xs text-faint">{sector.classification}</p>
          </section>
          <RiskWarnings warnings={risk.warnings} />
          <ExportMenu params={{ type: "portfolio_risk", portfolio_id: portfolioId, window: Number(window) }} label="Export portfolio risk" />
        </div>
      ) : null}
    </Panel>
  );
}
