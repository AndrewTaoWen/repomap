import { useCallback, useEffect, useState } from "react";
import { DiscountForm } from "./DiscountForm";
import { LineItem } from "./LineItem";
import { Discount, parseCode } from "./discounts";
import { CartStore, saveCart } from "./storage";
import { Item, useCartTotals } from "./totals";

/** The cart: its items, a discount code box, and the totals. Saves the cart after every change. */
export function CartPage({ initialItems, store }: { initialItems: Item[]; store: CartStore }) {
  const [items, setItems] = useState(initialItems);
  const [discount, setDiscount] = useState<Discount | null>(null);
  const totals = useCartTotals(items, discount);

  useEffect(() => {
    saveCart(store, items, discount);
  }, [store, items, discount]);

  const remove = useCallback((sku: string) => {
    setItems(current => current.filter(item => item.sku !== sku));
  }, []);

  function applyCode(text: string): boolean {
    const parsed = parseCode(text);
    if (parsed) setDiscount(parsed);
    return parsed !== null;
  }

  return (
    <main>
      <h1>Your cart</h1>
      {items.length === 0 ? <p>Your cart is empty</p> : (
        <ul>
          {items.map(item => <LineItem key={item.sku} item={item} onRemove={remove} />)}
        </ul>
      )}
      <DiscountForm onApply={applyCode} />
      <p>Subtotal ${totals.subtotal.toFixed(2)}</p>
      {discount && <p>Discount {discount.code}: −${totals.discount.toFixed(2)}</p>}
      <p>Total ${totals.total.toFixed(2)}</p>
    </main>
  );
}
