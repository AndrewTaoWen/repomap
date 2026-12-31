import { it } from "mocha";
import assert from "node:assert/strict";
import { applyCoupon, bulkDiscount } from "../src/shopkit/discounts";

it("coupon", () => {
  assert.equal(applyCoupon(100, "SAVE10"), 90);
});

it("no coupon", () => {
  assert.equal(applyCoupon(100, null), 100);
});

it("bad coupon", () => {
  assert.throws(() => applyCoupon(100, "FREE"));
});

it("bulk threshold", () => {
  assert.equal(bulkDiscount(9), 0.0);
  assert.equal(bulkDiscount(10), 0.05);
});
