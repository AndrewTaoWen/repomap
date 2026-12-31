import { Catalog } from "./catalog";

export class Cart {
  catalog: Catalog;
  lines: Map<string, number>;

  constructor(catalog: Catalog) {
    this.catalog = catalog;
    this.lines = new Map();
  }

  add(sku: string, qty = 1): void {
    if (!this.catalog.has(sku)) {
      throw new Error(`unknown product ${JSON.stringify(sku)}`);
    }
    this.lines.set(sku, (this.lines.get(sku) ?? 0) + qty);
  }

  itemCount(): number {
    let count = 0;
    for (const qty of this.lines.values()) count += qty;
    return count;
  }

  subtotal(): number {
    let sum = 0;
    for (const [sku, qty] of this.lines) sum += this.catalog.priceOf(sku) * qty;
    return sum;
  }
}
