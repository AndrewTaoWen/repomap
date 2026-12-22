import * as assert from "assert";
import * as path from "path";
import { Exec } from "../src/cli";
import { Refresher, isProjectFile, runRefresh, RefreshStatus, WAIT_MS } from "../src/refresh";

// a clock moved by hand, and refresh runs that finish when told to
function setup() {
  let next = 1;
  const waiting = new Map<number, { action: () => void; ms: number }>();
  const finish: Array<(error?: Error) => void> = [];
  const states: string[] = [];
  const refresher = new Refresher(
    () => new Promise<void>((resolve, reject) => finish.push(error => error ? reject(error) : resolve())),
    (status: RefreshStatus) => states.push(status.state),
    { set: (action, ms) => { waiting.set(next, { action, ms }); return next++; }, clear: t => { waiting.delete(t as number); }, now: () => 5 });
  const elapse = () => { const all = [...waiting.values()]; waiting.clear(); all.forEach(t => t.action()); };
  const settle = () => new Promise<void>(resolve => setImmediate(resolve));
  return { refresher, finish, states, waiting, elapse, settle };
}

describe("Refresher", () => {
  it("does nothing on a save until it is switched on", () => {
    const { refresher, waiting } = setup();
    refresher.saved();
    assert.strictEqual(waiting.size, 0);
  });
  it("makes one run out of several quick saves, after the last of them", async () => {
    const t = setup();
    t.refresher.setOn(true);
    t.refresher.saved(); t.refresher.saved(); t.refresher.saved();
    assert.deepStrictEqual([...t.waiting.values()].map(w => w.ms), [WAIT_MS]);
    t.elapse();
    assert.strictEqual(t.finish.length, 1);
    t.finish[0](); await t.settle();
    assert.deepStrictEqual(t.states, ["idle", "waiting", "waiting", "waiting", "running", "idle"]);
  });
  it("queues exactly one more run for saves made during a run, and never runs two at once", async () => {
    const t = setup();
    t.refresher.setOn(true);
    t.refresher.saved(); t.elapse();
    t.refresher.saved(); t.refresher.saved(); t.elapse();
    assert.strictEqual(t.finish.length, 1);
    t.finish[0](); await t.settle();
    t.elapse();
    assert.strictEqual(t.finish.length, 2);
    t.finish[1](); await t.settle(); t.elapse();
    assert.strictEqual(t.finish.length, 2);
  });
  it("reports what went wrong, and the next save tries again", async () => {
    const t = setup();
    t.refresher.setOn(true);
    t.refresher.saved(); t.elapse();
    t.finish[0](new Error("Not refreshed: a.py:3 is not valid Python")); await t.settle();
    assert.deepStrictEqual(t.refresher.status, { state: "failed", message: "Not refreshed: a.py:3 is not valid Python", at: 5 });
    t.refresher.saved(); t.elapse(); t.finish[1](); await t.settle();
    assert.strictEqual(t.refresher.status.state, "idle");
  });
  it("drops a waiting or queued run when switched off", async () => {
    const t = setup();
    t.refresher.setOn(true);
    t.refresher.saved(); t.refresher.setOn(false); t.elapse();
    assert.strictEqual(t.finish.length, 0);
    t.refresher.setOn(true); t.refresher.saved(); t.elapse(); t.refresher.saved(); t.refresher.setOn(false);
    t.finish[0](); await t.settle(); t.elapse();
    assert.strictEqual(t.finish.length, 1);
    assert.strictEqual(t.refresher.status.state, "off");
  });
});

describe("isProjectFile", () => {
  const root = path.join(path.sep, "work", "game"), at = (...p: string[]) => isProjectFile(root, path.join(root, ...p));
  it("takes the project's Python files, code and tests", () => {
    assert.ok(at("src", "game", "rules.py") && at("tests", "test_rules.py"));
  });
  it("takes TypeScript and JavaScript files too, but not installed packages or type declarations", () => {
    assert.ok(at("src", "shop", "cart.ts") && at("src", "app.js"));
    assert.ok(!at("node_modules", "x", "index.js") && !at("src", "types.d.ts"));
  });
  it("leaves out other files, virtualenvs, hidden folders and files outside the project", () => {
    assert.ok(!at("README.md") && !at(".venv", "lib", "x.py") && !at("venv", "x.py") && !at(".repomap", "x.py"));
    assert.ok(!isProjectFile(root, path.join(path.sep, "work", "other", "x.py")));
  });
});

describe("runRefresh", () => {
  const fake = (seen: string[][], failOn?: string): Exec => (file, args, _options, done) => {
    seen.push([file, ...args]);
    if (args.includes(failOn as string)) done(new Error("exit 1"), "", "Not refreshed: broken\n"); else done(null, "", "");
  };
  it("runs refresh, then graph update", async () => {
    const seen: string[][] = [];
    await runRefresh("python -m repomap", "/repo", fake(seen));
    assert.deepStrictEqual(seen, [["python", "-m", "repomap", "refresh"], ["python", "-m", "repomap", "graph", "update"]]);
  });
  it("stops at the first failure and passes on what repomap said", async () => {
    const seen: string[][] = [];
    await assert.rejects(runRefresh("repomap", "/repo", fake(seen, "refresh")), /^Error: Not refreshed: broken$/);
    assert.strictEqual(seen.length, 1);
  });
});
