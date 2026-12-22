import * as assert from "assert";
import * as fs from "fs";
import * as path from "path";
import * as vm from "vm";

/** Values made inside the script's own context, as plain values of this one, so deepStrictEqual can compare them. */
const plain = (value: unknown) => JSON.parse(JSON.stringify(value));

/** media/flow.js without a page: its pure helpers. */
function flow() {
  const window: any = {};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "..", "..", "media", "flow.js"), "utf8"),
                     { window, matchMedia: undefined, Map, Set, Object, JSON, String, Math });
  return window.RepomapFlow;
}

const row = (seq: number, parent: number | null, fn: string, extra: Record<string, unknown> = {}) =>
  ({ seq, depth: 1, parent_seq: parent, function: fn, args: {}, ret: null, raised: null, ...extra });

// a React test: render, then 'click "Apply"' runs a handler, then the page renders again and memo skips a row
const RUN = { call_seq: null, teardown_seq: null, rows: [
  row(0, null, "ui/Page.tsx:Page", { kind: "render", info: { render: 1 } }),
  row(1, 0, "ui/Row.tsx:Row", { kind: "render", info: { render: 1 } }),
  row(2, null, "<step>:click", { kind: "step", info: { action: "click", target: "Apply" } }),
  row(3, null, "ui/Form.tsx:Form.apply"),
  row(4, null, "ui/Page.tsx:Page", { kind: "render", info: { render: 2, why: ["state 2: null -> 10"] } }),
  row(5, 4, "ui/Row.tsx:Row", { kind: "render", info: { skipped: "memo, same props" } }),
  row(6, 4, "ui/Page.tsx:Page.useEffect", { kind: "effect", info: {} }),
] };

describe("the Flow view on a React test", () => {
  it("makes no box for a test action, and gives it to the next call as a heading", () => {
    const steps = flow().flowSteps(RUN);
    assert.deepStrictEqual(plain(steps.map((step: any) => step.row)), [0, 1, 3, 4, 5, 6]);
    assert.deepStrictEqual(plain(steps[2].action), { action: "click", target: "Apply" });
    assert.strictEqual(steps[1].action, undefined);
    assert.deepStrictEqual(plain(steps.slice(2).map((step: any) => Boolean(step.during))), [true, true, true, true]);
  });

  it("keeps a render of the same component under itself as a step of its own", () => {
    // without a kind, a row under a call of the same function is merged into it as nested code
    const steps = flow().flowSteps({ ...RUN, rows: [RUN.rows[0], row(1, 0, "ui/Page.tsx:Page", { kind: "render", info: { render: 2 } })] });
    assert.strictEqual(steps.length, 2);
  });

  it("says what each React row is beside its name", () => {
    const { flowSteps, kindNote } = flow();
    assert.deepStrictEqual(plain(flowSteps(RUN).map(kindNote)), ["render 1", "render 1", "", "render 2: state 2: null -> 10",
                                                         "skipped: memo, same props", "effect"]);
  });

  it("writes actions the way the test reads", () => {
    const { actionText } = flow();
    assert.strictEqual(actionText({ action: "type", target: "Discount code", text: "SAVE10" }), 'type "SAVE10" into "Discount code"');
    assert.strictEqual(actionText({ action: "click", target: "Apply" }), 'click "Apply"');
    assert.strictEqual(actionText({ action: "keyboard", text: "{Enter}" }), 'keyboard "{Enter}"');
  });
});
