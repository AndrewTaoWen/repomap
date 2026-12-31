import { before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { Cart } from "../src/shopkit/cart";
import { Catalog } from "../src/shopkit/catalog";

describe("Cart", () => {
  let catalog: Catalog;

  // built once for the whole block: every test below depends on Catalog.add
  before(() => {
    catalog = new Catalog();
    catalog.add("pen", 1.5);
    catalog.add("book", 12.0);
  });

  test("item count", () => {
    const cart = new Cart(catalog);
    cart.add("pen", 3);
    assert.equal(cart.itemCount(), 3);
  });

  test("subtotal", () => {
    const cart = new Cart(catalog);
    cart.add("pen", 2);
    cart.add("book");
    assert.equal(cart.subtotal(), 15.0);
  });

  test("unknown sku", () => {
    assert.throws(() => new Cart(catalog).add("lamp"));
  });
});
