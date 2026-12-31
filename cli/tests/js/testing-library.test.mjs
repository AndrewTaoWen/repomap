// A test's Testing Library actions as step rows (testing-library.mjs). The real libraries are checked on
// examples/shopkit-react by tests/test_record_react.py; here stand-ins keep each rule small.
import { test } from "node:test";
import assert from "node:assert/strict";
import { describeTarget, recordUserActions } from "../../src/repomap/_plugin/js/testing-library.mjs";
import { Recorder } from "../../src/repomap/_plugin/js/recorder.mjs";

/** Just enough of a DOM element for describeTarget. */
function element(tag, { text = "", attributes = {}, label = null } = {}) {
  return { tagName: tag.toUpperCase(), textContent: text, getAttribute: name => attributes[name] ?? null,
           labels: label ? [label] : undefined };
}

/** A <label> whose own text is 'text', wrapping a field. */
function label(text) {
  return { textContent: `${text}SAVE10`, childNodes: [{ nodeType: 3, textContent: text }, { nodeType: 1, textContent: "" }] };
}

function stepsOf(recorder, id) {
  return recorder.output().calls[id].rows.filter(row => row[7]?.kind === "step").map(row => row[7]);
}

test("elements are named the way a person reads the page", () => {
  // the step must say which button or field, in words from the page, not a CSS path
  assert.equal(describeTarget(element("button", { text: "  Apply \n" })), "Apply");
  assert.equal(describeTarget(element("input", { label: label("Discount code") })), "Discount code");
  assert.equal(describeTarget(element("input", { attributes: { placeholder: "Search" } })), "Search");
  assert.equal(describeTarget(element("button", { text: "x", attributes: { "aria-label": "Close" } })), "Close");
  assert.equal(describeTarget(element("div")), "<div>");
  assert.equal(describeTarget("not an element"), null);
});

test("user-event calls become steps, also through setup(), with the typed text", async () => {
  // 'await user.type(field, "SAVE10")' is how most React tests type; the step says what went where
  const recorder = new Recorder("ui");
  const userEvent = {
    async click() {},
    setup() {
      return { async type() {}, async click() {}, async keyboard() {} };
    },
  };
  recordUserActions(() => recorder, { userEvent });

  recorder.beginTest("t::steps");
  const user = userEvent.setup();
  await user.type(element("input", { label: label("Discount code") }), "SAVE10");
  await user.click(element("button", { text: "Apply" }));
  await user.keyboard("{Enter}");
  await userEvent.click(element("button", { text: "Remove" }));
  recorder.endTest("pass");

  assert.deepEqual(stepsOf(recorder, "t::steps"), [
    { kind: "step", action: "type", target: "Discount code", text: "SAVE10" },
    { kind: "step", action: "click", target: "Apply" },
    { kind: "step", action: "keyboard", text: "{Enter}" },
    { kind: "step", action: "click", target: "Remove" },
  ]);
  const row = recorder.output().calls["t::steps"].rows[0];
  assert.equal(row[3], "<step>:type");
  assert.deepEqual(row[4], { target: { type: "string", repr: '"Discount code"' }, text: { type: "string", repr: '"SAVE10"' } });
});

test("an action that calls another action is one step", async () => {
  // user-event's 'type' clicks the field first; that inner click is part of typing, not a step of its own
  const recorder = new Recorder("ui");
  const api = {
    async click() {},
    async type(field) { await api.click(field); },
  };
  recordUserActions(() => recorder, { userEvent: api });
  recorder.beginTest("t::nested");
  await api.type(element("input", { attributes: { name: "code" } }), "a");
  recorder.endTest("pass");
  assert.deepEqual(stepsOf(recorder, "t::nested").map(step => step.action), ["type"]);
});

test("fireEvent calls become steps, a change with its new value", () => {
  // older tests use fireEvent rather than user-event
  const recorder = new Recorder("ui");
  const fireEvent = Object.assign(() => true, { click: () => true, change: () => true });
  recordUserActions(() => recorder, { fireEvent });
  recorder.beginTest("t::fire");
  fireEvent.change(element("input", { attributes: { name: "qty" } }), { target: { value: 3 } });
  fireEvent.click(element("button", { text: "Add" }));
  recorder.endTest("pass");
  assert.deepEqual(stepsOf(recorder, "t::fire"), [
    { kind: "step", action: "fireEvent.change", target: "qty", text: "3" },
    { kind: "step", action: "fireEvent.click", target: "Add" },
  ]);
});

test("the next test file's recorder gets the steps, with one step per action", async () => {
  // a worker keeps user-event loaded across test files, and each file's setup wraps it again with a new recorder
  const first = new Recorder("ui");
  const second = new Recorder("ui");
  let now = first;
  const userEvent = { async click() {} };
  recordUserActions(() => now, { userEvent });
  now = second;
  recordUserActions(() => now, { userEvent });
  second.beginTest("t::second file");
  await userEvent.click(element("button", { text: "Go" }));
  second.endTest("pass");
  assert.equal(stepsOf(second, "t::second file").length, 1);
});
