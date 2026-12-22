// The Mocha runner's parts, checked without Mocha: test ids, and the root hooks that begin and end tests, credit
// lines run outside tests, and write the recording.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { mochaRecordingHooks, mochaTestId } from "../../src/repomap/_plugin/js/mocha.mjs";
import { GLOBAL } from "../../src/repomap/_plugin/js/instrument.mjs";

/** A Mocha test object: its file, title path and state. */
function mochaTest(file, titles, state = "passed") {
  return { file, state, titlePath: () => titles };
}

test("test ids are file::describe::name (decision D4)", () => {
  // the same ids every other runner gives, so impact and refresh treat them alike
  assert.equal(mochaTestId(mochaTest("/repo/tests/cart.test.ts", ["Cart", "add"]), "/repo"), "tests/cart.test.ts::Cart::add");
});

test("root hooks record outcomes, credit before-hook lines to their file and import lines to every test", () => {
  // Mocha loads every test file first, then runs them one after another in one process
  const out = path.join(mkdtempSync(path.join(tmpdir(), "repomap-mocha-")), "out.json");
  const hooks = mochaRecordingHooks({ REPOMAP_ROOT: "/repo/src/pkg", REPOMAP_PROJECT: "/repo", REPOMAP_OUT: out });
  const recorder = globalThis[GLOBAL];
  const run = (hook, current) => hooks[hook].call({ currentTest: current });

  recorder.line("pkg/a.ts", 1); // importing the test files
  const first = mochaTest("/repo/tests/a.test.ts", ["works"]);
  run("beforeEach", first);
  run("afterEach", first);

  recorder.line("pkg/a.ts", 5); // b.test.ts's before hook
  const second = mochaTest("/repo/tests/b.test.ts", ["Suite", "breaks"], "failed");
  run("beforeEach", second);
  run("afterEach", second);
  hooks.afterAll();

  const written = JSON.parse(readFileSync(out, "utf8"));
  assert.equal(written.tests["tests/a.test.ts::works"].outcome, "pass");
  assert.equal(written.tests["tests/b.test.ts::Suite::breaks"].outcome, "fail");
  assert.deepEqual(written.tests["tests/a.test.ts::works"].lines, ["pkg/a.ts:1"]);
  assert.deepEqual(written.tests["tests/b.test.ts::Suite::breaks"].lines, ["pkg/a.ts:1", "pkg/a.ts:5"]);
});
