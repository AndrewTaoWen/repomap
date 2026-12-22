// How the JS recorder writes values down (docs/typescript-design.md, D8).
import { test } from "node:test";
import assert from "node:assert/strict";
import { newSummary, note, short, typeName } from "../../src/repomap/_plugin/js/values.mjs";

test("types are named the way a JS developer would name them", () => {
  // the panel shows the type beside each value
  class Cart {}
  assert.equal(typeName(1), "number");
  assert.equal(typeName(null), "null");
  assert.equal(typeName(undefined), "undefined");
  assert.equal(typeName([]), "Array");
  assert.equal(typeName(new Map()), "Map");
  assert.equal(typeName(new Cart()), "Cart");
  assert.equal(typeName({}), "Object");
  assert.equal(typeName(Object.create(null)), "Object");
  assert.equal(typeName(() => 1), "function");
});

test("text keeps Map, Set, BigInt and objects that refer to themselves readable", () => {
  // JSON.stringify fails or loses these, which is why D8 chose util.inspect
  const loop = { name: "a" };
  loop.self = loop;
  assert.equal(short(new Map([["pen", 2]])).repr, "Map(1) { 'pen' => 2 }");
  assert.equal(short(new Set([1])).repr, "Set(1) { 1 }");
  assert.equal(short(10n).repr, "10n");
  assert.match(short(loop).repr, /Circular/);
  assert.equal(short("x").repr, '"x"');
});

test("long text is cut to 300 characters and ends with an ellipsis", () => {
  // the panel's columns and graph.db stay small even when a test passes a huge value
  const text = short("y".repeat(1000)).repr;
  assert.equal(text.length, 300);
  assert.ok(text.endsWith("…"));
});

test("string flags match the Python tracer's", () => {
  // 'query gaps' treats Python and JS projects alike only if the flag names are the same
  const summary = newSummary();
  for (const value of ["é", "+1", "0x1f", "a'b", "a\tb", "a,,b", "٣"]) note(summary, value);
  const flags = summary.flags;
  assert.equal(flags.non_ascii, 2);
  assert.equal(flags.non_ascii_digit, 1);
  assert.equal(flags.sign_prefix, 1);
  assert.equal(flags.radix_prefix, 1);
  assert.equal(flags.quote, 1);
  assert.equal(flags.control_char, 1);
  assert.equal(flags.empty_field, 1);
});
