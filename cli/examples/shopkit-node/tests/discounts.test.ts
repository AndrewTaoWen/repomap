import { test } from "node:test";
import assert from "node:assert/strict";
import { applyCoupon, bulkDiscount } from "../src/shopkit/discounts";

test("coupon", () => {
  assert.equal(applyCoupon(100, "SAVE10"), 90);
});

test("no coupon", () => {
  assert.equal(applyCoupon(100, null), 100);
});

test("bad coupon", () => {
  assert.throws(() => applyCoupon(100, "FREE"));
});

test("bulk threshold", () => {
  assert.equal(bulkDiscount(9), 0.0);
  assert.equal(bulkDiscount(10), 0.05);
});
