// React renders in a recording (docs/typescript-design.md, React and D13). JSX compiles to plain calls, so the
// rewriter already records each component function when React calls it. What it can't see is React's side: which
// component rendered under which, with what state, and why. React hands that to the hook React DevTools uses
// ('__REACT_DEVTOOLS_GLOBAL_HOOK__') after every commit, so a test setup file installs that hook before React loads.
//
// After each commit the tree is walked in render order, and each component that rendered is matched to the next
// recorded call of a function with its name. That call row becomes a render row: its 8th field holds
//   {kind: "render", render: n, why: [...], state: [...]}
// and its parent becomes the row of the component that rendered it, so renders nest the way the page does. A memo
// component that React skipped while its parent rendered gets a row of its own, {kind: "render", skipped: "..."}.
// Effects ('CartPage.useEffect') are rows of kind "effect" under their component's latest render.
import { short } from "./values.mjs";

const HOOK = "__REACT_DEVTOOLS_GLOBAL_HOOK__";

// fiber tags (React's ReactWorkTags), the same in React 18 and 19
const FUNCTION = 0;
const CLASS = 1;
const FORWARD_REF = 11;
const MEMO = 14;
const SIMPLE_MEMO = 15;
const COMPONENT_TAGS = new Set([FUNCTION, CLASS, FORWARD_REF, SIMPLE_MEMO]);
const MEMO_TAGS = new Set([MEMO, SIMPLE_MEMO]);
const PERFORMED_WORK = 1; // the flag React sets on a fiber whose component ran in this render

const EFFECT_NAME = /\.use(Layout|Insertion)?Effect(:\d+)?$/;

/** 'CartPage', also for memo and forwardRef wrappers and class components. */
export function componentName(type) {
  if (typeof type === "function") return type.displayName || type.name || null;
  if (type && typeof type === "object") {
    if (type.displayName) return type.displayName;
    if (type.type) return componentName(type.type);
    if (type.render) return componentName(type.render);
  }
  return null;
}

/** The function name a recorded key ends with: 'CartPage' for 'shop-ui/CartPage.tsx:CartPage'. */
function lastName(key) {
  const qualified = key.slice(key.indexOf(":") + 1);
  return qualified.slice(qualified.lastIndexOf(".") + 1);
}

/** The values of a function component's useState and useReducer hooks, in the order they are called; a class
 *  component's state object as one value. */
export function stateOf(fiber) {
  if (!fiber) return [];
  if (fiber.tag === CLASS) return fiber.memoizedState == null ? [] : [fiber.memoizedState];
  const values = [];
  for (let hook = fiber.memoizedState; hook && typeof hook === "object" && "next" in hook; hook = hook.next) {
    if (hook.queue && typeof hook.queue === "object" && "lastRenderedState" in hook.queue) values.push(hook.memoizedState);
  }
  return values;
}

/** Why a component rendered again, compared with what it had last time: props that changed, state that changed, or
 *  only that its parent rendered (new props with the same values). */
export function whyRendered(previous, next) {
  const reasons = [];
  const before = previous.memoizedProps ?? {};
  const after = next.memoizedProps ?? {};
  for (const name of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (name !== "children" && !Object.is(before[name], after[name])) reasons.push(`props ${name} changed`);
  }
  const oldState = stateOf(previous);
  const newState = stateOf(next);
  newState.forEach((value, index) => {
    if (!Object.is(oldState[index], value)) {
      reasons.push(`state ${index + 1}: ${short(oldState[index]).repr} -> ${short(value).repr}`);
    }
  });
  if (!reasons.length) reasons.push("its parent rendered");
  return reasons;
}

/** Follows commits for one recorder. */
export class RenderTracker {
  constructor(recorder) {
    this.recorder = recorder;
    this.identity = new WeakMap(); // fiber (or its alternate) -> one object per component instance
    this.lastCommitted = new WeakMap(); // identity -> the fiber object committed last time
    this.renders = new WeakMap(); // identity -> how many times it rendered
    this.keyByName = new Map(); // component name -> recorded key, for rows of skipped renders
    this.cursor = new WeakMap(); // test -> first row not yet looked at by a commit
    this.latestRender = new Map(); // component key -> row of its latest render in the running test
  }

  identityOf(fiber) {
    let found = this.identity.get(fiber) ?? (fiber.alternate && this.identity.get(fiber.alternate));
    const isNew = !found;
    if (isNew) found = {};
    this.identity.set(fiber, found);
    if (fiber.alternate) this.identity.set(fiber.alternate, found);
    return [found, isNew];
  }

