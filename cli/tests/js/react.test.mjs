// Reading React's commits (react.mjs): state, re-render reasons, and how renders become rows. The whole path, with
// real React, is checked on examples/shopkit-react by tests/test_record_react.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { componentName, installReactHook, stateOf, whyRendered } from "../../src/repomap/_plugin/js/react.mjs";
import { Recorder } from "../../src/repomap/_plugin/js/recorder.mjs";

/** A function component's fiber with the given props and useState values (React keeps hooks as a linked list). */
function fiber(props, states = [], extraHooks = 0) {
  let hooks = null;
  for (let index = extraHooks - 1; index >= 0; index -= 1) hooks = { memoizedState: index, queue: null, next: hooks };
  for (let index = states.length - 1; index >= 0; index -= 1) {
    hooks = { memoizedState: states[index], queue: { lastRenderedState: states[index] }, next: hooks };
  }
  return { tag: 0, memoizedProps: props, memoizedState: hooks };
}

test("state is the useState values in order, leaving out memo and effect hooks", () => {
  // the panel shows 'state 1', 'state 2' in the order the component calls useState
  assert.deepEqual(stateOf(fiber({}, ["", null], 2)), ["", null]);
  assert.deepEqual(stateOf({ tag: 1, memoizedState: { open: true } }), [{ open: true }]);
});

test("a re-render says which props or state changed, or that only its parent rendered", () => {
  // 'why did this render?' is the question React developers ask most; these are its three usual answers
  const onApply = () => true;
  assert.deepEqual(whyRendered(fiber({ onApply }, [""]), fiber({ onApply }, ["S"])), ['state 1: "" -> "S"']);
  assert.deepEqual(whyRendered(fiber({ onApply }), fiber({ onApply: () => true })), ["props onApply changed"]);
  assert.deepEqual(whyRendered(fiber({ id: 1 }), fiber({ id: 1 })), ["its parent rendered"]);
});

test("components are named through memo and forwardRef", () => {
  // the name is how a render is matched to the recorded call of the component's function
  function LineItem() {}
  assert.equal(componentName(LineItem), "LineItem");
  assert.equal(componentName({ type: LineItem }), "LineItem");
  assert.equal(componentName({ render: LineItem }), "LineItem");
  assert.equal(componentName({ displayName: "Shown", type: LineItem }), "Shown");
});

test("a commit turns the component's recorded call into a render row under its parent's render", () => {
  // React calls Page, then Row, from its own loop, so both were recorded at the top; the commit puts Row under Page
  const target = {};
  const recorder = new Recorder("ui");
  installReactHook(recorder, target);
  const hook = target.__REACT_DEVTOOLS_GLOBAL_HOOK__;
  const id = hook.inject({});

  function Page() {}
  function Row() {}
  recorder.beginTest("t::render");
  recorder.call("ui/Page.tsx:Page", 1, [], [], () => null);
  recorder.call("ui/Row.tsx:Row", 1, [], [], () => null);
  const row = { ...fiber({ id: 1 }), type: Row, flags: 1, child: null, sibling: null, alternate: null };
  const page = { ...fiber({}, ["a"]), type: Page, flags: 1, child: row, sibling: null, alternate: null };
  hook.onCommitFiberRoot(id, { current: { tag: 3, child: page } });
  recorder.endTest("pass");

  const rows = recorder.output().calls["t::render"].rows;
  assert.deepEqual(rows[0].slice(1, 4), [1, null, "ui/Page.tsx:Page"]);
  assert.deepEqual(rows[0][7], { kind: "render", render: 1, state: [{ type: "string", repr: '"a"' }] });
  assert.deepEqual(rows[1].slice(1, 4), [2, 0, "ui/Row.tsx:Row"]);
  assert.deepEqual(rows[1][7], { kind: "render", render: 1 });
});

test("an existing DevTools hook keeps working and still sees every commit", () => {
  // someone running real React DevTools while recording must not lose it
  const seen = [];
  const target = { __REACT_DEVTOOLS_GLOBAL_HOOK__: { onCommitFiberRoot: (id, root) => seen.push(root) } };
  installReactHook(new Recorder("ui"), target);
  target.__REACT_DEVTOOLS_GLOBAL_HOOK__.onCommitFiberRoot(1, { current: { child: null } });
  assert.equal(seen.length, 1);
});

test("installing again for the next test file points the same hook at the new recorder", () => {
  // react-dom reads the hook once per worker, so later test files must reuse it rather than replace it
  const target = {};
  const first = new Recorder("ui");
  const second = new Recorder("ui");
  installReactHook(first, target);
  const hook = target.__REACT_DEVTOOLS_GLOBAL_HOOK__;
  installReactHook(second, target);
  assert.equal(target.__REACT_DEVTOOLS_GLOBAL_HOOK__, hook);

  function Page() {}
  second.beginTest("t::second file");
  second.call("ui/Page.tsx:Page", 1, [], [], () => null);
  hook.onCommitFiberRoot(1, { current: { child: { ...fiber({}), type: Page, flags: 1, child: null, sibling: null,
                                                  alternate: null } } });
  second.endTest("pass");
  assert.equal(second.output().calls["t::second file"].rows[0][7].kind, "render");
});
