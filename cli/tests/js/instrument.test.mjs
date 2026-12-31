// The rewriter: compiled TypeScript goes in, code that reports to the recorder comes out, and every key and line it
// reports is the original .ts file's (docs/typescript-design.md, D1, D2, D6).
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { transformSync } from "esbuild";
import { GLOBAL, instrument, isTestFile } from "../../src/repomap/_plugin/js/instrument.mjs";
import { Recorder } from "../../src/repomap/_plugin/js/recorder.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
// a package folder that exists only on paper: the rewritten modules are written to a temporary folder
const PACKAGE = path.resolve(HERE, "project", "src", "pkg");

/** Compile TypeScript the way a test runner does (esbuild, with a source map, plus any 'compileOptions'), rewrite
 *  it, and load it as a module whose calls go to a fresh recorder. Returns [module exports, recorder]. */
async function load(source, file = "mod.ts", compileOptions = {}) {
  const filename = path.join(PACKAGE, file);
  const compiled = transformSync(source, { loader: "ts", format: "esm", sourcemap: "external", sourcefile: filename,
                                           ...compileOptions });
  const map = JSON.parse(compiled.map);
  map.sources = [filename];
  const rewritten = instrument(compiled.code, { filename, map, packageRoot: PACKAGE });
  const folder = mkdtempSync(path.join(tmpdir(), "repomap-instrument-"));
  const out = path.join(folder, file.replace(/\.ts$/, ".mjs"));
  writeFileSync(out, rewritten.code);
  const recorder = new Recorder("pkg");
  globalThis[GLOBAL] = recorder;
  const loaded = await import(pathToFileURL(out).href);
  return [loaded, recorder, rewritten];
}

/** The function keys one test called, in order. */
function keysCalled(recorder, id) {
  return recorder.output().calls[id].rows.map(row => row[3]);
}

test("functions, methods, arrows and nested functions get D6 keys", async () => {
  // these keys join the recording to the source reader and to impact, so they must be the names a reader expects
  const [mod, recorder] = await load([
    "export class Cart {",                          // 1
    "  constructor(public size = 0) {}",            // 2
    "  add(qty: number) { this.size += qty; }",     // 3
    "}",                                            // 4
    "export const half = (amount: number) => amount / 2;", // 5
    "export function outer(value: number) {",       // 6
    "  function inner(x: number) { return x + 1; }", // 7
    "  return [value].map(item => inner(item))[0];", // 8
    "}",                                            // 9
  ].join("\n"));

  recorder.beginTest("t::names");
  new mod.Cart().add(2);
  mod.half(4);
  mod.outer(1);
  recorder.endTest("pass");

  assert.deepEqual(keysCalled(recorder, "t::names"), [
    "pkg/mod.ts:Cart.constructor", "pkg/mod.ts:Cart.add", "pkg/mod.ts:half", "pkg/mod.ts:outer",
    "pkg/mod.ts:outer.<anonymous:8>", "pkg/mod.ts:outer.inner"]);
});

test("lines are the .ts file's lines, not the compiled file's", async () => {
  // impact maps a changed .ts line to the tests that ran it; esbuild drops the type-only lines, so they differ
  const [mod, recorder] = await load([
    "interface Options {",           // 1
    "  rate: number;",               // 2
    "}",                             // 3
    "type Region = string;",         // 4
    "export function tax(amount: number, region: Region): number {", // 5
    "  const rate = region === 'NY' ? 0.04 : 0;",                     // 6
    "  return amount * rate;",                                        // 7
    "}",                                                              // 8
  ].join("\n"));

  recorder.beginTest("t::lines");
  assert.equal(mod.tax(100, "NY"), 4);
  recorder.endTest("pass");

  const lines = recorder.output().tests["t::lines"].lines;
  assert.ok(lines.includes("pkg/mod.ts:6") && lines.includes("pkg/mod.ts:7"), lines.join(" "));
  assert.equal(recorder.output().functions["pkg/mod.ts:tax"].first, 5);
});

test("arguments are recorded by name, destructured ones by each name they bind", async () => {
  // the Flow panel shows each argument's value under its name
  const [mod, recorder] = await load(
    "export function place({ sku, qty }: { sku: string; qty: number }, ...notes: string[]) { return qty; }\n");
  recorder.beginTest("t::args");
  mod.place({ sku: "pen", qty: 2 }, "gift");
  recorder.endTest("pass");
  const row = recorder.output().calls["t::args"].rows[0];
  assert.deepEqual(Object.keys(row[4]), ["sku", "qty", "notes"]);
  assert.equal(row[4].notes.repr, "[ 'gift' ]");
});

