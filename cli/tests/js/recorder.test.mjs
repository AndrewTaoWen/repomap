// The JS recorder, called by hand the way rewritten code will call it: what it writes for each test must match the
// Python tracer's JSON, and async code must keep its calls under the right caller.
import { test } from "node:test";
import assert from "node:assert/strict";
import { Recorder } from "../../src/repomap/_plugin/js/recorder.mjs";

/** A package function as the rewriter will turn it into: its body runs through the recorder. */
function wrap(recorder, key, names, body) {
  return function (...args) {
    return recorder.call(key, 1, names, args, () => body.apply(this, args));
  };
}

function wrapAsync(recorder, key, names, body) {
  return function (...args) {
    return recorder.callAsync(key, 1, names, args, () => body.apply(this, args));
  };
}

test("calls in one test are rows in order, with depth, parent, values and result", () => {
  // the Flow panel draws a test's calls from these rows, so each needs its caller and the values that moved
  const recorder = new Recorder("shopkit");
  const round = wrap(recorder, "shopkit/money.ts:roundCents", ["amount"], amount => Math.round(amount * 100) / 100);
  const tax = wrap(recorder, "shopkit/tax.ts:taxFor", ["amount", "region"], (amount, region) => round(amount * 0.04));

  recorder.beginTest("tests/tax.test.ts::tax");
  recorder.markPhase("call");
  assert.equal(tax(24, "NY"), 0.96);
  recorder.endTest("pass");

  const run = recorder.output().calls["tests/tax.test.ts::tax"];
  assert.equal(run.steps, 2);
  assert.equal(run.call_seq, 0);
  assert.deepEqual(run.rows.map(([seq, depth, parent, key]) => [seq, depth, parent, key]),
                   [[0, 1, null, "shopkit/tax.ts:taxFor"], [1, 2, 0, "shopkit/money.ts:roundCents"]]);
  assert.deepEqual(run.rows[0][4], { amount: { type: "number", repr: "24" }, region: { type: "string", repr: '"NY"' } });
  assert.deepEqual(run.rows[0][5], { type: "number", repr: "0.96" });
});

test("edges link caller to callee, and calls from test code come from '<test>'", () => {
  // impact walks these edges to find the callers of changed code
  const recorder = new Recorder("shopkit");
  const inner = wrap(recorder, "pkg/a.ts:inner", [], () => 1);
  const outer = wrap(recorder, "pkg/a.ts:outer", [], () => inner());
  recorder.beginTest("t::one");
  outer();
  recorder.endTest("pass");
  assert.deepEqual(recorder.output().edges, [["<test>", "pkg/a.ts:outer"], ["pkg/a.ts:outer", "pkg/a.ts:inner"]]);
});

test("a thrown error marks the row and counts in 'raises'", () => {
  // the panel shows which call threw, and 'repomap query' reports what each function raised
  const recorder = new Recorder("shopkit");
  const fail = wrap(recorder, "pkg/a.ts:fail", ["code"], () => { throw new RangeError("no"); });
  recorder.beginTest("t::throws");
  assert.throws(() => fail("X"), RangeError);
  recorder.endTest("pass");
  const output = recorder.output();
  assert.equal(output.calls["t::throws"].rows[0][6], "RangeError");
  assert.equal(output.calls["t::throws"].rows[0][5], null);
  assert.deepEqual(output.functions["pkg/a.ts:fail"].raises, { RangeError: 1 });
});

test("parallel async calls each keep their own caller, and get the value their promise settled to", async () => {
  // under Promise.all two calls run at once; one shared stack would hang the second under the first
  const recorder = new Recorder("pkg");
  const pause = () => new Promise(resolve => setTimeout(resolve, 5));
  const leaf = wrapAsync(recorder, "pkg/a.ts:leaf", ["name"], async name => { await pause(); return name.toUpperCase(); });
  const branch = wrapAsync(recorder, "pkg/a.ts:branch", ["name"], async name => { await pause(); return leaf(name); });

  recorder.beginTest("t::parallel");
  assert.deepEqual(await Promise.all([branch("a"), branch("b")]), ["A", "B"]);
  recorder.endTest("pass");

  const rows = recorder.output().calls["t::parallel"].rows;
  const byName = Object.fromEntries(rows.map(row => [`${row[3]}(${row[4].name.repr})`, row]));
  assert.equal(byName['pkg/a.ts:leaf("a")'][2], byName['pkg/a.ts:branch("a")'][0]);
  assert.equal(byName['pkg/a.ts:leaf("b")'][2], byName['pkg/a.ts:branch("b")'][0]);
  assert.deepEqual(byName['pkg/a.ts:branch("b")'][5], { type: "string", repr: '"B"' });
});

