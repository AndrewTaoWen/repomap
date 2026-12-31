import * as assert from "assert";
import { Exec, ExecWithInput, OUTPUT_LIMIT, runCall, runCallFrom, runCallables, runFlow, splitCommand } from "../src/cli";

// a fake execFile that records what was run and answers with the given output
function fakeExec(answer: { error?: Error & { code?: string }; stdout?: string; stderr?: string }, seen: string[][]): Exec {
  return (file, args, _options, done) => {
    seen.push([file, ...args]);
    done(answer.error || null, answer.stdout || "", answer.stderr || "");
  };
}

describe("splitCommand", () => {
  it("splits a command with arguments into a program and its first arguments", () => {
    assert.deepStrictEqual(splitCommand("python -m repomap"), ["python", "-m", "repomap"]);
  });
  it("keeps a quoted path with spaces together", () => {
    assert.deepStrictEqual(splitCommand('"/Users/me/my env/bin/repomap"'), ["/Users/me/my env/bin/repomap"]);
  });
  it("falls back to 'repomap' when the setting is empty", () => {
    assert.deepStrictEqual(splitCommand("  "), ["repomap"]);
  });
});

describe("runFlow", () => {
  it("runs 'repomap flow run TEST --json' in the recording's folder and returns the parsed run", async () => {
    const seen: string[][] = [];
    const run = await runFlow<{ steps: number }>("python -m repomap", "/repo", "run", "tests/test_app.py::test_add",
      fakeExec({ stdout: '{"steps": 34}' }, seen));
    assert.deepStrictEqual(seen, [["python", "-m", "repomap", "flow", "run", "tests/test_app.py::test_add", "--json"]]);
    assert.strictEqual(run.steps, 34);
  });
  it("says how to install or point at repomap when the program isn't found", async () => {
    const missing = Object.assign(new Error("spawn repomap ENOENT"), { code: "ENOENT" });
    await assert.rejects(runFlow("repomap", "/repo", "tests", undefined, fakeExec({ error: missing }, [])),
      /Couldn't find 'repomap'.*repomap\.command/);
  });
  it("passes on the CLI's own message when it fails, e.g. no recording yet", async () => {
    const failed = new Error("exit 1");
    await assert.rejects(runFlow("repomap", "/repo", "tests", undefined,
      fakeExec({ error: failed, stderr: "No code graph yet. Run 'repomap record', then 'repomap graph update'.\n" }, [])),
      /No code graph yet/);
  });
  it("explains output that isn't JSON instead of throwing a parse error", async () => {
    await assert.rejects(runFlow("repomap", "/repo", "tests", undefined, fakeExec({ stdout: "Traceback ..." }, [])),
      /isn't JSON: Traceback/);
  });
});

describe("runCall", () => {
  it("runs 'repomap call SPEC --json' and returns the run's name and result", async () => {
    const seen: string[][] = [];
    const call = await runCall("repomap", "/repo", "src/taskboard/forms.py:parse_due('x', date.today())",
      fakeExec({ stdout: '{"name": "call::taskboard.forms:parse_due(\'x\', date.today())", "steps": 1, "truncated": false, "result": {"raised": "FormError: x"}}' }, seen));
    assert.deepStrictEqual(seen, [["repomap", "call", "src/taskboard/forms.py:parse_due('x', date.today())", "--json"]]);
    assert.strictEqual(call.result.raised, "FormError: x");
  });
  it("passes on the CLI's message when the call can't be made", async () => {
    await assert.rejects(runCall("repomap", "/repo", "x.py:f(", fakeExec({ error: new Error("exit 1"), stderr: "repomap call: 'f(' is not a Python expression\n" }, [])),
      /is not a Python expression/);
  });
});

describe("runCallFrom", () => {
  it("names the test, the function, which call and each value, so that none can be read as an option", async () => {
    const seen: string[][] = [];
    const ok = fakeExec({ stdout: '{"name": "call::x", "steps": 1, "truncated": false, "result": {}}' }, seen);
    await runCallFrom("repomap", "/repo", { test: "tests/t.py::test_a[-1]", key: "a.py:f", nth: 2, set: ["x=-1", "y='a b'"] }, ok);
    assert.deepStrictEqual(seen, [["repomap", "call", "--from=tests/t.py::test_a[-1]", "--function=a.py:f", "--nth=2", "--set=x=-1", "--set=y='a b'", "--json"]]);
  });
});

describe("runCallables", () => {
  it("asks 'repomap callables FILE --stdin --json' and sends the editor's text on standard input", async () => {
    const seen: string[][] = [], sent: string[] = [];
    const exec: ExecWithInput = (file, args, _options, done) => {
      seen.push([file, ...args]);
      setImmediate(() => done(null, '{"language": "javascript", "file": "src/a.ts", "callables": [], "functions": []}', ""));
      return { stdin: { end: (text: string) => { sent.push(text); } } };
    };
    const answer = await runCallables("repomap", "/repo", "src/a.ts", "export function f() {}\n", exec);
    assert.deepStrictEqual(seen, [["repomap", "callables", "src/a.ts", "--stdin", "--json"]]);
    assert.deepStrictEqual(sent, ["export function f() {}\n"]);
    assert.strictEqual(answer.language, "javascript");
  });
});

describe("output limit", () => {
  it("takes a function list the size of SymPy's (67 MB before repomap cut it)", () => {
    assert.ok(OUTPUT_LIMIT > 67 * 1024 * 1024);
  });
});
