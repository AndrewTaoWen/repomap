/** Round a dollar amount to whole cents, halves up. Shifting by exponent avoids 2.675 * 100 = 267.49999. */
export function roundCents(amount: number): number {
  return Number(Math.round(Number(`${amount}e2`)) + "e-2");
}

const SYMBOLS: Record<string, string> = { USD: "$", EUR: "€" };

export function formatPrice(amount: number, currency = "USD"): string {
  const symbol = SYMBOLS[currency] ?? `${currency} `;
  return symbol + amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
