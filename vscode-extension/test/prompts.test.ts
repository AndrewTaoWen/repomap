import * as assert from "assert";
import { callablesIn } from "../src/calls";
import type { RecordedFunction, RecordedRun } from "../src/cli";
import { callsOf, questionsFrom, recordedValues } from "../src/prompts";

describe("recordedValues", () => {
  const [f] = callablesIn("def f(a):\n    pass\n");
  const functions: RecordedFunction[] = [{ key: "m.py:f", path: "m.py", start: 1, end: 2, tests: ["t::a"] }];
  const row = { seq: 0, depth: 0, parent_seq: null, function: "m.py:f", args: { a: { type: "int", repr: "1" } }, ret: null, raised: null };
  const run: RecordedRun = { test: "t::a", steps: 1, truncated: false, repr_len: 80, call_seq: 0, teardown_seq: null, rows: [row] };

  it("reads the first call in the shortest test", async () => {
    assert.deepStrictEqual(await recordedValues(functions, "m.py", f, async () => run), { args: row.args, reprLen: 80 });
  });
  it("reads them for a decorated method too, whose lines start at the decorator", async () => {
    const [m] = callablesIn("class A:\n    @classmethod\n    def new(cls, a):\n        pass\n");
    const method = { key: "m.py:A.new", path: "m.py", start: 2, end: 4, tests: ["t::a"] };
    const called = { ...run, rows: [{ ...row, function: "m.py:A.new" }] };
    assert.deepStrictEqual((await recordedValues([method], "m.py", m, async () => called)).args, row.args);
    assert.deepStrictEqual((await recordedValues(functions, "m.py", m, async () => run)).args, {});
  });
  it("has none for a function no test runs, or when the run can't be read", async () => {
    assert.deepStrictEqual((await recordedValues([], "m.py", f, async () => run)).args, {});
    assert.deepStrictEqual((await recordedValues(functions, "m.py", f, async () => { throw new Error("x"); })).args, {});
  });
});

describe("starting from a test", () => {
  const value = (repr: string) => ({ type: "x", repr });
  const row = (fn: string, args: Record<string, { type: string; repr: string }>, raised: string | null = null) =>
    ({ seq: 0, depth: 0, parent_seq: null, function: fn, args, ret: raised ? null : value("7"), raised });
  const add = row("m.py:S.add", { self: value("<m.S object at 0x1>"), store: value("<m.Store object at 0x1>"), title: value("'a'") });
  const run: RecordedRun = { test: "t::a", steps: 4, truncated: false, call_seq: 0, teardown_seq: null,
    rows: [add, row("m.py:other", {}), row("m.py:S.add", { title: value("''") }, "ValueError: x"), row("m.py:S.add.<locals>.<lambda>", {})] };

  it("lists the function's own calls, numbered as 'repomap call --nth' counts them", () => {
    assert.deepStrictEqual(callsOf(run, "m.py:S.add").map(({ nth, label, description }) => [nth, label, description]),
      [[1, "1. (store=<Store>, title='a')", "returned 7"], [2, "2. (title='')", "raised ValueError: x"]]);
  });
  it("asks for every argument but self, and says what is kept", () => {
    assert.deepStrictEqual(questionsFrom(add).map(q => [q.name, q.value, q.keep]), [["store", "", "<Store>"], ["title", "'a'", "'a'"]]);
  });
});

describe("callsOf on a React test", () => {
  it("leaves out renders React skipped, so 'call 2' is the second time the component really ran", () => {
    const row = (seq: number, info?: object) => ({ seq, depth: 1, parent_seq: null, function: "ui/Row.tsx:Row",
      args: { id: { type: "number", repr: String(seq) } }, ret: null, raised: null, ...(info ? { kind: "render" as const, info } : {}) });
    const run = { test: "t", steps: 3, truncated: false, call_seq: null, teardown_seq: null,
                  rows: [row(0, { render: 1 }), row(1, { skipped: "memo, same props" }), row(2, { render: 2 })] };
    assert.deepStrictEqual(callsOf(run, "ui/Row.tsx:Row").map(call => call.row.seq), [0, 2]);
  });
});
