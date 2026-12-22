import * as assert from "assert";
import type { RecordedFunction, RecordedRun } from "../src/cli";
import { firstCall, hoverMarkdown, showValue, testsLensTitle, testsLensTooltip, unitOf } from "../src/values";

const CREATE_TASK: RecordedFunction = {
  key: "taskboard/views.py:create_task", path: "src/taskboard/views.py", start: 11, end: 17,
  tests: ["tests/test_app.py::test_add_task_shows_on_the_list", "tests/test_app.py::test_bad_date_is_refused"],
};

// part of the add-task test's recorded run
const RUN: RecordedRun = {
  test: "tests/test_app.py::test_add_task_shows_on_the_list", steps: 4, truncated: false, call_seq: 2, teardown_seq: null,
  rows: [
    { seq: 0, depth: 1, parent_seq: null, function: "taskboard/__init__.py:create_app", args: {}, ret: { type: "Flask", repr: "<Flask 'taskboard'>" }, raised: null },
    { seq: 1, depth: 1, parent_seq: null, function: "taskboard/routes.py:create", args: {}, ret: { type: "tuple", repr: "('<h1>Tasks</h1>', 201)" }, raised: null },
    { seq: 2, depth: 2, parent_seq: 1, function: "taskboard/views.py:create_task",
      args: { store: { type: "TaskStore", repr: "<taskboard.store.TaskStore object at 0x7f00aa>" }, form: { type: "dict", repr: "{'due': 'tomorrow', 'title': '  Buy   milk '}" } },
      ret: { type: "tuple", repr: "('<h1>Tasks</h1>', 201)" }, raised: null },
    { seq: 3, depth: 3, parent_seq: 2, function: "taskboard/forms.py:parse_due", args: { text: { type: "str", repr: "'next week'" } }, ret: null, raised: "FormError: 'next week' is not a date" },
  ],
};

describe("testsLensTitle", () => {
  it("counts the tests that run a function", () => {
    assert.strictEqual(testsLensTitle(CREATE_TASK), "2 tests run this");
    assert.strictEqual(testsLensTitle({ ...CREATE_TASK, tests: ["t"] }), "1 test run this");
  });

  it("counts every test that ran its lines, not only those that kept the call in their call order", () => {
    const late = { ...CREATE_TASK, ran_by: 1642 };
    assert.strictEqual(testsLensTitle(late), "1642 tests run this");
    assert.match(testsLensTooltip(late), /2 of the 1642 kept this call in their call order/);
    assert.strictEqual(testsLensTooltip(CREATE_TASK), "Pick a test to follow through this function");
  });

  it("counts every test that called it when repomap listed only the first of them", () => {
    const busy = { ...CREATE_TASK, called_in: 11355, ran_by: 12405 };
    assert.strictEqual(testsLensTitle(busy), "12405 tests run this");
    assert.match(testsLensTooltip(busy), /11355 of the 12405 kept this call/);
    assert.match(testsLensTooltip(busy), /The list offers the 2 with the fewest calls\./);
    assert.match(hoverMarkdown(busy, RUN, "repomap.showFunction")!, /11354 other tests run this/);
  });
});

describe("firstCall and values", () => {
  it("finds a function's first call and its position among the run's calls", () => {
    const call = firstCall(RUN, "taskboard/views.py:create_task");
    assert.strictEqual(call?.index, 3);
    assert.strictEqual(firstCall(RUN, "taskboard/views.py:complete_task"), undefined);
  });
  it("counts nested code as the function that holds it", () => {
    assert.strictEqual(unitOf("taskboard/store.py:TaskStore.in_order.<locals>.<lambda>"), "taskboard/store.py:TaskStore.in_order");
  });
  it("shortens object addresses as the Flow page does", () => {
    assert.strictEqual(showValue({ type: "TaskStore", repr: "<taskboard.store.TaskStore object at 0x7f00aa>" }), "<TaskStore>");
    assert.strictEqual(showValue({ type: "bytes", repr: null }), "<bytes>");
  });
});

describe("hoverMarkdown", () => {
  const md = hoverMarkdown(CREATE_TASK, RUN, "repomap.showFunction")!;

  it("says which test the values come from", () => {
    assert.ok(md.startsWith("**create_task**, its first call in test_add_task_shows_on_the_list\n"));
  });
  it("lists every argument and what came back, in a Python block", () => {
    assert.ok(md.includes("```python\nstore = <TaskStore>\nform = {'due': 'tomorrow', 'title': '  Buy   milk '}\nreturned ('<h1>Tasks</h1>', 201)\n```"));
  });
  it("shows what was raised when the call failed", () => {
    const parseDue = { ...CREATE_TASK, key: "taskboard/forms.py:parse_due", tests: [RUN.test] };
    assert.ok(hoverMarkdown(parseDue, RUN, "repomap.showFunction")!.includes("text = 'next week'\nraised FormError: 'next week' is not a date"));
  });
  it("links to the call in the Flow panel and counts the other tests", () => {
    const link = md.match(/\[Show in flow\]\(command:repomap\.showFunction\?([^)]+)\)/)!;
    assert.deepStrictEqual(JSON.parse(decodeURIComponent(link[1])), [CREATE_TASK.key, RUN.test]);
    assert.ok(md.endsWith("· 1 other test run this"));
  });
  it("gives nothing when the run never calls the function", () => {
    assert.strictEqual(hoverMarkdown({ ...CREATE_TASK, key: "taskboard/views.py:complete_task" }, RUN, "x"), undefined);
  });
});
