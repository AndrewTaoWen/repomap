import type { Discount } from "./discounts";
import type { Item } from "./totals";

/** Where the cart is kept between visits. Tests pass their own store. */
export interface CartStore {
  save(items: Item[], discount: Discount | null): void;
}

export function saveCart(store: CartStore, items: Item[], discount: Discount | null): void {
  store.save(items.filter(item => item.qty > 0), discount);
}
