// What the panel's two input forms ask for: a test's calls and a call's values, the project's functions and a
// function's parameters, and running either. Kept free of the vscode API so it can be tested on its own: files, recorded
// runs and the CLI are handed in.
import { Callable, Question, callFromAnswers, callOutcome, callSpec, changedAnswers, answerProblem, questionsFor } from "./calls";
import type { CallResult, RecordedFunction, RecordedRun } from "./cli";
import { isJavaScriptFile, isTestFile } from "./languages";
import { Kept, callsOf, nameOf, questionsFrom, recordedAs, recordedValues } from "./prompts";

/** A question from the page. Functions are named by their file, from the recording's folder, and 'Class.method'. */
export type FormQuestion =
  | { type: "testCalls"; test: string }
  | { type: "testFields"; test: string; key: string; nth: number }
  | { type: "runTest"; test: string; key: string; nth: number; values: Record<string, string> }
  | { type: "callables" }
  | { type: "functionFields"; file: string; name: string }
  | { type: "callText"; file: string; name: string; values: Record<string, string> }
  | { type: "runFunction"; file: string; name: string; values: Record<string, string>; call: string }
  | { type: "functionOf"; key: string };

export const FORM_QUESTIONS: ReadonlySet<string> = new Set<FormQuestion["type"]>(
  ["testCalls", "testFields", "runTest", "callables", "functionFields", "callText", "runFunction", "functionOf"]);

export interface FormSources {
  /** The project's source files (Python, TypeScript, JavaScript), from the recording's folder. */
  files(): Promise<string[]>;
  read(file: string): Promise<string>;
  /** The functions in a file's text that can be called on their own ('repomap callables'). */
  callables(file: string, text: string): Promise<Callable[]>;
  functions(): Promise<RecordedFunction[]>;
  run(test: string): Promise<RecordedRun> | undefined;
  call(spec: string): Promise<CallResult>;
  callFrom(from: { test: string; key: string; nth: number; set: string[] }): Promise<CallResult>;
  /** Shows a run once it is recorded. */
  show(name: string): Promise<void>;
  memory: { get<T>(key: string, fallback: T): T; update(key: string, value: unknown): PromiseLike<void> };
}

/** What a run from a form gives back: its name in the Flow list, and what came back or was raised. */
export interface FormRun { name: string; outcome: string }
interface Last { values: Record<string, string>; call: string }

const said = (error: unknown) => new Error((error as Error).message.replace(/^repomap call: /, ""));

export class Forms {
  constructor(private readonly from: FormSources) {}

  async answer(q: FormQuestion): Promise<unknown> {
    switch (q.type) {
      case "testCalls": return this.testCalls(q.test);
      case "testFields": return this.testFields(q.test, q.key, q.nth);
      case "runTest": {
        const set = changedAnswers(await this.testFields(q.test, q.key, q.nth), q.values);
        return this.finish(this.from.callFrom({ test: q.test, key: q.key, nth: q.nth, set }));
      }
      case "callables": return this.callables();
      case "functionFields": return this.functionFields(q.file, q.name);
      case "callText": return this.callText(q.file, q.name, q.values);
      case "runFunction": {
        await this.from.memory.update(this.remembered(q.file, q.name), { values: q.values, call: q.call } satisfies Last);
        return this.finish(this.from.call(callSpec(q.file, q.call)));
      }
      case "functionOf": return this.functionOf(q.key);
    }
  }

  private async finish(running: Promise<CallResult>): Promise<FormRun> {
    const run = await running.catch(error => { throw said(error); });
    await this.from.show(run.name);
    return { name: run.name, outcome: callOutcome(run.result) };
  }

