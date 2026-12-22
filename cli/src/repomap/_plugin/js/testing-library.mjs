// A test's actions as step rows (docs/typescript-design.md, React): 'user.click(Apply)' and 'fireEvent.change(...)'
// from Testing Library become rows of kind "step", in call order, so the handlers, renders and effects that follow
// read as what that action caused:
//
//   type "SAVE10" into "Discount code"
//     DiscountForm.onChange ...
//     DiscountForm  render 2: state 1: "" -> "S"
//   click "Apply"
//     DiscountForm.apply ...
//
// A step row is [seq, 1, null, "<step>:click", {target, text}, null, null, {kind: "step", action, target, text}].
// It is a heading, not a call: rows after it keep their own parents, and the graph leaves step rows out of reach and
// impact. Library functions are wrapped from the test setup file; a test that uses neither library is unchanged.

/** user-event calls that act on one element, and those that take something else first. */
const ELEMENT_ACTIONS = ["click", "dblClick", "tripleClick", "hover", "unhover", "type", "clear", "selectOptions",
                         "deselectOptions", "upload"];
const OTHER_ACTIONS = ["keyboard", "paste", "tab"];
const LABEL_LENGTH = 40;

/** What a person would call an element: its label for a form field, else its accessible name or text. */
export function describeTarget(element) {
  if (!element || typeof element !== "object" || typeof element.tagName !== "string") return null;
  const cut = text => {
    const clean = String(text).replace(/\s+/g, " ").trim();
    return clean.length > LABEL_LENGTH ? clean.slice(0, LABEL_LENGTH - 1) + "…" : clean;
  };
  const aria = element.getAttribute?.("aria-label");
  if (aria) return cut(aria);

  const tag = element.tagName.toLowerCase();
  if (["input", "textarea", "select"].includes(tag)) {
    // the label's own text, without the value typed into the field inside it
    const label = element.labels?.[0];
    if (label) {
      const own = [...label.childNodes].filter(node => node.nodeType === 3).map(node => node.textContent).join(" ");
      if (own.trim()) return cut(own);
      return cut(label.textContent);
    }
    const named = element.getAttribute?.("placeholder") || element.getAttribute?.("name");
    if (named) return cut(named);
    return `<${tag}>`;
  }
  const text = element.textContent;
  return text && text.trim() ? cut(text) : `<${tag}>`;
}

/** The step's details: what was done, to what, and with what text. */
function stepInfo(action, args) {
  const [first, second] = args;
  const info = { kind: "step", action };
  if (ELEMENT_ACTIONS.includes(action) || action.startsWith("fireEvent.")) {
    const target = describeTarget(first);
    if (target) info.target = target;
    if (action === "type" && typeof second === "string") info.text = second;
    if (action === "fireEvent.change" && second?.target && "value" in second.target) info.text = String(second.target.value);
  } else if (typeof first === "string") {
    info.text = first;
  }
  return info;
}

/** Wrap 'method' of 'owner' so each call adds a step row before it runs; nested library calls add none.
 *  'recorderNow' gives the recorder at the time of the call: the libraries stay loaded across test files, each of
 *  which has its own recorder. */
function wrapMethod(recorderNow, owner, method, action) {
  const original = owner[method];
  if (typeof original !== "function" || original.__repomapStep) return;
  const wrapped = function (...args) {
    const recorder = recorderNow();
    if (!recorder || recorder.inStep) return original.apply(this, args);
    recorder.addStep(stepInfo(action, args));
    recorder.inStep = true;
    let result;
    try {
      result = original.apply(this, args);
    } catch (error) {
      recorder.inStep = false;
      throw error;
    }
    if (result && typeof result.then === "function") {
      return result.finally(() => { recorder.inStep = false; });
    }
    recorder.inStep = false;
    return result;
  };
  wrapped.__repomapStep = true;
  owner[method] = wrapped;
}

/** Wrap every action of a user-event instance or of user-event's direct API. */
function wrapUserEvent(recorderNow, api) {
  for (const action of [...ELEMENT_ACTIONS, ...OTHER_ACTIONS]) wrapMethod(recorderNow, api, action, action);
}

/** Make Testing Library's actions add step rows to the recorder 'recorderNow()' returns when they run. 'modules'
 *  are the loaded packages, any of which may be missing: {userEvent: the default export of
 *  '@testing-library/user-event', fireEvent: '@testing-library/react''s}. Wrapping the same package again does
 *  nothing. */
export function recordUserActions(recorderNow, { userEvent, fireEvent } = {}) {
  if (userEvent && typeof userEvent === "object" && !userEvent.__repomapSteps) {
    userEvent.__repomapSteps = true;
    wrapUserEvent(recorderNow, userEvent);
    const setup = userEvent.setup;
    if (typeof setup === "function") {
      userEvent.setup = function (...args) {
        const instance = setup.apply(this, args);
        wrapUserEvent(recorderNow, instance);
        // 'user.setup()' on an instance makes another instance with the same options
        const nested = instance.setup;
        if (typeof nested === "function") {
          instance.setup = (...more) => {
            const inner = nested.apply(instance, more);
            wrapUserEvent(recorderNow, inner);
            return inner;
          };
        }
        return instance;
      };
    }
  }
  if (typeof fireEvent === "function" && !fireEvent.__repomapSteps) {
    fireEvent.__repomapSteps = true;
    for (const name of Object.keys(fireEvent)) {
      if (typeof fireEvent[name] === "function") wrapMethod(recorderNow, fireEvent, name, `fireEvent.${name}`);
    }
  }
}

/** Load the Testing Library packages the project has and wrap them. Run from a test setup file, before tests import
 *  them; a package that isn't installed is skipped. */
export async function recordUserActionsFromProject(recorderNow, load = specifier => import(specifier)) {
  const modules = {};
  try {
    const loaded = await load("@testing-library/user-event");
    modules.userEvent = loaded.default?.setup ? loaded.default : loaded.userEvent ?? loaded.default;
  } catch {
    // not installed: tests can't use it either
  }
  try {
    modules.fireEvent = (await load("@testing-library/react")).fireEvent;
  } catch {
    // not a React project, or not tested with Testing Library
  }
  recordUserActions(recorderNow, modules);
}
