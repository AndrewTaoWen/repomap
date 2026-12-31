// What the editor shows above and on a recorded function: the CodeLens titles, and the hover with the values its
// first recorded call took and gave back. Kept free of the vscode API so it can be tested on its own.
import { codeLanguageOf } from "./languages";
import type { RecordedFunction, RecordedRun } from "./cli";

type Row = RecordedRun["rows"][number];
type Value = { type: string; repr: string | null } | null | undefined;

/** How many tests' call orders include the function: repomap lists only the first of them in 'tests'. */
export const calledIn = (f: RecordedFunction) => Math.max(f.called_in ?? 0, f.tests.length);

/** The lens over a function: how many recorded tests run it. */
export function testsLensTitle(f: RecordedFunction): string {
  const count = Math.max(f.ran_by ?? 0, calledIn(f));
  return `${count} test${count === 1 ? "" : "s"} run this`;
}

/** The lens's tooltip: which tests the pick list offers, when that is fewer than the tests that run it. */
export function testsLensTooltip(f: RecordedFunction): string {
  const count = Math.max(f.ran_by ?? 0, calledIn(f));
  const listed = f.tests.length < calledIn(f) ? ` The list offers the ${f.tests.length} with the fewest calls.` : "";
  if (count === calledIn(f)) return "Pick a test to follow through this function" + (listed ? `.${listed}` : "");
  return `Pick a test to follow through this function. ${calledIn(f)} of the ${count} kept this call in their call order; ` +
    `the others call it after the calls they keep (see 'repomap flow run TEST --steps N').${listed}`;
}

/** The function a recorded row belongs to: nested code (genexprs, lambdas) counts as the function holding it. */
export const unitOf = (key: string) => key.includes(".<locals>.") ? key.split(".<locals>.")[0] : key;

/** The first call of a function in a run, with its position among the run's calls (from 1). */
export function firstCall(run: RecordedRun, key: string): { row: Row; index: number } | undefined {
  const index = run.rows.findIndex(row => row.function === key);
  return index < 0 ? undefined : { row: run.rows[index], index: index + 1 };
}

// a value as the page shows it: its repr with '<module.Class object at 0x…>' shortened to '<Class>'
export const showValue = (v: Value) => !v ? "" : (v.repr === null || v.repr === undefined ? `<${v.type}>` : v.repr)
  .replace(/<([\w.]+\.)?(\w+) object at 0x[0-9a-f]+>/g, "<$2>");

const shortTest = (test: string) => test.split("::").slice(1).join("::") || test;
const fence = (text: string) => text.replace(/```/g, "`​``");

/** The hover on a function's 'def' line: its first recorded call in the shortest test that runs it, with every
 *  argument, what came back or what was raised, and a link that shows the call in the Flow panel. */
export function hoverMarkdown(f: RecordedFunction, run: RecordedRun, showCommand: string): string | undefined {
  const call = firstCall(run, f.key);
  if (!call) return undefined;
  const { row } = call;
  const name = f.key.slice(f.key.indexOf(":") + 1);
  const args = Object.entries(row.args || {}).filter(([arg]) => arg !== ".0")
    .map(([arg, v]) => `${arg} = ${showValue(v)}`);
  const result = row.raised ? `raised ${row.raised}` : `returned ${showValue(row.ret)}`;
  const link = `command:${showCommand}?${encodeURIComponent(JSON.stringify([f.key, run.test]))}`;
  const others = calledIn(f) - 1;
  return [
    `**${name}**, its first call in ${shortTest(run.test)}`,
    "",
    "```" + codeLanguageOf(f.path),
    fence([...(args.length ? args : ["(no arguments)"]), result].join("\n")),
    "```",
    "",
    `[Show in flow](${link})${others > 0 ? ` · ${others} other test${others === 1 ? "" : "s"} run this` : ""}`,
  ].join("\n");
}