  /** A test's calls, in order: module code, nested functions and lambdas can't be called again, so they are left out. */
  private async testCalls(test: string) {
    const run = await this.from.run(test);
    if (!run) throw new Error(`Couldn't read ${test}.`);
    const keys = [...new Set(run.rows.map(row => row.function))].filter(key => !/<\w+>/.test(key));
    const numbers = new Map(keys.map(key => [key, callsOf(run, key)]));
    const next = new Map<string, number>();
    const short = (key: string) => key.slice(key.indexOf(":") + 1);
    const shared = (key: string) => keys.some(other => other !== key && short(other) === short(key));
    return run.rows.flatMap((row, index) => {
      const calls = numbers.get(row.function);
      if (!calls || row.info?.skipped) return [];  // a render React skipped ran nothing: callsOf leaves it out too
      const nth = (next.get(row.function) ?? 0) + 1;
      next.set(row.function, nth);
      const name = short(row.function) + (shared(row.function) ? ` in ${row.function.split(":")[0]}` : ""), { label, description } = calls[nth - 1];
      return [{ key: row.function, nth, row: index, label: calls.length > 1 ? `${name}, call ${nth} of ${calls.length}` : name,
        note: `${label.replace(/^\d+\. /, "")} ${description}` }];
    });
  }

  private async testFields(test: string, key: string, nth: number): Promise<Kept[]> {
    const run = await this.from.run(test), call = run && callsOf(run, key)[nth - 1];
    if (!call) throw new Error(`${test} has no call ${nth} of ${key.slice(key.indexOf(":") + 1)} any more.`);
    return questionsFrom(call.row, run.repr_len, isJavaScriptFile(key.slice(0, key.indexOf(":"))) ? "javascript" : "python");
  }

  /** Every function that can be called on its own, tested or not. */
  private async callables() {
    const found: Array<{ file: string; name: string; label: string; note: string }> = [];
    for (const file of (await this.from.files()).filter(file => !isTestFile(file)).sort()) {
      const text = await this.from.read(file).catch(() => "");
      for (const f of await this.from.callables(file, text).catch(() => [])) found.push({ file, name: nameOf(f), label: nameOf(f), note: file });
    }
    const times = new Map<string, number>();
    for (const f of found) times.set(f.name, (times.get(f.name) ?? 0) + 1);
    return found.map(f => times.get(f.name)! > 1 ? { ...f, label: `${f.name} in ${f.file}` } : f);
  }

  private async callable(file: string, name: string): Promise<Callable> {
    const f = (await this.from.callables(file, await this.from.read(file))).find(f => nameOf(f) === name);
    if (!f) throw new Error(`Couldn't find ${name} in ${file} as a function you can call.`);
    return f;
  }

  private remembered(file: string, name: string): string { return `form:${file}:${name}`; }

  /** A function's fields: what you last ran it with, or else its recorded values where they can be typed. */
  private async functionFields(file: string, name: string) {
    const f = await this.callable(file, name);
    const last = this.from.memory.get<Last | undefined>(this.remembered(file, name), undefined);
    const recorded = await recordedValues(await this.from.functions().catch(() => []), file, f, test => this.from.run(test));
    const fields = questionsFor(f, recorded.args, recorded.reprLen)
      .map((q): Question => last?.values[q.name] === undefined ? q : { ...q, value: last.values[q.name], hint: "your last value" });
    const values = Object.fromEntries(fields.map(q => [q.name, q.value]));
    // a call you edited is kept; one the fields made is made again, as the function may have changed
    const made = callFromAnswers(f, values), edited = last && last.call !== callFromAnswers(f, last.values);
    return { fields, call: edited ? last.call : made, edited: Boolean(edited) };
  }

  /** The call the fields make, and what is missing. */
  private async callText(file: string, name: string, values: Record<string, string>) {
    const f = await this.callable(file, name);
    const problem = questionsFor(f).map(q => answerProblem(q, values[q.name] ?? "")).find(Boolean);
    return { call: callFromAnswers(f, values), ...(problem ? { problem } : {}) };
  }

  /** Where a recorded function is, as the forms name it; null when it can't be called on its own. */
  private async functionOf(key: string) {
    const found = (await this.from.functions()).find(f => f.key === key);
    if (!found) return null;
    const text = await this.from.read(found.path).catch(() => "");
    const f = (await this.from.callables(found.path, text).catch(() => []))
      .find(f => recordedAs([found], found.path, f) || nameOf(f) === key.slice(key.indexOf(":") + 1));
    return f ? { file: found.path, name: nameOf(f) } : null;
  }
}
