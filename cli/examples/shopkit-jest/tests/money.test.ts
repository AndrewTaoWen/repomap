import { expect, test } from "@jest/globals";
import { formatPrice, roundCents } from "../src/shopkit/money";

test("round half up", () => {
  expect(roundCents(2.675)).toBe(2.68);
});

test("round already exact", () => {
  expect(roundCents(3.1)).toBe(3.1);
});

test("format usd", () => {
  expect(formatPrice(1234.5)).toBe("$1,234.50");
});

test("format eur", () => {
  expect(formatPrice(3, "EUR")).toBe("€3.00");
});
