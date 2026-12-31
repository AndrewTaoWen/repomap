// "Run with values…": the functions in a file that can be called on their own, and the call to offer for each, which
// you edit before 'repomap call' traces it; or the parameters to ask for one by one, the recorded values to suggest,
// and the call the answers make. Which functions there are comes from the CLI ('repomap callables', for Python and
// TypeScript/JavaScript); callablesIn below reads Python itself, for a CLI too old to answer. Kept free of the vscode
// API so it can be tested on its own.

/** A function you can call: a top-level 'def', or a method of a top-level class. Nested functions are left out. */
export interface Callable {
  name: string;
  className?: string;
  line: number;  // 0-based line of the 'def'
  args: Param[];  // the same parameters, for asking one by one
  receiver: "" | "self" | "cls" | "this";  // what a method is called on; "" for functions and static methods
  params: string[];  // what the caller passes: 'name', or 'name=default'; no self/cls, *args or **kwargs
  template?: string;  // the call to offer, when the CLI gave one
  start?: number; end?: number;  // its lines, counting from 1, when the CLI gave them
  language?: "python" | "javascript";  // what the CLI read it as; Python when missing
  component?: boolean;  // a React component: rendered with props ('<Row item={item} />'), its args are the props
}

const isJavaScript = (f: Callable) => f.language === "javascript";

