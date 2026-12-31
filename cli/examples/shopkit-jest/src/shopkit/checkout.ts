import type { Cart } from "./cart";
import { applyCoupon, bulkDiscount } from "./discounts";
import { formatPrice, roundCents } from "./money";
import { taxFor } from "./tax";

export function total(cart: Cart, region: string, coupon: string | null = null): number {
  let amount = applyCoupon(cart.subtotal(), coupon);
  amount *= 1 - bulkDiscount(cart.itemCount());
  return roundCents(amount + taxFor(amount, region));
}

export function receipt(cart: Cart, region: string, coupon: string | null = null): string {
  const lines = [...cart.lines.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([sku, qty]) => `${sku} x${qty}`);
  lines.push(`Total: ${formatPrice(total(cart, region, coupon))}`);
  return lines.join("\n");
}