test("rewritten code behaves the same: this, arguments, defaults, throws and async results", async () => {
  // the rewriter moves each body into an arrow function; nothing a test can see may change
  const [mod, recorder] = await load([
    "export class Counter { count = 1; bump(by = 2) { this.count += by; return arguments.length; } }",
    "export function fail(): never { throw new TypeError('bad'); }",
    "export async function later(value: number) { await new Promise(r => setTimeout(r, 1)); return value * 2; }",
  ].join("\n"));
  recorder.beginTest("t::same");
  const counter = new mod.Counter();
  assert.equal(counter.bump(), 0);
  assert.equal(counter.count, 3);
  assert.throws(() => mod.fail(), TypeError);
  assert.equal(await mod.later(21), 42);
  recorder.endTest("pass");
  const rows = recorder.output().calls["t::same"].rows;
  assert.equal(rows.find(row => row[3].endsWith(":fail"))[6], "TypeError");
  assert.deepEqual(rows.find(row => row[3].endsWith(":later"))[5], { type: "number", repr: "42" });
});

test("generators are left as they are", async () => {
  // an arrow function can't yield, so a generator isn't wrapped; it still runs
  const [mod, recorder] = await load("export function* count() { yield 1; yield 2; }\n");
  recorder.beginTest("t::gen");
  assert.deepEqual([...mod.count()], [1, 2]);
  recorder.endTest("pass");
  assert.deepEqual(recorder.output().calls["t::gen"].rows, []);
});

test("files outside the package are not rewritten", () => {
  // node_modules and test files must run untouched (and fast)
  const outside = path.join(PACKAGE, "..", "..", "tests", "a.test.js");
  assert.equal(instrument("export const x = 1;\n", { filename: outside, map: null, packageRoot: PACKAGE }), null);
});

test("without a recorder, rewritten code still runs", async () => {
  // a rewritten file loaded outside a recording (a stray import) must not crash
  const [, , rewritten] = await load("export const one = () => 1;\n");
  delete globalThis[GLOBAL];
  const folder = mkdtempSync(path.join(tmpdir(), "repomap-bare-"));
  writeFileSync(path.join(folder, "bare.mjs"), rewritten.code);
  const bare = await import(pathToFileURL(path.join(folder, "bare.mjs")).href);
  assert.equal(bare.one(), 1);
});

test("an arrow that esbuild wraps to keep its name ('keepNames', as tsx compiles) keeps that name", async () => {
  // tsx turns 'export const half = (x) => ...' into 'const half = __name((x) => ..., "half")'; without this rule the
  // arrow would be recorded as '<anonymous:1>' and never match the source reader's 'half'
  const [mod, recorder] = await load("export const half = (amount: number) => amount / 2;\n", "mod.ts",
                                     { keepNames: true });

  recorder.beginTest("t::kept");
  mod.half(4);
  recorder.endTest("pass");

  assert.deepEqual(keysCalled(recorder, "t::kept"), ["pkg/mod.ts:half"]);
});

test("loading a module doesn't count a declared function's first line as run", async () => {
  // impact picks the tests that ran a function's lines; a test that only imports the module must not be one of them
  const [, recorder] = await load([
    "export function never(x: number) {",   // 1
    "  return x;",                           // 2
    "}",                                     // 3
    "export const LIMIT = 3;",               // 4
  ].join("\n"));

  assert.deepEqual([...recorder.outside].sort(), ["pkg/mod.ts:4"]);
});

test("esbuild's bookkeeping calls don't count as lines run", async () => {
  // tsx compiles with keepNames, adding '__name(fn, \"fn\")' after each function, mapped to the function's line
  const [, recorder] = await load("export function kept(x: number) {\n  return x;\n}\n", "mod.ts", { keepNames: true });
  assert.deepEqual([...recorder.outside], []);
});

