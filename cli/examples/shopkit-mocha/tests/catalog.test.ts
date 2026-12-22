import { it } from "mocha";
import assert from "node:assert/strict";
import { Catalog } from "../src/shopkit/catalog";

it("add and price", () => {
  const catalog = new Catalog();
  catalog.add("pen", 1.5);
  assert.equal(catalog.priceOf("pen"), 1.5);
});

it("negative price rejected", () => {
  assert.throws(() => new Catalog().add("pen", -1), RangeError);
});

it("unknown product", () => {
  assert.throws(() => new Catalog().priceOf("nope"));
});