test("a sync call after an async call that is still waiting hangs under the test, not under the async call", async () => {
  // the async call returns its promise at its first await; whatever the caller does next is not inside it
  const recorder = new Recorder("pkg");
  const slow = wrapAsync(recorder, "pkg/a.ts:slow", [], async () => { await new Promise(r => setTimeout(r, 5)); });
  const quick = wrap(recorder, "pkg/a.ts:quick", [], () => 1);
  recorder.beginTest("t::order");
  const waiting = slow();
  quick();
  await waiting;
  recorder.endTest("pass");
  const rows = recorder.output().calls["t::order"].rows;
  assert.deepEqual(rows.map(row => [row[3], row[2]]), [["pkg/a.ts:slow", null], ["pkg/a.ts:quick", null]]);
});

test("lines are kept per test, and lines from a shared hook are credited to each test using it", () => {
  // impact picks tests by the lines they ran, including setup that ran once for a whole describe block
  const recorder = new Recorder("pkg");
  const shared = recorder.collectLines(() => recorder.line("pkg/catalog.ts", 7));
  recorder.beginTest("t::first");
  recorder.line("pkg/cart.ts", 3);
  recorder.line("pkg/cart.ts", 3);
  recorder.endTest("pass", shared);
  recorder.beginTest("t::second");
  recorder.endTest("fail", shared);

  const tests = recorder.output().tests;
  assert.deepEqual(tests["t::first"], { outcome: "pass", lines: ["pkg/cart.ts:3", "pkg/catalog.ts:7"] });
  assert.deepEqual(tests["t::second"], { outcome: "fail", lines: ["pkg/catalog.ts:7"] });
});

test("value summaries count kinds of arguments and results", () => {
  // 'repomap query gaps' reads these to say which kinds of input a function never saw
  const recorder = new Recorder("pkg");
  const id = wrap(recorder, "pkg/a.ts:id", ["value"], value => value);
  recorder.beginTest("t::values");
  for (const value of [0, -1, "", " x", null, undefined, [], NaN]) id(value);
  recorder.endTest("pass");
  const flags = recorder.output().functions["pkg/a.ts:id"].args.value.flags;
  assert.deepEqual(flags, { zero: 1, negative: 1, empty: 2, nonempty: 1, edge_whitespace: 1, none: 1, undefined: 1,
                            nan: 1 });
});

test("the call order stops at the cap and says it was cut", async () => {
  // a long loop must not fill memory; the panel says the recording was cut short
  process.env.REPOMAP_STEPS = "3";
  const { Recorder: Capped } = await import(`../../src/repomap/_plugin/js/recorder.mjs?cap=${Date.now()}`);
  delete process.env.REPOMAP_STEPS;
  const recorder = new Capped("pkg");
  const step = wrap(recorder, "pkg/a.ts:step", [], () => 1);
  recorder.beginTest("t::loop");
  for (let index = 0; index < 10; index++) step();
  recorder.endTest("pass");
  const run = recorder.output().calls["t::loop"];
  assert.equal(run.rows.length, 3);
  assert.equal(run.steps, 10);
  assert.equal(run.truncated, true);
});

test("lines run outside any test are credited to the tests that ran since, then start over", () => {
  // a test file's imports and beforeAll hooks run before its tests, for all of them, but not for the next file
  const recorder = new Recorder("pkg");
  recorder.line("pkg/setup.ts", 1);
  recorder.beginTest("a::one");
  recorder.endTest("pass");
  recorder.shareOutsideLines();
  recorder.beginTest("b::two");
  recorder.endTest("pass");
  recorder.shareOutsideLines();
  const tests = recorder.output().tests;
  assert.deepEqual(tests["a::one"].lines, ["pkg/setup.ts:1"]);
  assert.deepEqual(tests["b::two"].lines, []);
});

test("outputs from several test files merge into one, adding up counts and summaries", async () => {
  // each Vitest file writes its own output; repomap reads one
  const { mergeOutputs } = await import("../../src/repomap/_plugin/js/recorder.mjs");
  const piece = id => {
    const recorder = new Recorder("pkg");
    const f = wrap(recorder, "pkg/a.ts:f", ["x"], x => x);
    recorder.beginTest(id);
    f(0);
    recorder.endTest("pass");
    return recorder.output();
  };
  const merged = mergeOutputs([piece("a::one"), piece("b::two")]);
  assert.deepEqual(Object.keys(merged.tests).sort(), ["a::one", "b::two"]);
  assert.equal(merged.functions["pkg/a.ts:f"].calls, 2);
  assert.equal(merged.functions["pkg/a.ts:f"].args.x.flags.zero, 2);
  assert.deepEqual(merged.edges, [["<test>", "pkg/a.ts:f"]]);
});
