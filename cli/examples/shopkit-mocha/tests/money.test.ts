import { it } from "mocha";
import assert from "node:assert/strict";
import { formatPrice, roundCents } from "../src/shopkit/money";

it("round half up", () => {
  assert.equal(roundCents(2.675), 2.68);
});

it("round already exact", () => {
  assert.equal(roundCents(3.1), 3.1);
});

it("format usd", () => {
  assert.equal(formatPrice(1234.5), "$1,234.50");
});

it("format eur", () => {
  assert.equal(formatPrice(3, "EUR"), "€3.00");
});
