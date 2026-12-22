import { beforeEach, expect, test } from "@jest/globals";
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
  expect(total(cart, "CA")).toBe(25.74);
});

test("total no tax region", () => {
  expect(total(cart, "OR")).toBe(24.0);
});

test("total with coupon", async () => {
  // async on purpose: the recorder must keep this test's calls under this test
  await Promise.resolve();
  expect(total(cart, "OR", "HALF")).toBe(12.0);
});

test("receipt", () => {
  expect(receipt(cart, "NY")).toBe("book x2\nTotal: $24.96");
});
