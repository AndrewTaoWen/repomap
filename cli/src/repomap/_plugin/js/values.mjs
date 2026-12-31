// How the JS recorder writes values down: a short text for the Flow panel ({type, repr}), and a summary of what kinds
// of values a function saw (empty, zero, negative, unusual characters...). Both match what the Python tracer writes,
// so graph.db, 'repomap query gaps' and the panel read them the same way. See docs/typescript-design.md, D8.
import { inspect } from "node:util";

export const REPR_LENGTH = Number(process.env.REPOMAP_REPR || 300);

const INSPECT_OPTIONS = {
  depth: 3, breakLength: Infinity, maxArrayLength: 20, maxStringLength: REPR_LENGTH, compact: true, getters: false,
};

/** The type of a value as the panel shows it: 'number', 'string', 'null', 'undefined', 'Array', 'Map', a class
 *  name such as 'Cart', or 'function'. */
export function typeName(value) {
  // a proxy can throw on any property read (Chai's 'expect(...)' does on names it doesn't know)
  try {
    return typeNameOf(value);
  } catch {
    return "Object";
  }
}

function typeNameOf(value) {
  if (value === null) return "null";
  if (isReactElement(value)) return "ReactElement";
  const kind = typeof value;
  if (kind !== "object" && kind !== "function") return kind;
  if (kind === "function") return "function";
  const constructor = Object.getPrototypeOf(value)?.constructor;
  return constructor && typeof constructor.name === "string" && constructor.name ? constructor.name : "Object";
}

// ---------- React elements and functions, written the way code reads (docs/typescript-design.md, React) ----------

const ELEMENT_TAGS = new Set(["react.element", "react.transitional.element"]);
const PROP_LENGTH = 40;

/** True for what JSX makes: '<Button label="Buy" />' is an object whose '$$typeof' is React's element symbol. */
export function isReactElement(value) {
  try {
    return value !== null && typeof value === "object" && typeof value.$$typeof === "symbol" &&
      ELEMENT_TAGS.has(value.$$typeof.description);
  } catch {
    return false;  // a proxy that throws on unknown property names
  }
}

/** 'Button' for a component, 'div' for a tag, and the inner name for memo and forwardRef wrappers. */
function componentName(type) {
  if (typeof type === "string") return type;
  if (typeof type === "function") return type.displayName || type.name || "Anonymous";
  if (type && typeof type === "object") {
    if (type.displayName) return type.displayName;
    if (type.type) return componentName(type.type);      // memo(Component)
    if (type.render) return componentName(type.render);  // forwardRef(render)
  }
  if (typeof type === "symbol") return type.description === "react.fragment" ? "" : String(type.description);
  return "Anonymous";
}

/** 'ƒ applyCode', 'ƒ mock' for test doubles, 'ƒ' for a nameless function. */
function functionText(fn) {
  if (fn._isMockFunction || fn.mock?.calls) return "ƒ mock";
  return fn.name ? `ƒ ${fn.name}` : "ƒ";
}

/** One prop's value inside an element: short, so a whole element fits on a line. */
function propText(value) {
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "function") return `{${functionText(value)}}`;
  if (isReactElement(value)) return `{${elementText(value, 1)}}`;
  let text;
  try {
    text = inspect(readable(value), { ...INSPECT_OPTIONS, depth: 1 });
  } catch {
    text = "…";
  }
  if (text.length > PROP_LENGTH) text = text.slice(0, PROP_LENGTH - 1) + "…";
  return `{${text}}`;
}

/** '<LineItem item={{ sku: "A1", … }} onRemove={ƒ remove} />', or '<main>…</main>' when it has children. */
function elementText(element, depth = 0) {
  const name = componentName(element.type);
  const props = element.props ?? {};
  const attributes = Object.entries(props)
    .filter(([key]) => key !== "children")
    .map(([key, value]) => value === true ? key : `${key}=${propText(value)}`);
  if (element.key !== null && element.key !== undefined) attributes.unshift(`key=${JSON.stringify(String(element.key))}`);

  const open = [name, ...attributes].join(" ");
  const children = props.children;
  if (children === undefined || children === null || children === false) return `<${open} />`;
  if (typeof children === "string" || typeof children === "number") {
    return `<${open}>${String(children).slice(0, PROP_LENGTH)}</${name}>`;
  }
  if (depth === 0 && isReactElement(children)) return `<${open}>${elementText(children, 1)}</${name}>`;
  return `<${open}>…</${name}>`;
}

/** A copy of a value, up to a few levels deep, in which functions and React elements print the way code reads them.
 *  Other objects are left as they are. */
