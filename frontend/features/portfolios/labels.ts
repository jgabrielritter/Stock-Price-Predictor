import type { PortfolioPerformance, PortfolioWarning, TransactionType } from "@/lib/api/client";
import { ApiError } from "@/lib/api/client";

export const TRANSACTION_LABELS: Record<TransactionType, string> = {
  deposit: "Deposit",
  withdrawal: "Withdrawal",
  buy: "Buy",
  sell: "Sell",
  dividend: "Dividend",
  fee: "Fee",
  split: "Split",
};

export const TRANSACTION_ORDER: readonly TransactionType[] = [
  "deposit",
  "buy",
  "sell",
  "dividend",
  "split",
  "fee",
  "withdrawal",
];

/** Which inputs each transaction type takes. Mirrors the API's per-type rules. */
export const TRANSACTION_FIELDS: Record<
  TransactionType,
  { symbol: boolean; quantity: boolean; price: boolean; fees: boolean; amount: boolean; splitRatio: boolean }
> = {
  deposit: { symbol: false, quantity: false, price: false, fees: false, amount: true, splitRatio: false },
  withdrawal: { symbol: false, quantity: false, price: false, fees: false, amount: true, splitRatio: false },
  buy: { symbol: true, quantity: true, price: true, fees: true, amount: false, splitRatio: false },
  sell: { symbol: true, quantity: true, price: true, fees: true, amount: false, splitRatio: false },
  dividend: { symbol: true, quantity: false, price: false, fees: false, amount: true, splitRatio: false },
  fee: { symbol: false, quantity: false, price: false, fees: false, amount: true, splitRatio: false },
  split: { symbol: true, quantity: false, price: false, fees: false, amount: false, splitRatio: true },
};

export const COST_BASIS_LABELS = { fifo: "FIFO", average_cost: "Average cost" } as const;

export const WARNING_TITLES: Record<PortfolioWarning["code"], string> = {
  unpriced_position: "Unpriced position",
  stale_price: "Stale price",
  user_provided_prices: "User-provided prices",
  negative_cash: "Negative cash",
  currency_mismatch: "Currency mismatch",
  price_warnings: "Price warnings",
  prices_withheld: "Prices withheld",
};

const UNAVAILABLE: Record<string, string> = {
  no_transactions: "No transactions yet.",
  missing_price: "A held security has no price for part of the period.",
  negative_cash: "Cash goes below zero, so returns cannot be measured.",
  no_capital: "The portfolio has value without any deposit.",
  negative_capital: "Withdrawals exceed the portfolio value.",
  ledger_error: "The ledger cannot be replayed.",
};

export function unavailableTitle(performance: PortfolioPerformance): string {
  return UNAVAILABLE[performance.reason ?? ""] ?? "Performance is unavailable.";
}

/** True when the API refused a feature because it only runs in a local environment. */
export function isLocalOnlyRefusal(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === 403 &&
    error.problem?.type === "urn:finsight:problem:local-only-feature"
  );
}

/** The detail of a rejected write, with every listed problem when the API sent some. */
export function writeErrorLines(error: unknown): string[] {
  if (!(error instanceof ApiError)) return ["The request failed."];
  const problems = error.problem?.problems ?? [];
  const validation = (error.problem?.errors ?? []).map((issue) => {
    const field = issue.loc.filter((part) => part !== "body").join(".");
    const message = issue.msg.replace(/^Value error, /, "");
    return field ? `${field}: ${message}` : message;
  });
  return [error.message, ...problems, ...validation];
}
