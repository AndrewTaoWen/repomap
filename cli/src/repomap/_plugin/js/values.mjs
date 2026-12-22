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
  if (value === null) return "null";
  const kind = typeof value;
  if (kind !== "object" && kind !== "function") return kind;
  if (kind === "function") return "function";
  const constructor = Object.getPrototypeOf(value)?.constructor;
  return constructor && typeof constructor.name === "string" && constructor.name ? constructor.name : "Object";
}

/** {type, repr} of a value, its text cut to REPR_LENGTH characters. A value whose text fails is recorded as such. */
export function short(value) {
  let text;
  try {
    text = typeof value === "string" ? JSON.stringify(value) : inspect(value, INSPECT_OPTIONS);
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
