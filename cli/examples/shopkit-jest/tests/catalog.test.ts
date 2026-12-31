import { expect, test } from "@jest/globals";
import { Catalog } from "../src/shopkit/catalog";

test("add and price", () => {
  const catalog = new Catalog();
  catalog.add("pen", 1.5);
  expect(catalog.priceOf("pen")).toBe(1.5);
});

test("negative price rejected", () => {
  expect(() => new Catalog().add("pen", -1)).toThrow(RangeError);
});

test("unknown product", () => {
  expect(() => new Catalog().priceOf("nope")).toThrow();
});
