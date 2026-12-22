// The part of repomap that runs inside a JS test process. Code rewritten by the instrumenter (instrument.mjs) calls it
// at every function call and every line; a test runner adapter (vitest.mjs, jest.mjs...) tells it when each test
// starts and ends. At the end it writes the same JSON the Python tracer (repomap_trace.py) writes:
//
//   root       the package folder, relative to its parent ("shopkit")
//   tests      {test id: {"outcome": pass|fail|skip, "lines": ["shopkit/cart.ts:12", ...]}}
//   functions  {key: {"first": line, "calls": n, "args": {name: summary}, "returns": summary, "raises": {type: n}}}
//   edges      [[caller, callee], ...]; the caller is "<test>" for calls made from test code
//   calls      {test id: {"steps", "truncated", "call_seq", "teardown_seq",
//                         "rows": [[seq, depth, parent_seq, function, args, ret, raised], ...]}}
//
// Call order with async code (docs/typescript-design.md, D5): each call runs inside AsyncLocalStorage holding its own
// row, so code that runs later (after an await, in a timer, in Promise.all) still knows which call it belongs to.
// An async function's row gets its result when its promise settles.
//
// Values come from your tests and can hold fixture secrets: the output is local data.
import { AsyncLocalStorage } from "node:async_hooks";
import { writeFileSync } from "node:fs";
import { newSummary, note, short } from "./values.mjs";

const STEPS = Number(process.env.REPOMAP_STEPS ?? 500); // call-order rows kept per test; 0 turns call order off
const VALUES = process.env.REPOMAP_VALUES !== "0"; // keep a short text of each call's arguments and result
const SAMPLES = Number(process.env.REPOMAP_SAMPLES ?? 30); // calls per function per test that feed value summaries

/** Where in the call tree the running code is: the frame of the innermost recorded call, or none in test code. */
const current = new AsyncLocalStorage();

export class Recorder {
  constructor(root = "") {
    this.root = root;
    this.tests = new Map(); // test id -> {outcome, lines: Set}
    this.functions = {}; // key -> {first, calls, args, returns, raises}
    this.edges = new Set(); // "caller\u0000callee"
    this.callsOut = {}; // test id -> call order of that test
    this.test = null; // the running test: {id, lines, rows, steps, callsPerFunction, phaseSeq}
    this.outside = new Set(); // lines run outside any test (imports, beforeAll hooks) since the last share
    this.sinceShare = []; // tests that ended since the last share
  }

  // ---------- test start and end (called by a runner adapter) ----------

  /** A test starts: lines and calls from now on belong to it. */
  beginTest(id) {
    this.test = { id, lines: new Set(), rows: [], steps: 0, callsPerFunction: new Map(),
                  phaseSeq: { call: null, teardown: null } };
  }

  /** Note the row where the test body ('call') or teardown begins; rows before 'call' ran in setup. */
  markPhase(phase) {
    if (this.test && this.test.phaseSeq[phase] === null) this.test.phaseSeq[phase] = this.test.rows.length;
  }

  /** The test ended. 'shared' holds lines that hooks shared by several tests ran (beforeAll), credited to it too. */
  endTest(outcome, shared = []) {
    const test = this.test;
    if (!test) return;
    const kept = this.tests.get(test.id) ?? { outcome: "pass", lines: new Set() };
    for (const line of test.lines) kept.lines.add(line);
    for (const line of shared) kept.lines.add(line);
    if (outcome !== "pass" && kept.outcome === "pass") kept.outcome = outcome;
    this.tests.set(test.id, kept);
    this.sinceShare.push(test.id);
    if (STEPS) {
      this.callsOut[test.id] = { steps: test.steps, truncated: test.steps > STEPS, rows: test.rows,
                                 call_seq: test.phaseSeq.call, teardown_seq: test.phaseSeq.teardown };
    }
    this.test = null;
  }

  /** Lines run while 'body' runs, outside any test (a beforeAll hook): returned so the adapter can credit them to
   *  every test that depends on that hook. */
  collectLines(body) {
    const outer = this.test;
    const collector = { id: null, lines: new Set(), rows: [], steps: 0, callsPerFunction: new Map(),
                        phaseSeq: { call: null, teardown: null } };
    this.test = collector;
    const finish = () => { this.test = outer; return [...collector.lines]; };
    try {
      const result = body();
      if (result && typeof result.then === "function") return result.then(finish, error => { finish(); throw error; });
      return finish();
    } catch (error) {
      finish();
      throw error;
    }
  }

  // ---------- called by rewritten code ----------

  /** A line of package code ran. */
  line(file, number) {
    (this.test ? this.test.lines : this.outside).add(`${file}:${number}`);
  }

  /** Credit lines that ran outside any test (a test file's imports, its beforeAll hooks) to every test that ended
   *  since the last call, then start over. A runner adapter calls it when a test file is done: those lines ran for
   *  the file's tests, the way Python credits module- and class-scoped fixtures. */
  shareOutsideLines() {
    for (const id of this.sinceShare) {
      const test = this.tests.get(id);
      for (const line of this.outside) test.lines.add(line);
    }
    this.outside = new Set();
    this.sinceShare = [];
  }

