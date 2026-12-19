import * as assert from "assert";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { commandFor, findRecordings, pickRecording } from "../src/recordings";

/** A folder tree from a list of relative paths: a path ending in '/' is a folder, anything else an empty file. */
function tree(paths: string[]): string {
  const top = fs.mkdtempSync(path.join(os.tmpdir(), "repomap-recordings-"));
  for (const rel of paths) {
    const at = path.join(top, rel);
    if (rel.endsWith("/")) fs.mkdirSync(at, { recursive: true });
    else { fs.mkdirSync(path.dirname(at), { recursive: true }); fs.writeFileSync(at, ""); }
  }
  return top;
}

describe("findRecordings", () => {
  it("finds a recording in a subfolder: the repomap repo recorded in cli/ and opened at its root", () => {
    const top = tree(["cli/.repomap/graph.db", "cli/src/repomap/__init__.py", "vscode-extension/src/"]);
    assert.deepStrictEqual(findRecordings(top), [path.join(top, "cli")]);
  });
  it("lists the top folder first, then deeper ones", () => {
    const top = tree([".repomap/graph.db", "a/b/c/.repomap/graph.db"]);
    assert.deepStrictEqual(findRecordings(top), [top, path.join(top, "a/b/c")]);
  });
  it("skips hidden folders, virtualenvs and node_modules", () => {
    const top = tree([".git/x/.repomap/graph.db", "node_modules/p/.repomap/graph.db", "myenv/pyvenv.cfg",
      "myenv/lib/.repomap/graph.db"]);
    assert.deepStrictEqual(findRecordings(top), []);
  });
  it("stops a few folders down", () => {
    const top = tree(["a/b/c/d/e/.repomap/graph.db"]);
    assert.deepStrictEqual(findRecordings(top), []);
  });
});

describe("pickRecording", () => {
  const top = path.join(path.sep, "work", "repo");
  const cli = path.join(top, "cli"), app = path.join(top, "apps", "web");
  it("picks the recording around the file", () => {
    assert.strictEqual(pickRecording([top, cli, app], path.join(cli, "src", "repomap", "cli.py")), cli);
    assert.strictEqual(pickRecording([top, cli, app], path.join(app, "views.py")), app);
  });
  it("falls back to the first recording for a file outside all of them, or no file", () => {
    assert.strictEqual(pickRecording([cli, app], path.join(top, "README.md")), cli);
    assert.strictEqual(pickRecording([cli, app]), cli);
    assert.strictEqual(pickRecording([]), undefined);
  });
  it("doesn't take a folder whose name only starts the same", () => {
    assert.strictEqual(pickRecording([cli, path.join(top, "cli2")], path.join(top, "cli2", "x.py")), path.join(top, "cli2"));
  });
});

describe("commandFor", () => {
  const bin = process.platform === "win32" ? path.join("Scripts", "repomap.exe") : path.join("bin", "repomap");
  it("uses the repomap in a virtualenv above the recording, up to the open folder", () => {
    const top = tree([`venv/${bin}`, "cli/.repomap/graph.db"]);
    assert.strictEqual(commandFor("repomap", path.join(top, "cli"), top), path.join(top, "venv", bin));
  });
  it("prefers the recording folder's own .venv", () => {
    const top = tree([`venv/${bin}`, `cli/.venv/${bin}`]);
    assert.strictEqual(commandFor("repomap", path.join(top, "cli"), top), path.join(top, "cli", ".venv", bin));
  });
  it("doesn't look above the open folder", () => {
    const outer = tree([`venv/${bin}`, "project/cli/"]);
    const top = path.join(outer, "project");
    assert.strictEqual(commandFor("repomap", path.join(top, "cli"), top), "repomap");
  });
  it("keeps a command you set", () => {
    const top = tree([`venv/${bin}`]);
    assert.strictEqual(commandFor("python -m repomap", top, top), "python -m repomap");
  });
});
