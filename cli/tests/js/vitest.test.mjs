// The Vitest adapter's helpers that don't need Vitest itself.
import { test } from "node:test";
import assert from "node:assert/strict";
import { vitestTestId } from "../../src/repomap/_plugin/js/vitest.mjs";

test("test ids are file::describe::name, relative to the project (decision D4)", () => {
  // impact, refresh and the panel split ids on '::' the same way for pytest and Vitest
  const file = { type: "suite", name: "tests/cart.test.ts", filepath: "/repo/tests/cart.test.ts" };
  file.file = file;
  const outer = { type: "suite", name: "Cart", suite: file, file };
  const inner = { type: "suite", name: "add", suite: outer, file };
  assert.equal(vitestTestId({ name: "counts", suite: inner, file }, "/repo"), "tests/cart.test.ts::Cart::add::counts");
  assert.equal(vitestTestId({ name: "top level", suite: file, file }, "/repo"), "tests/cart.test.ts::top level");
});