const DEF = /^(\s*)(?:async\s+)?def\s+(\w+)\s*\(/;
const CLASS = /^(\s*)class\s+(\w+)/;

/** A parameter as the caller sees it. Keyword ones can only be passed by name, positional ones only by place. */
export interface Param { name: string; default?: string; kind: "any" | "keyword" | "positional" | "rest" | "prop" }

/** The callable functions in a file's text, in order. */
export function callablesIn(text: string): Callable[] {
  const lines = text.split(/\r?\n/);
  const found: Callable[] = [];
  let classIndent = -1, className: string | undefined;
  let defIndent = -1;  // inside a function body: deeper code is nested
  lines.forEach((line, index) => {
    if (!line.trim() || line.trimStart().startsWith("#")) return;
    const indent = line.length - line.trimStart().length;
    if (defIndent >= 0 && indent > defIndent) return;
    defIndent = -1;
    if (className !== undefined && indent <= classIndent) className = undefined;
    const isClass = line.match(CLASS);
    if (isClass) {
      if (indent === 0) { className = isClass[2]; classIndent = 0; } else defIndent = indent;  // nested class: skip
      return;
    }
    const isDef = line.match(DEF);
    if (!isDef) return;
    defIndent = indent;
    const inClass = className !== undefined && indent > classIndent;
    if (indent > 0 && !inClass) return;
    const { args, receiver } = paramsAfter(lines, index);
    const params = args.map(p => p.default !== undefined ? `${p.name}=${p.default}` : p.kind === "keyword" ? `${p.name}=${p.name}` : p.name);
    found.push({ name: isDef[2], className: inClass ? className : undefined, line: index, args, receiver: inClass ? receiver : "", params });
  });
  return found;
}

/** The parameter names of the 'def' on lines[start], reading on until its ')' if the signature spans lines. */
function paramsAfter(lines: string[], start: number): Pick<Callable, "args" | "receiver"> {
  let text = lines[start].slice(lines[start].indexOf("(") + 1);
  for (let k = start + 1; k < lines.length && closes(text) < 0; k++) text += " " + lines[k];
  const end = closes(text);
  const inside = text.slice(0, end < 0 ? text.length : end);
  const params: string[] = [];
  let depth = 0, piece = "";
  for (const ch of inside + ",") {
    if ("([{".includes(ch)) depth++;
    if (")]}".includes(ch)) depth--;
    if (ch === "," && depth === 0) { params.push(piece.trim()); piece = ""; } else piece += ch;
  }
  // 'due=None' keeps its default, so the offered call runs as soon as the required values are filled in; after a '*'
  // a parameter can only be passed by name
  const args: Param[] = [];
  let byName = false, receiver: Callable["receiver"] = "";
  for (const p of params) {
    if (!p) continue;
    if (p === "/") { args.forEach(a => { a.kind = "positional"; }); continue; }
    if (p.startsWith("*")) { byName = true; continue; }
    const name = p.split(/[:=]/)[0].trim(), defaultAt = topLevelEquals(p);
    if (name === "self" || name === "cls") { receiver = name; continue; }
    const kind = byName ? "keyword" : "any";
    args.push(defaultAt >= 0 ? { name, default: p.slice(defaultAt + 1).trim(), kind } : { name, kind });
  }
  return { args, receiver };
}

// the '=' that starts a parameter's default (not one inside its annotation's brackets), or -1
function topLevelEquals(param: string): number {
  let depth = 0;
  for (let k = 0; k < param.length; k++) {
    if ("([{".includes(param[k])) depth++;
    if (")]}".includes(param[k])) depth--;
    if (param[k] === "=" && depth === 0) return k;
  }
  return -1;
}

// where the signature's closing ')' is, or -1 while it is still open
function closes(text: string): number {
  let depth = 1;
  for (let k = 0; k < text.length; k++) {
    if ("([{".includes(text[k])) depth++;
    if (")]}".includes(text[k]) && --depth === 0) return k;
  }
  return -1;
}

/** The call offered to start from: 'parse_due(text, today)', 'TaskStore().add(title, due=None)' for a method, or
 *  'TaskStore()' for a constructor. The bare names stand for values you fill in. */
export function callTemplate(f: Callable): string {
  if (f.template) return f.template;
  const args = f.params.join(", ");
  if (f.className && f.name === "__init__") return `${f.className}(${args})`;
  return f.className ? `${f.className}().${f.name}(${args})` : `${f.name}(${args})`;
}

/** What 'repomap call' takes: the file from the recording's folder, ':', then the expression. */
export const callSpec = (file: string, expression: string) => `${file}:${expression.trim()}`;

/** The one-line answer after a call: what came back or what was raised. */
export function callOutcome(result: { returned?: { repr: string | null; type: string }; raised?: string }): string {
  if (result.raised) return `raised ${result.raised}`;
  const value = result.returned;
  return `returned ${value ? (value.repr ?? `<${value.type}>`) : "None"}`;
}

type Value = { type: string; repr: string | null } | null | undefined;

/** A recorded value as code you could type, or undefined when its text can't be turned back into it: an object's repr, or
 *  a value cut short when it was recorded (its repr is as long as they get, or has '...' where items were left out). */
export function valueAsCode(value: Value, reprLen = 300, language: Callable["language"] = "python"): string | undefined {
  const text = value?.repr;
  if (!text || text.length >= reprLen || text.includes("\n")) return undefined;
  if (language === "javascript") return javaScriptValueAsCode(text);
  let out = "", at = 0;
  const strings = /[bB]?(?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")/g;
  for (const match of [...text.matchAll(strings), null]) {
    // dates are in scope as date, datetime and timedelta
    const code = text.slice(at, match ? match.index : undefined).replace(/\bdatetime\.(date|datetime|timedelta)\(/g, "$1(");
    if (code.includes("...") || code.includes("…") || !/^[\s\d\w.,:+\-()[\]{}=]*$/.test(code)) return undefined;
    for (const word of code.matchAll(/(?<![\w.])[A-Za-z_]\w*/g)) {
      const next = code.slice(word.index! + word[0].length);
      const dateCall = ["date", "datetime", "timedelta"].includes(word[0]) && next.startsWith("(");
      const dateArgument = ["days", "seconds", "microseconds", "fold"].includes(word[0]) && next.startsWith("=");
      const empty = ["set", "frozenset"].includes(word[0]) && next.startsWith("(");
      if (!dateCall && !dateArgument && !empty && !["True", "False", "None", "inf", "nan"].includes(word[0])) return undefined;
      if (["inf", "nan"].includes(word[0])) return undefined;  // not names in Python
    }
    out += code + (match ? match[0] : "");
    at = match ? match.index! + match[0].length : text.length;
  }
  return out;
}

/** A recorded JavaScript value (as Node's util.inspect shows it) as code you could type: numbers, strings, true,
 *  false, null, undefined, and arrays and plain objects of those. A class instance, a Map or a value cut short
 *  can't be typed. */
function javaScriptValueAsCode(text: string): string | undefined {
  let code = "";
  const strings = /'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`/g;
  let at = 0;
  for (const match of [...text.matchAll(strings), null]) {
    code += text.slice(at, match ? match.index : undefined) + " ";
    at = match ? match.index! + match[0].length : text.length;
  }
  if (code.includes("...") || code.includes("…") || !/^[\s\d\w.,:+\-[\]{}]*$/.test(code)) return undefined;
  for (const word of code.matchAll(/(?<![\w.])[A-Za-z_$][\w$]*/g)) {
    const isKey = /^\s*:/.test(code.slice(word.index! + word[0].length));
    if (!isKey && !["true", "false", "null", "undefined", "NaN", "Infinity"].includes(word[0])) return undefined;
  }
  return text;
}

/** One thing to ask for: a parameter, or the object a method is called on (name 'self'). */
export interface Question { name: string; value: string; default?: string; hint: string }

/** What to ask for, to call a function with values of your own. Recorded values that can be typed are filled in. */
export function questionsFor(f: Callable, recorded: Record<string, Value> = {}, reprLen = 300): Question[] {
  const questions: Question[] = [];
  if (f.className && f.receiver === "self" && f.name !== "__init__") {
    questions.push({ name: "self", value: `${f.className}()`, hint: `the ${f.className} to call it on` });
  }
  if (f.className && f.receiver === "this") {
    questions.push({ name: "this", value: newInstance(f), hint: `the ${f.className} to call it on` });
  }
  for (const p of f.args) {
    const value = valueAsCode(recorded[p.name], reprLen, f.language), seen = recorded[p.name];
    const hint = value === undefined && seen ? `recorded as ${seen.repr ?? seen.type}, which can't be typed` : value !== undefined ? "a recorded value" : "";
    questions.push({ name: p.name, value: value ?? "", ...(p.default !== undefined ? { default: p.default } : {}), hint });
  }
  return questions;
}

/** Why an answer won't do, or undefined. A parameter with a default may be left empty. */
export const answerProblem = (q: Question, answer: string): string | undefined =>
  answer.trim() || q.default !== undefined ? undefined : `${q.name} needs a value`;

/** The call the answers make. Empty answers take the default; what follows one is passed by name, where Python allows. */
export function callFromAnswers(f: Callable, answers: Record<string, string>): string {
  if (isJavaScript(f)) return javaScriptCall(f, answers);
  const parts: string[] = [];
  let skipped = false;
  const given = (p: Param) => (answers[p.name] ?? "").trim();
  const lastPositional = f.args.reduce((last, p, k) => p.kind === "positional" && given(p) ? k : last, -1);
  f.args.forEach((p, k) => {
    const answer = given(p) || (k <= lastPositional ? p.default ?? "" : "");
    if (!answer) { skipped = true; return; }
    // a lambda or a tuple without brackets is one value
    const text = needsBrackets(answer) ? `(${answer})` : answer;
    parts.push(p.kind === "keyword" || (skipped && p.kind === "any") ? `${p.name}=${text}` : text);
  });
  const args = parts.join(", ");
  if (!f.className) return `${f.name}(${args})`;
  if (f.name === "__init__") return `${f.className}(${args})`;
  const on = f.receiver === "self" ? (answers.self ?? "").trim() || `${f.className}()` : f.className;
  return `${/^[A-Za-z_][\w.]*(\([^()]*\))?$/.test(on) ? on : `(${on})`}.${f.name}(${args})`;
}

// the instance a TypeScript/JavaScript method is offered on: the constructor call from the CLI's template
// ('new Cart(catalog).add(sku, qty)' gives 'new Cart(catalog)'), or 'new Cart()'
function newInstance(f: Callable): string {
  const suffix = `.${f.name}(${f.params.join(", ")})`;
  return f.template?.endsWith(suffix) ? f.template.slice(0, -suffix.length) : `new ${f.className}()`;
}

// The JavaScript call the answers make: arguments go by place, so an empty answer before a given one passes
// 'undefined' (which takes the default); a constructor is called with 'new', a method on the instance answered.
function javaScriptCall(f: Callable, answers: Record<string, string>): string {
  // a React component is rendered with the props answered; a prop left empty is left out, so its default applies
  if (f.component) {
    const props = f.args.map(p => [p.name, (answers[p.name] ?? "").trim()]).filter(([, answer]) => answer);
    return `<${f.name}${props.map(([name, answer]) => ` ${name}={${answer}}`).join("")} />`;
  }
  const given = f.args.map(p => (answers[p.name] ?? "").trim());
  const last = given.reduce((at, answer, k) => answer ? k : at, -1);
  const args = f.args.slice(0, last + 1).map((p, k) => {
    const answer = given[k] || "undefined";
    const text = needsBrackets(answer) ? `(${answer})` : answer;
    return p.kind === "rest" ? `...${text}` : text;
  }).join(", ");
  if (!f.className) return `${f.name}(${args})`;
  if (f.name === "constructor") return `new ${f.className}(${args})`;
  if (f.receiver !== "this") return `${f.className}.${f.name}(${args})`;
  const on = (answers.this ?? "").trim() || newInstance(f);
  return `${/^[A-Za-z_$][\w$.]*$/.test(on) ? on : `(${on})`}.${f.name}(${args})`;
}

// a comma outside brackets and strings would make one answer two arguments
function needsBrackets(text: string): boolean {
  let depth = 0, quote = "";
  for (let k = 0; k < text.length; k++) {
    if (quote) { if (text[k] === "\\") k++; else if (text[k] === quote) quote = ""; continue; }
    if (text[k] === "'" || text[k] === '"') quote = text[k];
    else if ("([{".includes(text[k])) depth++;
    else if (")]}".includes(text[k])) depth--;
    else if (text[k] === "," && depth === 0) return true;
  }
  return false;
}

/** The answers that differ from what was offered, as 'repomap call --set' takes them: the rest stay the test's own. */
export function changedAnswers(questions: Question[], answers: Record<string, string>): string[] {
  return questions.filter(q => answers[q.name]?.trim() && answers[q.name].trim() !== q.value.trim())
    .map(q => `${q.name}=${answers[q.name].trim()}`);
}