function readable(value, depth = 0, seen = new WeakMap()) {
  if (typeof value === "function") return printsAs(functionText(value));
  if (value === null || typeof value !== "object") return value;
  if (isReactElement(value)) return printsAs(elementText(value));
  if (depth > 3) return value;
  if (seen.has(value)) return seen.get(value);

  const prototype = Object.getPrototypeOf(value);
  if (Array.isArray(value)) {
    const copy = [];
    seen.set(value, copy);
    // 'inspect' shows the first 20 items and counts the rest, so only those need a readable copy
    value.forEach((item, index) => copy.push(index <= 20 ? readable(item, depth + 1, seen) : item));
    return copy;
  }
  if (!isPlainPrototype(prototype)) return value;  // class instances print as they are
  const copy = {};
  seen.set(value, copy);
  for (const key of Object.keys(value).slice(0, 30)) {
    const descriptor = Object.getOwnPropertyDescriptor(value, key);
    copy[key] = descriptor && "value" in descriptor ? readable(descriptor.value, depth + 1, seen) : value[key];
  }
  return copy;
}

/** True for '{...}' objects, also ones made in another realm: Jest runs each test file in its own context, whose
 *  'Object.prototype' is not this one. */
function isPlainPrototype(prototype) {
  return prototype === null || (Object.getPrototypeOf(prototype) === null && prototype.constructor?.name === "Object");
}

/** An object that 'inspect' prints as the given text, with no quotes. */
function printsAs(text) {
  return { [inspect.custom]: () => text };
}

/** {type, repr} of a value, its text cut to REPR_LENGTH characters. A value whose text fails is recorded as such. */
export function short(value) {
  let text;
  try {
    text = typeof value === "string" ? JSON.stringify(value) : inspect(readable(value), INSPECT_OPTIONS);
  } catch (error) {
    text = `<repr failed: ${error?.name ?? "Error"}>`;
  }
  if (text.length > REPR_LENGTH) text = text.slice(0, REPR_LENGTH - 1) + "…";
  return { type: typeName(value), repr: text };
}

/** A fresh summary: how often each type and each kind of value was seen. */
export function newSummary() {
  return { types: {}, flags: {} };
}

const SEPARATORS = ",;:/=&@|";
const QUOTES = "\"'`";

function count(table, key) {
  table[key] = (table[key] ?? 0) + 1;
}

/** The character classes of a non-empty string: what kind of text the tests actually fed in. Same flags as the
 *  Python tracer's 'note_str'. */
function noteString(flags, text) {
  const head = text.slice(0, 200);
  if (/[^\x00-\x7f]/.test(text)) {
    count(flags, "non_ascii");
    if ([...head].some(character => character > "\x7f" && /\p{Nd}/u.test(character))) count(flags, "non_ascii_digit");
  }
  if (text[0] === "+" || text[0] === "-") count(flags, "sign_prefix");
  if (["0x", "0o", "0b"].includes(text.slice(0, 2).toLowerCase())) count(flags, "radix_prefix");
  if ([...head].some(character => QUOTES.includes(character))) count(flags, "quote");
  if ([...head].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) {
    count(flags, "control_char");
  }

  // an empty field: a separator at either end, or two separators with nothing between them
  const compact = head.replaceAll(" ", "");
  const isSeparator = character => SEPARATORS.includes(character);
  if (compact && (isSeparator(compact[0]) || isSeparator(compact.at(-1)) ||
      [...compact].some((character, index) => index > 0 && isSeparator(character) && isSeparator(compact[index - 1])))) {
    count(flags, "empty_field");
  }
}

/** Add one value to a summary. */
export function note(summary, value) {
  count(summary.types, typeName(value));
  const flags = summary.flags;
  try {
    if (value === null) {
      count(flags, "none");
    } else if (value === undefined) {
      count(flags, "undefined");
    } else if (typeof value === "boolean") {
      count(flags, value ? "true" : "false");
    } else if (typeof value === "number" || typeof value === "bigint") {
      if (Number.isNaN(value)) count(flags, "nan");
      else count(flags, value == 0 ? "zero" : value < 0 ? "negative" : "positive");
    } else if (typeof value === "string" || Array.isArray(value) || value instanceof Map || value instanceof Set) {
      const size = typeof value === "string" || Array.isArray(value) ? value.length : value.size;
      count(flags, size === 0 ? "empty" : "nonempty");
      if (typeof value === "string" && value && value.trim() !== value) count(flags, "edge_whitespace");
      if (typeof value === "string" && value) noteString(flags, value);
    } else if (typeName(value) === "Object") {
      count(flags, Object.keys(value).length === 0 ? "empty" : "nonempty");
    }
  } catch {
    count(flags, "unsummarisable");
  }
}
