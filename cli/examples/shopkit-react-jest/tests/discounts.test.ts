import { describe, expect, test } from "@jest/globals";
import { parseCode, totalsFor } from "../src/shop-ui";

describe("parseCode", () => {
  test("reads a code in any case", () => {
    expect(parseCode(" save25 ")).toEqual({ code: "SAVE25", percent: 25 });
  });

  test("refuses other percentages", () => {
    expect(parseCode("SAVE50")).toBeNull();
  });
});

test("totals take the discount off", () => {
  expect(totalsFor([{ sku: "A", name: "A", price: 9.99, qty: 3 }], { code: "SAVE10", percent: 10 }))
    .toEqual({ subtotal: 29.97, discount: 3, total: 26.97 });
});