  /** React finished a commit: turn the component calls it made into render rows. */
  commit(root) {
    const test = this.recorder.test;
    if (!test || !test.id) return;

    const start = this.cursor.get(test) ?? 0;
    const unmatched = [];
    for (let index = start; index < test.rows.length; index += 1) {
      if (!test.rows[index][7]) unmatched.push(index);
    }

    // walk the committed tree in render order; 'parentRow' is the row of the nearest component that rendered
    const walk = (fiber, parentRow, parentRendered) => {
      for (let node = fiber; node; node = node.sibling) {
        let rowForChildren = parentRow;
        let renderedHere = parentRendered;

        if (COMPONENT_TAGS.has(node.tag) || node.tag === MEMO) {
          const [identity, isNew] = this.identityOf(node);
          const untouched = this.lastCommitted.get(identity) === node;
          this.lastCommitted.set(identity, node);
          const rendered = node.tag !== MEMO && (isNew || (!untouched && (node.flags & PERFORMED_WORK) !== 0));
          const name = componentName(node.type);

          if (rendered && name) {
            const count = (this.renders.get(identity) ?? 0) + 1;
            this.renders.set(identity, count);
            const position = unmatched.findIndex(index => lastName(test.rows[index][3]) === name);
            if (position >= 0) {
              const index = unmatched.splice(position, 1)[0];
              const row = test.rows[index];
              const info = { kind: "render", render: count };
              if (!isNew && node.alternate) info.why = whyRendered(node.alternate, node);
              const state = stateOf(node);
              if (state.length) info.state = state.map(value => short(value));
              row[7] = info;
              if (parentRow !== null && parentRow < index) row[2] = parentRow;
              this.keyByName.set(name, row[3]);
              this.latestRender.set(row[3], index);
              rowForChildren = index;
            }
            renderedHere = true;
          } else if (!rendered && !isNew && parentRendered && MEMO_TAGS.has(node.tag) && name &&
                     this.keyByName.has(name)) {
            // memo kept the last render: show that it was skipped, under the parent that did render
            this.recorder.addRow(this.keyByName.get(name), parentRow, { kind: "render", skipped: "memo, same props" });
            renderedHere = false;
          } else {
            renderedHere = false;
          }
        }
        if (node.child) walk(node.child, rowForChildren, renderedHere);
      }
    };
    walk(root.current.child, null, true);
    this.cursor.set(test, test.rows.length);
  }

  /** The parent row for a new call: an effect hangs under its component's latest render, other calls where they
   *  were made. */
  parentFor(key, test) {
    if (!EFFECT_NAME.test(key)) return undefined;
    const component = key.replace(EFFECT_NAME, "");
    const row = this.latestRender.get(component);
    return row !== undefined && row < test.rows.length ? row : undefined;
  }

  endTest() {
    this.latestRender.clear();
  }
}

/** Install the DevTools hook React looks for when it loads, feeding commits to 'recorder'. Must run before
 *  react-dom is imported. An existing hook (real DevTools) is kept and still called.
 *
 *  Test runners load react-dom once per worker and keep it across test files, while each file gets a new recorder:
 *  so the hook is installed once and each later call only points it at the new recorder. */
export function installReactHook(recorder, target = globalThis) {
  const tracker = new RenderTracker(recorder);
  recorder.renders = tracker;
  const existing = target[HOOK];
  if (existing?.__repomap) {
    existing.__repomap.tracker = tracker;
    return tracker;
  }

  const state = { tracker };
  if (existing && typeof existing.onCommitFiberRoot === "function") {
    const original = existing.onCommitFiberRoot.bind(existing);
    existing.onCommitFiberRoot = (id, root, ...rest) => {
      safely(() => state.tracker.commit(root));
      return original(id, root, ...rest);
    };
    existing.__repomap = state;
    return tracker;
  }

  let nextId = 0;
  target[HOOK] = {
    __repomap: state,
    supportsFiber: true,
    isDisabled: false,
    renderers: new Map(),
    inject(renderer) {
      nextId += 1;
      this.renderers.set(nextId, renderer);
      return nextId;
    },
    onCommitFiberRoot(id, root) {
      safely(() => state.tracker.commit(root));
    },
    onCommitFiberUnmount() {},
    onPostCommitFiberRoot() {},
    checkDCE() {},
  };
  return tracker;
}

/** A bug in reading React's tree must never fail the user's test. */
function safely(body) {
  try {
    body();
  } catch (error) {
    if (process.env.REPOMAP_DEBUG) console.error("repomap: could not read a React commit:", error);
  }
}
