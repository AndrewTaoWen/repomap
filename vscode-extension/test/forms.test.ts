import * as assert from "assert";
import type { RecordedFunction, RecordedRun } from "../src/cli";
import { callablesIn } from "../src/calls";
import { FORM_QUESTIONS, FormSources, Forms } from "../src/forms";

const BOARD = `class Board:
    def __init__(self, rows=None):
        pass

    def drop(self, column, piece="X"):
        pass


def other(player):
    pass
`;
const value = (repr: string) => ({ type: "x", repr });
const row = (fn: string, args: Record<string, { type: string; repr: string }> = {}) =>
  ({ seq: 0, depth: 0, parent_seq: null, function: fn, args, ret: value("None"), raised: null });
const DROP = "game/board.py:Board.drop", TEST = "tests/t.py::test_a";
const RUN: RecordedRun = { test: TEST, steps: 5, truncated: false, repr_len: 300, call_seq: 0, teardown_seq: null, rows: [
  row("game/board.py:<module>"), row(DROP, { self: value("<game.Board object at 0x1>"), column: value("2"), piece: value("'X'") }),
  row("game/board.py:other.<locals>.<genexpr>"), row("game/board.py:other", { player: value("<game.Player object at 0x2>") }),
  row(DROP, { column: value("3"), piece: value("'O'") })] };
const FUNCTIONS: RecordedFunction[] = [{ key: DROP, path: "src/game/board.py", start: 5, end: 6, tests: [TEST] }];

function setup(change: Partial<FormSources> = {}) {
  const did: unknown[] = [], kept = new Map<string, unknown>();
  const call = async (what: unknown) => { did.push(what); return { name: "call::x", steps: 1, truncated: false, result: { returned: value("7") } }; };
  const forms = new Forms({
    files: async () => ["src/game/board.py", "src/game/util.py", "tests/test_x.py", "src/game/test_y.py", "conftest.py"],
    read: async file => file === "src/game/board.py" ? BOARD : file === "src/game/util.py" ? "def other(a):\n    pass\n" : "def helper():\n    pass\n",
    callables: async (_file, text) => callablesIn(text),
    functions: async () => FUNCTIONS, run: async () => RUN, call, callFrom: call, show: async name => { did.push(name); },
    memory: { get: <T>(key: string, fallback: T) => (kept.get(key) as T) ?? fallback, update: async (key, v) => { kept.set(key, v); } }, ...change });
  return { forms, did };
}
const AT = { file: "src/game/board.py", name: "Board.drop" };

