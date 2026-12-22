import type { Cart } from "./cart";

/** Old CSV export. Nothing in the test suite calls it. */
export function toCsv(cart: Cart): string {
  const rows = ["sku,qty,price"];
  for (const [sku, qty] of [...cart.lines.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    rows.push(`${sku},${qty},${cart.catalog.priceOf(sku)}`);
  }
  return rows.join("\n");
}
