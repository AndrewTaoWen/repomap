import { test } from "node:test";
import assert from "node:assert/strict";
import { Catalog } from "../src/shopkit/catalog";

test("add and price", () => {
  const catalog = new Catalog();
  catalog.add("pen", 1.5);
  assert.equal(catalog.priceOf("pen"), 1.5);
});

test("negative price rejected", () => {
  assert.throws(() => new Catalog().add("pen", -1), RangeError);
});

test("unknown product", () => {
  assert.throws(() => new Catalog().priceOf("nope"));
});
