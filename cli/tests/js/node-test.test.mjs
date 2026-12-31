// The node:test runner's parts, checked without running node:test: test ids, the load hook that rewrites package
// files, the root hooks that begin and end tests, and the reporter that merges pieces with outcomes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { loadHook, nodeTestId, nodeTestReporter, recordNodeTests } from "../../src/repomap/_plugin/js/node-test.mjs";
import { GLOBAL } from "../../src/repomap/_plugin/js/instrument.mjs";

test("test ids are file::describe::name, from Node's ' > '-joined full names (decision D4)", () => {
  // the same ids as Vitest and Jest tests, so impact and refresh treat every runner alike
  assert.equal(nodeTestId("/repo/tests/cart.test.ts", "Cart > add > counts", "/repo"),
               "tests/cart.test.ts::Cart::add::counts");
  assert.equal(nodeTestId("/repo/tests/cart.test.ts", "top level", "/repo"), "tests/cart.test.ts::top level");
});

test("the load hook rewrites package files after the project's loader, and only those", () => {
  // nextLoad stands for the project's loader (tsx): it hands back JavaScript, which the hook rewrites
  const hook = loadHook("/repo/src/pkg");
  const nextLoad = () => ({ format: "module", source: "export function double(x) {\n  return x * 2;\n}\n" });

  const rewritten = hook(pathToFileURL("/repo/src/pkg/money.ts").href, {}, nextLoad);
  const testFile = hook(pathToFileURL("/repo/tests/money.test.ts").href, {}, nextLoad);
  const builtin = hook("node:fs", {}, () => ({ format: "builtin", source: null }));

  assert.match(rewritten.source, /pkg\/money\.ts:double/);
  assert.equal(testFile.source, nextLoad().source);
  assert.equal(builtin.format, "builtin");
});

test("root hooks begin and end each test, and the reporter merges the pieces with failures marked", async () => {
  // node:test hooks can't see outcomes, so the reporter in the main process supplies them
  const folder = mkdtempSync(path.join(tmpdir(), "repomap-node-"));
  const env = { REPOMAP_ROOT: "/repo/src/pkg", REPOMAP_PROJECT: "/repo", REPOMAP_PIECES: path.join(folder, "pieces") };
  const hooks = {};
  const recorder = recordNodeTests({ beforeEach: body => { hooks.before = body; }, afterEach: body => { hooks.after = body; } }, env);
  assert.equal(globalThis[GLOBAL], recorder);

  for (const fullName of ["Math > adds", "breaks"]) {
    hooks.before({ filePath: "/repo/tests/a.test.ts", fullName });
    hooks.after({});
  }
  recorder.shareOutsideLines();
  writeFileSync(path.join(folder, "piece.json"), JSON.stringify(recorder.output()));

  Object.assign(process.env, env, { REPOMAP_PIECES: folder, REPOMAP_OUT: path.join(folder, "out.json") });
  const events = [
    { type: "test:start", data: { file: "/repo/tests/a.test.ts", nesting: 0, name: "Math" } },
    { type: "test:start", data: { file: "/repo/tests/a.test.ts", nesting: 1, name: "adds" } },
    { type: "test:pass", data: { file: "/repo/tests/a.test.ts", nesting: 1, name: "adds", details: { type: "test" } } },
    { type: "test:start", data: { file: "/repo/tests/a.test.ts", nesting: 0, name: "breaks" } },
    { type: "test:fail", data: { file: "/repo/tests/a.test.ts", nesting: 0, name: "breaks", details: { type: "test" } } },
  ];
  async function* source() { yield* events; }
  for await (const _ of nodeTestReporter(source())) { /* it prints nothing */ }

  const merged = JSON.parse(readFileSync(path.join(folder, "out.json"), "utf8"));
  assert.equal(merged.tests["tests/a.test.ts::Math::adds"].outcome, "pass");
  assert.equal(merged.tests["tests/a.test.ts::breaks"].outcome, "fail");
});