test("tsc's 'exports.fn = fn' doesn't count as running fn's first line", async () => {
  // ts-jest compiles to CommonJS with tsc, which exports each function by name, mapped to its declaration
  const { instrument } = await import("../../src/repomap/_plugin/js/instrument.mjs");
  const filename = path.join(PACKAGE, "cjs.ts");
  const code = 'exports.half = half;\nfunction half(x) {\n  return x / 2;\n}\n';
  const rewritten = instrument(code, { filename, packageRoot: PACKAGE });
  assert.doesNotMatch(rewritten.code.split("function half")[0], /\.line\(/);
});

test("tsc's re-export getters aren't recorded as calls", async () => {
  // ts-jest compiles 'export { Cart } from "./cart"' to a getter on 'exports'; reading 'Cart' runs it, and a test that
  // imports the package's index must not show a call for each name it reads
  const { instrument } = await import("../../src/repomap/_plugin/js/instrument.mjs");
  const filename = path.join(PACKAGE, "index.ts");
  const code = 'Object.defineProperty(exports, "Cart", { enumerable: true, get: function () { return cart_1.Cart; } });\n';
  const rewritten = instrument(code, { filename, packageRoot: PACKAGE });
  assert.doesNotMatch(rewritten.code, /\.call\(/);
});

test("React hook callbacks and memo components are named, however the compiler spells the hook", async () => {
  // 'CartPage.useEffect' reads better than 'CartPage.<anonymous:14>', and must be the same whether the runner leaves
  // 'useEffect', Vitest writes '__vi_import_0__.useEffect' or ts-jest writes '(0, react_1.useEffect)'
  const [mod, recorder] = await load([
    "const React = { useEffect: (f: any) => f(), useMemo: (f: any) => f(), memo: (f: any) => f };", // 1
    "const useEffect = React.useEffect;",                                     // 2
    "export function Page() {",                                               // 3
    "  useEffect(() => 1);",                                                  // 4
    "  const total = React.useMemo(() => 2);",                                // 5
    "  (0, React.useEffect)(() => 3);",                                       // 6
    "  return total;",                                                        // 7
    "}",                                                                      // 8
    "export const Row = React.memo((props: any) => props.label);",           // 9
    "export function Once() { React.useMemo(() => 4); }",                    // 10
  ].join("\n"));

  recorder.beginTest("t::hooks");
  mod.Page();
  mod.Row({ label: "a" });
  mod.Once();
  recorder.endTest("pass");

  // two useEffect callbacks in one component are told apart by line; a single useMemo needs no line (the stand-in
  // hooks of line 1 are left out: they are named after their own properties)
  const stubs = new Set(["pkg/mod.ts:useEffect", "pkg/mod.ts:useMemo", "pkg/mod.ts:memo"]);
  assert.deepEqual(keysCalled(recorder, "t::hooks").filter(key => !stubs.has(key)), [
    "pkg/mod.ts:Page", "pkg/mod.ts:Page.useEffect:4", "pkg/mod.ts:Page.useMemo", "pkg/mod.ts:Page.useEffect:6",
    "pkg/mod.ts:Row", "pkg/mod.ts:Once", "pkg/mod.ts:Once.useMemo"]);
});

test("without a recorder, rewritten functions still get their arguments", async () => {
  // bulletproof-react's setup file loaded src/config/env.ts before repomap's setup put the recorder in place; the
  // stand-in the rewritten code falls back to called each body with no arguments, so a reduce callback got
  // 'curr' undefined and every test file failed to load
  const [mod, , rewritten] = await load([
    "export function pairsToObject(pairs: [string, string][]) {",
    "  return pairs.reduce((all, pair) => { const [key, value] = pair; all[key] = value; return all; }, {} as any);",
    "}",
  ].join("\n"));
  assert.deepEqual(mod.pairsToObject([["a", "1"]]), { a: "1" });

  const folder = mkdtempSync(path.join(tmpdir(), "repomap-no-recorder-"));
  const out = path.join(folder, "mod.mjs");
  writeFileSync(out, rewritten.code);
  delete globalThis[GLOBAL];
  const alone = await import(pathToFileURL(out).href);
  assert.deepEqual(alone.pairsToObject([["a", "1"]]), { a: "1" });
});

test("test files inside the package are left as they are", () => {
  // bulletproof-react keeps its tests next to the code (src/**/__tests__/); rewriting them recorded the tests' own
  // callbacks as package code, and showing their values read Chai's 'expect' proxy, which throws
  assert.equal(isTestFile("/app/src/lib/__tests__/authorization.test.tsx"), true);
  assert.equal(isTestFile("/app/src/cart.spec.ts"), true);
  assert.equal(isTestFile("/app/src/testing/test-utils.tsx"), false);
  assert.equal(instrument("export const a = 1;\n", { filename: "/app/src/a.test.ts", packageRoot: "/app/src" }), null);
});