  /** Run one call of a package function: 'body' is the function's original code, 'names' its parameter names and
   *  'args' the values it was called with. Returns what the body returns. */
  call(key, first, names, args, body) {
    return this.run(this.enter(key, first, names, args), body, false);
  }

  /** Same as 'call' for an async function: its row's result is the value its promise settles to. */
  callAsync(key, first, names, args, body) {
    return this.run(this.enter(key, first, names, args), body, true);
  }

  /** Run 'body' as the call 'frame', so calls it makes (now or after an await) hang under it. */
  run(frame, body, isAsync) {
    let result;
    try {
      result = current.run(frame, body);
    } catch (error) {
      this.leave(frame, undefined, error);
      throw error;
    }

    if (isAsync) {
      return Promise.resolve(result).then(value => { this.leave(frame, value); return value; },
                                          error => { this.leave(frame, undefined, error); throw error; });
    }

    this.leave(frame, result);
    return result;
  }

  enter(key, first, names, args) {
    const info = this.functions[key] ??= { first, calls: 0, args: {}, returns: newSummary(), raises: {} };
    info.calls += 1;

    const parent = current.getStore();
    this.edges.add(`${parent ? parent.key : "<test>"}\u0000${key}`);

    const test = this.test;
    const frame = { key, row: null, sampled: false, test: null };
    if (!test) return frame;

    // value summaries: only the first SAMPLES calls of a function in each test, so a hot loop stays cheap
    const seen = (test.callsPerFunction.get(key) ?? 0) + 1;
    test.callsPerFunction.set(key, seen);
    if (seen <= SAMPLES) {
      frame.sampled = true;
      names.forEach((name, index) => note(info.args[name] ??= newSummary(), args[index]));
    }

    // call order: one row per call, while under the cap
    if (STEPS && test.steps < STEPS) {
      const parentRow = parent?.test === test ? parent.row : null;
      const depth = parentRow === null ? 1 : test.rows[parentRow][1] + 1;
      const shown = VALUES ? Object.fromEntries(names.map((name, index) => [name, short(args[index])])) : null;
      frame.row = test.rows.length;
      test.rows.push([frame.row, depth, parentRow, key, shown, null, null]);
    }
    test.steps += 1;
    frame.test = test;
    return frame;
  }

  leave(frame, value, error) {
    const info = this.functions[frame.key];
    if (error !== undefined) {
      const type = error?.constructor?.name ?? typeof error;
      if (frame.sampled) info.raises[type] = (info.raises[type] ?? 0) + 1;
      if (frame.row !== null) frame.test.rows[frame.row][6] = type;
      return;
    }
    if (frame.sampled) note(info.returns, value);
    if (frame.row !== null && VALUES) frame.test.rows[frame.row][5] = short(value);
  }

  // ---------- for 'repomap call' ----------

  /** {type, repr} of a value, as rows show them. Calls the value's own code may make while it is shown (a custom
   *  inspect, a getter) are not recorded: they are repomap looking, not the program running. */
  describe(value) {
    const test = this.test;
    this.test = null;
    try {
      return short(value);
    } finally {
      this.test = test;
    }
  }

  // ---------- output ----------

  /** Everything recorded so far, in the tracer's JSON shape. */
  output() {
    const tests = {};
    for (const [id, test] of this.tests) tests[id] = { outcome: test.outcome, lines: [...test.lines].sort() };
    const edges = [...this.edges].map(edge => edge.split("\u0000")).sort((a, b) => (a.join() < b.join() ? -1 : 1));
    return { root: this.root, tests, functions: this.functions, edges, calls: this.callsOut };
  }

  write(path) {
    writeFileSync(path, JSON.stringify(this.output()));
  }
}

/** Several outputs (one per test file or worker) as one: tests, calls and edges side by side, function counts and
 *  value summaries added up. */
export function mergeOutputs(outputs) {
  const merged = { root: outputs[0]?.root ?? "", tests: {}, functions: {}, edges: [], calls: {} };
  const edges = new Set();
  const add = (into, from) => { for (const [key, value] of Object.entries(from)) into[key] = (into[key] ?? 0) + value; };
  const addSummary = (into, from) => { add(into.types, from.types); add(into.flags, from.flags); };

  for (const output of outputs) {
    Object.assign(merged.tests, output.tests);
    Object.assign(merged.calls, output.calls);
    for (const [caller, callee] of output.edges) edges.add(`${caller}\u0000${callee}`);
    for (const [key, info] of Object.entries(output.functions)) {
      const kept = merged.functions[key];
      if (!kept) {
        merged.functions[key] = structuredClone(info);
        continue;
      }
      kept.calls += info.calls;
      add(kept.raises, info.raises);
      addSummary(kept.returns, info.returns);
      for (const [name, summary] of Object.entries(info.args)) {
        if (kept.args[name]) addSummary(kept.args[name], summary);
        else kept.args[name] = structuredClone(summary);
      }
    }
  }
  merged.edges = [...edges].map(edge => edge.split("\u0000")).sort((a, b) => (a.join() < b.join() ? -1 : 1));
  return merged;
}
