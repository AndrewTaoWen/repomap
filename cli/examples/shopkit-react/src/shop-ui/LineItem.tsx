import { memo } from "react";
import type { Item } from "./totals";

/** One row of the cart. It re-renders only when its own item or handler changes. */
export const LineItem = memo(function LineItem({ item, onRemove }: { item: Item; onRemove: (sku: string) => void }) {
  return (
    <li>
      <span>{item.name}</span> × {item.qty} <span>${(item.price * item.qty).toFixed(2)}</span>
      <button onClick={() => onRemove(item.sku)}>Remove {item.name}</button>
    </li>
  );
});
