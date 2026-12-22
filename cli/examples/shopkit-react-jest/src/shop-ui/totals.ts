import { useMemo } from "react";
import type { Discount } from "./discounts";

export interface Item {
  sku: string;
  name: string;
  price: number;
  qty: number;
}

export interface Totals {
  subtotal: number;
  discount: number;
  total: number;
}

export function roundCents(amount: number): number {
  return Math.round(amount * 100) / 100;
}

/** What the cart costs, with the discount taken off. */
export function totalsFor(items: Item[], discount: Discount | null): Totals {
  const subtotal = roundCents(items.reduce((sum, item) => sum + item.price * item.qty, 0));
  const off = discount ? roundCents((subtotal * discount.percent) / 100) : 0;
  return { subtotal, discount: off, total: roundCents(subtotal - off) };
}

/** The cart's totals, worked out again only when the items or the discount change. */
export function useCartTotals(items: Item[], discount: Discount | null): Totals {
  return useMemo(() => totalsFor(items, discount), [items, discount]);
}