describe("the test form's questions", () => {
  it("lists a test's calls in order, without module code and nested functions", async () => {
    const calls = await setup().forms.answer({ type: "testCalls", test: TEST }) as Array<{ key: string; nth: number; row: number; label: string; note: string }>;
    assert.deepStrictEqual(calls.map(c => [c.label, c.nth, c.row]), [["Board.drop, call 1 of 2", 1, 1], ["other", 1, 3], ["Board.drop, call 2 of 2", 2, 4]]);
    assert.strictEqual(calls[0].note, "(column=2, piece='X') returned None");
  });
  it("leaves out renders React skipped, which ran nothing and can't be run again", async () => {
    // a memo component's skipped render has a row of its own; counting it would make 'call 2' point past the end
    const ROW = "ui/Row.tsx:Row";
    const render = (info: object) => ({ ...row(ROW, { item: value("1") }), kind: "render" as const, info });
    const run: RecordedRun = { ...RUN, rows: [render({ render: 1 }), render({ skipped: "memo, same props" }), render({ render: 2 })] };
    const calls = await setup({ run: async () => run }).forms.answer({ type: "testCalls", test: TEST }) as Array<{ label: string; row: number }>;
    assert.deepStrictEqual(calls.map(c => [c.label, c.row]), [["Row, call 1 of 2", 0], ["Row, call 2 of 2", 2]]);
  });
  it("gives a call's fields, with what is kept when a value can't be typed", async () => {
    const { forms } = setup();
    const fields = async (key: string, nth: number) => (await forms.answer({ type: "testFields", test: TEST, key, nth }) as Array<{ name: string; value: string; keep: string }>).map(f => [f.name, f.value, f.keep]);
    assert.deepStrictEqual(await fields(DROP, 2), [["column", "3", "3"], ["piece", "'O'", "'O'"]]);
    assert.deepStrictEqual(await fields("game/board.py:other", 1), [["player", "", "<Player>"]]);
    await assert.rejects(fields(DROP, 3), /no call 3 of Board.drop any more/);
  });
  it("runs with only the values that changed, shows the run, and says what came back", async () => {
    const { forms, did } = setup();
    const result = await forms.answer({ type: "runTest", test: TEST, key: DROP, nth: 2, values: { column: "4", piece: "'O'" } });
    assert.deepStrictEqual(result, { name: "call::x", outcome: "returned 7" });
    assert.deepStrictEqual(did, [{ test: TEST, key: DROP, nth: 2, set: ["column=4"] }, "call::x"]);
  });
  it("passes on what repomap says, and shows nothing", async () => {
    const { forms, did } = setup({ callFrom: async () => { throw new Error("repomap call: can't call it: it uses super()"); } });
    await assert.rejects(forms.answer({ type: "runTest", test: TEST, key: DROP, nth: 1, values: {} }) as Promise<unknown>, /^Error: can't call it: it uses super\(\)$/);
    assert.deepStrictEqual(did, []);
  });
});

describe("the function form's questions", () => {
  it("lists every function, tested or not, but not the tests; names in two files say which", async () => {
    const found = await setup().forms.answer({ type: "callables" }) as Array<{ label: string }>;
    assert.deepStrictEqual(found.map(f => f.label), ["Board.__init__", "Board.drop", "other in src/game/board.py", "other in src/game/util.py"]);
  });
  it("leaves out a file that can't be read", async () => {
    assert.deepStrictEqual(await setup({ read: async () => { throw new Error("gone"); } }).forms.answer({ type: "callables" }), []);
  });
  it("fills in recorded values, and the call they make", async () => {
    const got = await setup().forms.answer({ type: "functionFields", ...AT }) as { fields: Array<{ name: string; value: string }>; call: string };
    assert.deepStrictEqual(got.fields.map(f => [f.name, f.value]), [["self", "Board()"], ["column", "2"], ["piece", "'X'"]]);
    assert.strictEqual(got.call, "Board().drop(2, 'X')");
  });
  it("works for a function no test runs, or when there is no recording to read", async () => {
    for (const forms of [setup({ functions: async () => [] }).forms, setup({ functions: async () => { throw new Error("x"); } }).forms]) {
      const got = await forms.answer({ type: "functionFields", ...AT }) as { fields: Array<{ value: string }> };
      assert.deepStrictEqual(got.fields.map(f => f.value), ["Board()", "", ""]);
    }
  });
  it("writes the call as the fields change, and says what is missing", async () => {
    const { forms } = setup();
    const text = (values: Record<string, string>) => forms.answer({ type: "callText", ...AT, values });
    assert.deepStrictEqual(await text({ self: "Board()", column: "1", piece: "" }), { call: "Board().drop(1)" });
    assert.deepStrictEqual(await text({ self: "Board()", column: "" }), { call: "Board().drop()", problem: "column needs a value" });
  });
  it("runs the call as written, and offers its values next time", async () => {
    const { forms, did } = setup();
    await forms.answer({ type: "runFunction", ...AT, values: { self: "Board()", column: "4", piece: "" }, call: "Board().drop(4)" });
    assert.deepStrictEqual(did, ["src/game/board.py:Board().drop(4)", "call::x"]);
    const got = await forms.answer({ type: "functionFields", ...AT }) as { fields: Array<{ value: string; hint: string }>; call: string; edited: boolean };
    assert.deepStrictEqual([got.fields[1].value, got.fields[1].hint, got.call, got.edited], ["4", "your last value", "Board().drop(4)", false]);
  });
  it("keeps a call you edited by hand for next time, also when it failed", async () => {
    const { forms } = setup({ call: async () => { throw new Error("no"); } });
    await assert.rejects(forms.answer({ type: "runFunction", ...AT, values: { self: "Board()", column: "4", piece: "" }, call: "Board(x).drop(4)" }) as Promise<unknown>);
    const got = await forms.answer({ type: "functionFields", ...AT }) as { call: string; edited: boolean };
    assert.deepStrictEqual([got.call, got.edited], ["Board(x).drop(4)", true]);
  });
  it("finds the function a box in the map stands for", async () => {
    const { forms } = setup();
    assert.deepStrictEqual(await forms.answer({ type: "functionOf", key: DROP }), AT);
    assert.strictEqual(await forms.answer({ type: "functionOf", key: "game/board.py:gone" }), null);
  });
  it("says when a function is gone", async () => {
    await assert.rejects(setup().forms.answer({ type: "functionFields", file: AT.file, name: "Board.gone" }) as Promise<unknown>, /Couldn't find Board.gone/);
  });
});

it("lists every form question, so the panel passes each of them on", () => assert.strictEqual(FORM_QUESTIONS.size, 8));

describe("the function form in a TypeScript project", () => {
  // what the CLI answers for the project's one TypeScript file; the test file next to it is left out
  const ADD = { name: "add", className: "Cart", line: 11, start: 12, end: 17, receiver: "this" as const, language: "javascript" as const,
    args: [{ name: "sku", kind: "any" as const }, { name: "qty", default: "1", kind: "any" as const }], params: ["sku", "qty"],
    template: "new Cart(catalog).add(sku, qty)" };
  const ts = () => setup({ files: async () => ["src/shop/cart.ts", "src/shop/cart.test.ts"], read: async () => "",
                           callables: async file => file === "src/shop/cart.ts" ? [ADD] : [{ ...ADD, name: "helper" }] });

  it("lists the functions the CLI found, from source files only", async () => {
    const found = await ts().forms.answer({ type: "callables" }) as Array<{ file: string; name: string }>;
    assert.deepStrictEqual(found.map(f => [f.file, f.name]), [["src/shop/cart.ts", "Cart.add"]]);
  });
  it("makes the call from the answers, the JavaScript way", async () => {
    const made = await ts().forms.answer({ type: "callText", file: "src/shop/cart.ts", name: "Cart.add",
      values: { this: "new Cart(new Catalog())", sku: '"pen"' } });
    assert.deepStrictEqual(made, { call: '(new Cart(new Catalog())).add("pen")' });
  });
});
