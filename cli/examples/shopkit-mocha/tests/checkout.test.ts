import { it } from "mocha";
import assert from "node:assert/strict";
import { Cart } from "../src/shopkit/cart";
import { Catalog } from "../src/shopkit/catalog";
import { receipt, total } from "../src/shopkit/checkout";

// Each test builds its cart here rather than in a top-level beforeEach: Mocha runs a file's top-level hooks before
// every test of every file, which would make all 18 tests depend on Cart.add.
function bookCart(): Cart {
  const catalog = new Catalog();
  catalog.add("pen", 1.5);
  catalog.add("book", 12.0);
  const cart = new Cart(catalog);
  cart.add("book", 2);
  return cart;
}

it("total with tax", () => {
  const cart = bookCart();
  assert.equal(total(cart, "CA"), 25.74);
});

it("total no tax region", () => {
  const cart = bookCart();
  assert.equal(total(cart, "OR"), 24.0);
});

it("total with coupon", async () => {
  // async on purpose: the recorder must keep this test's calls under this test
  const cart = bookCart();
  await Promise.resolve();
  assert.equal(total(cart, "OR", "HALF"), 12.0);
});

it("receipt", () => {
  const cart = bookCart();
  assert.equal(receipt(cart, "NY"), "book x2\nTotal: $24.96");
});
