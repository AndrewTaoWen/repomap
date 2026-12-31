// What to ask for to call a function: its recorded values, a test's calls, and one call's values. Kept free of the vscode
// API so it can be tested on its own.
import { Callable, Question, valueAsCode } from "./calls";
import type { RecordedFunction, RecordedRun } from "./cli";
import { functionAt } from "./follow";
import { firstCall, showValue } from "./values";

/** A question whose empty answer keeps the test's own value, shown as 'keep'. */
export type Kept = Question & { keep?: string };

export const nameOf = (f: Callable) => `${f.className ? f.className + "." : ""}${f.name}`;

/** The recorded function a callable in a file is, if a test ran it. Its lines may start at a decorator. */
export function recordedAs(functions: RecordedFunction[], file: string, f: Callable): RecordedFunction | undefined {
  const found = functionAt(functions, file, f.line + 1);
  return found?.key.endsWith(`:${nameOf(f)}`) ? found : undefined;
}

/** The recorded values of a function's first call, in the shortest test that calls it. */
export async function recordedValues(functions: RecordedFunction[], file: string, f: Callable,
                                     read: (test: string) => Promise<RecordedRun> | undefined) {
  const found = recordedAs(functions, file, f);
  const run = found?.tests.length ? await read(found.tests[0])?.catch(() => undefined) : undefined;
  const args = run && found && firstCall(run, found.key)?.row.args;
  return { args: args || {}, reprLen: run?.repr_len };
}

type Row = RecordedRun["rows"][number];
const clip = (text: string, most: number) => text.length > most ? `${text.slice(0, most - 1)}…` : text;
const argsOf = (row: Row) => Object.entries(row.args || {}).filter(([name]) => !["self", "cls", ".0"].includes(name));

/** The calls of a function in a test, to pick one from: its values, and what came back. */
export function callsOf(run: RecordedRun, key: string): Array<{ nth: number; label: string; description: string; row: Row }> {
  // a render React skipped (memo) has a row but ran nothing, so it isn't a call that can be made again
  return run.rows.filter(row => row.function === key && !row.info?.skipped).map((row, k) => ({
    nth: k + 1, row,
    label: `${k + 1}. (${argsOf(row).map(([name, value]) => `${name}=${clip(showValue(value), 40)}`).join(", ")})`,
    description: clip(row.raised ? `raised ${row.raised}` : `returned ${showValue(row.ret)}`, 60),
  }));
}

/** What to ask for, to make a recorded call again with other values: each argument, holding its recorded value when that
 *  can be typed. An empty answer keeps the test's own value. */
export function questionsFrom(row: Row, reprLen?: number, language: Callable["language"] = "python"): Kept[] {
  return argsOf(row).map(([name, value]) => {
    const code = valueAsCode(value, reprLen, language);
    return { name, value: code ?? "", default: "", keep: clip(showValue(value), 60) || "its value",
      hint: code === undefined ? "the test's own value can't be typed, but can be kept" : "the test's value" };
  });
}
