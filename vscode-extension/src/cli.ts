// Runs the repomap CLI and reads its JSON. The extension keeps no server: each question is one short CLI run
// against the recording in .repomap/ (see 'repomap flow' in cli/README.md).
import { execFile } from "child_process";

/** One recorded test: [name, number of calls, whether recording stopped at the cap]. */
export type RecordedTest = [string, number, boolean];

/** One test's calls in order, as 'repomap flow run TEST --json' prints them. */
export interface RecordedRun {
  test: string;
  steps: number;
  truncated: boolean;
  repr_len?: number;
  call_seq: number | null;
  teardown_seq: number | null;
  rows: Array<{
    seq: number;
    depth: number;
    parent_seq: number | null;
    function: string;
    args: Record<string, { type: string; repr: string | null }> | null;
    ret: { type: string; repr: string | null } | null;
    raised: string | null;
    /** React rows: 'render' (info: render count, why, state, or skipped), 'effect', or 'step' (a test action) */
    kind?: "render" | "effect" | "step";
    info?: { render?: number; why?: string[]; skipped?: string; action?: string; target?: string; text?: string };
  }>;
}

/** A function some recorded test calls: where it is and the tests that call it, fewest calls first. */
export interface RecordedFunction {
  key: string;
  path: string;
  start: number;
  end: number;
  /** tests whose call order includes it, fewest calls first (the first 50 of them) */
  tests: string[];
  /** how many tests' call orders include it: more than tests.length when the list was cut
   *  (missing in output from repomap before 0.1.8) */
  called_in?: number;
  /** tests that ran any of its lines; more than tests.length when it runs past a test's call-order cap
   *  (missing in recordings made before this was added) */
  ran_by?: number;
}

/** The shape of child_process.execFile that runCli needs, so tests can pass a fake. */
export type Exec = (
  file: string,
  args: string[],
  options: { cwd: string; maxBuffer: number },
  done: (error: Error | null, stdout: string, stderr: string) => void,
) => void;

/** Splits the 'repomap.command' setting ("repomap", "python -m repomap", "/venv/bin/repomap") into a program and
 *  its first arguments. Quotes keep a path with spaces together. */
export function splitCommand(command: string): string[] {
  const parts = command.match(/"[^"]*"|'[^']*'|\S+/g) || [];
  const words = parts.map(part => part.replace(/^(["'])(.*)\1$/, "$2"));
  return words.length ? words : ["repomap"];
}

/** What 'repomap call SPEC --json' prints: the run's name in the Flow list and what the call gave back. */
export interface CallResult {
  name: string;
  steps: number;
  truncated: boolean;
  result: { returned?: { type: string; repr: string | null }; raised?: string };
}

/** What 'repomap callables FILE --json' prints: the file's language, the functions 'repomap call' can call on their
 *  own (see calls.ts, Callable), and every function's lines, [start, end, name], nested ones included. */
export interface CallablesAnswer {
  language: "python" | "javascript";
  file: string;
  callables: import("./calls").Callable[];
  functions: Array<[number, number, string]>;
}

/** The shape of child_process.execFile that runCallables needs: like Exec, but the text goes in on standard input. */
export type ExecWithInput = (
  file: string,
  args: string[],
  options: { cwd: string; maxBuffer: number },
  done: (error: Error | null, stdout: string, stderr: string) => void,
) => { stdin?: { end(text: string): void } | null } | void;

/** Runs 'repomap callables FILE --stdin --json' with the editor's text for the file, saved or not. */
export function runCallables(command: string, cwd: string, file: string, text: string,
                             exec: ExecWithInput = execFile as unknown as ExecWithInput): Promise<CallablesAnswer> {
  return new Promise((resolve, reject) => {
    const child = runRepomapWith(command, cwd, ["callables", file, "--stdin", "--json"], exec, resolve, reject);
    child?.stdin?.end(text);
  });
}

/** Runs 'repomap flow ACTION [TEST] --json' in the folder that holds .repomap and returns the parsed output. The
 *  error says what to do: install repomap, point the setting at it, or record the tests first. */
export function runFlow<T>(command: string, cwd: string, action: "tests" | "run" | "functions", test?: string,
                           exec: Exec = execFile as unknown as Exec): Promise<T> {
  return runRepomap<T>(command, cwd, ["flow", action, ...(test ? [test] : []), "--json"], exec);
}

/** Runs 'repomap call SPEC --json': traces one call with the values in SPEC ('path/to/file.py:func(1, "x")') and
 *  saves it as a run the Flow panel can show. */
export function runCall(command: string, cwd: string, spec: string, exec: Exec = execFile as unknown as Exec): Promise<CallResult> {
  return runRepomap<CallResult>(command, cwd, ["call", spec, "--json"], exec);
}

/** Runs 'repomap call --from TEST ... --json': re-runs a recorded test up to the nth call of a function, with the values
 *  in 'set' ('name=expression') instead of the test's, and saves what that call does as a run. */
export function runCallFrom(command: string, cwd: string, from: { test: string; key: string; nth: number; set: string[] },
                            exec: Exec = execFile as unknown as Exec): Promise<CallResult> {
  return runRepomap<CallResult>(command, cwd, ["call", `--from=${from.test}`, `--function=${from.key}`, `--nth=${from.nth}`,
    ...from.set.map(value => `--set=${value}`), "--json"], exec);
}

/** The most output a repomap command may print. SymPy's function list (25,000 functions) was 67 MB before repomap cut
 *  each function's test list, just over the 64 MB this used to be. */
export const OUTPUT_LIMIT = 512 * 1024 * 1024;

function runRepomap<T>(command: string, cwd: string, rest: string[], exec: Exec): Promise<T> {
  return new Promise((resolve, reject) => { runRepomapWith(command, cwd, rest, exec, resolve, reject); });
}

// runs the CLI and settles with its JSON, or with an error that says what to do
function runRepomapWith<T>(command: string, cwd: string, rest: string[], exec: Exec | ExecWithInput,
                           resolve: (value: T) => void, reject: (error: Error) => void) {
  const [program, ...first] = splitCommand(command);
  const args = [...first, ...rest];
  return (exec as ExecWithInput)(program, args, { cwd, maxBuffer: OUTPUT_LIMIT }, (error, stdout, stderr) => {
    if (error) {
      const missing = (error as NodeJS.ErrnoException).code === "ENOENT";
      reject(new Error(missing
        ? `Couldn't find '${program}'. Install repomap (pip install repomap-tests) or set 'repomap.command'.`
        : (stderr || error.message).trim()));
      return;
    }
    try {
      resolve(JSON.parse(stdout) as T);
    } catch {
      reject(new Error(`repomap printed something that isn't JSON: ${stdout.slice(0, 200)}`));
    }
  });
}
