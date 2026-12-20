// Pure helpers shared by the finance screens (unit-tested in finance.test.mjs).

export type VendorKind = "evo" | "sarlz" | "mtf" | "other";

export function vendorKind(code: string, isPersonal: boolean): VendorKind {
  if (isPersonal) return "mtf";
  const c = code.toUpperCase();
  if (c === "EVO") return "evo";
  if (c === "SARLZ") return "sarlz";
  return "other";
}

/** Money arrives from the API as decimal strings; never use floats for arithmetic. */
export function toCents(value: string | number | null | undefined): number {
  if (value === null || value === undefined || value === "") return 0;
  const negative = String(value).trim().startsWith("-");
  const [whole, frac = ""] = String(value).trim().replace("-", "").split(".");
  const cents = Number(whole || "0") * 100 + Number((frac + "00").slice(0, 2));
  return negative ? -cents : cents;
}

export function formatPkr(value: string | number | null | undefined): string {
  const cents = toCents(value);
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const whole = Math.floor(abs / 100).toLocaleString("en-PK");
  const frac = String(abs % 100).padStart(2, "0");
  return `${sign}Rs ${whole}.${frac}`;
}

export type AllocationState = "unallocated" | "partial" | "allocated" | "over_allocated";

export function allocationState(allocated: number, qty: number): AllocationState {
  if (allocated <= 0) return "unallocated";
  if (allocated === qty) return "allocated";
  return allocated < qty ? "partial" : "over_allocated";
}

export function shortageFor(requested: number, available: number): number {
  return Math.max(requested - Math.max(available, 0), 0);
}

/** Balance wording: positive = we owe the vendor. */
export function balanceLabel(value: string): { text: string; tone: "owe" | "advance" | "clear" } {
  const cents = toCents(value);
  if (cents > 0) return { text: `You owe ${formatPkr(value)}`, tone: "owe" };
  if (cents < 0) return { text: `Advance paid ${formatPkr(String(-cents / 100))}`, tone: "advance" };
  return { text: "Settled", tone: "clear" };
}

/** One id per form submission so a double-click or retry can never post twice. */
export function newRequestId(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export const LEDGER_TYPE_LABEL: Record<string, string> = {
  allocation_payable: "Order payable",
  sourcing_expense: "Sourcing expense",
  manual_addition: "Manual addition",
  manual_deduction: "Manual deduction",
  payment: "Payment",
  settlement: "Settlement",
  cancellation_credit: "Cancellation credit",
  return_credit: "Return credit",
  correction: "Correction",
  reversal: "Reversal",
};

export function isMoneyValid(input: string): boolean {
  return /^\d{1,12}(\.\d{1,2})?$/.test(input.trim()) && toCents(input) > 0;
}

export const SOURCING_TONE = {
  draft: "muted",
  awaiting_response: "info",
  quoted: "warn",
  decided: "good",
  cancelled: "bad",
} as const;
