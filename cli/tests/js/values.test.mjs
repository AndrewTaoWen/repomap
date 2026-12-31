// How the JS recorder writes values down (docs/typescript-design.md, D8).
import { test } from "node:test";
import assert from "node:assert/strict";
import { runInNewContext } from "node:vm";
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

const ELEMENT = Symbol.for("react.transitional.element");

test("React elements read like JSX, with function props by name", () => {
  // the raw object behind '<LineItem />' is hundreds of characters of React internals; the panel shows the JSX instead
  function LineItem() {}
  function remove() {}
  const memoized = { $$typeof: Symbol.for("react.memo"), type: LineItem };
  const row = { $$typeof: ELEMENT, type: memoized, key: "A1", props: { item: { sku: "A1" }, onRemove: remove } };
  assert.deepEqual(short(row), { type: "ReactElement", repr: `<LineItem key="A1" item={{ sku: 'A1' }} onRemove={ƒ remove} />` });
  assert.equal(short({ $$typeof: ELEMENT, type: "p", key: null, props: { children: "Total" } }).repr, "<p>Total</p>");
  assert.equal(short({ $$typeof: ELEMENT, type: "main", key: null, props: { children: [1, 2] } }).repr, "<main>…</main>");
});

test("functions and test doubles print as ƒ name, also inside objects", () => {
  // a vi.fn() or jest.fn() printed in full fills the whole value with mock bookkeeping
  const mock = Object.assign(function spy() {}, { _isMockFunction: true, mock: { calls: [] } });
  assert.equal(short(function applyCode() {}).repr, "ƒ applyCode");
  assert.equal(short({ save: mock, onApply: function applyCode() {} }).repr, "{ save: ƒ mock, onApply: ƒ applyCode }");
  assert.equal(short([() => 1]).repr, "[ ƒ ]");
});

test("objects from another realm read the same, as Jest's test files make them", () => {
  // Jest runs each test file in its own context, so '{ save: jest.fn() }' has that context's Object prototype
  const store = runInNewContext("({ save: Object.assign(function mockConstructor() {}, { _isMockFunction: true }) })");
  assert.equal(short(store).repr, "{ save: ƒ mock }");
});

test("a proxy that throws on unknown property names is still named", () => {
  // Chai's 'expect(...)' throws 'Invalid Chai property' for any name it doesn't know, '$$typeof' included
  const strict = new Proxy({}, { get(target, name) { if (name === "$$typeof") throw new Error("Invalid property"); } });
  assert.equal(typeName(strict), "Object");
});
