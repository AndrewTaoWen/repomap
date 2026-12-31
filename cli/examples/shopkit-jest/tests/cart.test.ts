import { beforeAll, describe, expect, test } from "@jest/globals";
import { Cart } from "../src/shopkit/cart";
import { Catalog } from "../src/shopkit/catalog";

describe("Cart", () => {
  let catalog: Catalog;

  // built once for the whole block: every test below depends on Catalog.add
  beforeAll(() => {
    catalog = new Catalog();
    catalog.add("pen", 1.5);
    catalog.add("book", 12.0);
  });

  test("item count", () => {
    const cart = new Cart(catalog);
    cart.add("pen", 3);
    expect(cart.itemCount()).toBe(3);
  });

  test("subtotal", () => {
    const cart = new Cart(catalog);
    cart.add("pen", 2);
    cart.add("book");
    expect(cart.subtotal()).toBe(15.0);
  });

  test("unknown sku", () => {
    expect(() => new Cart(catalog).add("lamp")).toThrow();
  });
});
