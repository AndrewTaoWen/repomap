import { expect, test } from "@jest/globals";
import { applyCoupon, bulkDiscount } from "../src/shopkit/discounts";

test("coupon", () => {
  expect(applyCoupon(100, "SAVE10")).toBe(90);
});

test("no coupon", () => {
  expect(applyCoupon(100, null)).toBe(100);
});

test("bad coupon", () => {
  expect(() => applyCoupon(100, "FREE")).toThrow();
});

test("bulk threshold", () => {
  expect(bulkDiscount(9)).toBe(0.0);
  expect(bulkDiscount(10)).toBe(0.05);
});
