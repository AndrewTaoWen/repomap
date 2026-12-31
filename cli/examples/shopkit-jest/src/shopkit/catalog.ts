export class Catalog {
  private prices = new Map<string, number>();

  add(sku: string, price: number): void {
    if (price < 0) {
      throw new RangeError("price can't be negative");
    }
    this.prices.set(sku, price);
  }

  priceOf(sku: string): number {
    const price = this.prices.get(sku);
    if (price === undefined) {
      throw new Error(`unknown product ${JSON.stringify(sku)}`);
    }
    return price;
  }

  has(sku: string): boolean {
    return this.prices.has(sku);
  }
}
