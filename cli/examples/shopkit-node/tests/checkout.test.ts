import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { Cart } from "../src/shopkit/cart";
import { Catalog } from "../src/shopkit/catalog";
import { receipt, total } from "../src/shopkit/checkout";

let cart: Cart;

beforeEach(() => {
  const catalog = new Catalog();
  catalog.add("pen", 1.5);
  catalog.add("book", 12.0);
  cart = new Cart(catalog);
  cart.add("book", 2);
});

test("total with tax", () => {
  assert.equal(total(cart, "CA"), 25.74);
});

test("total no tax region", () => {
  assert.equal(total(cart, "OR"), 24.0);
});

test("total with coupon", async () => {
  // async on purpose: the recorder must keep this test's calls under this test
  await Promise.resolve();
  assert.equal(total(cart, "OR", "HALF"), 12.0);
});

test("receipt", () => {
  assert.equal(receipt(cart, "NY"), "book x2\nTotal: $24.96");
});
