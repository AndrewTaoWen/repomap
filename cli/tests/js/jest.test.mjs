// The Jest runner's parts, checked without Jest: the test ids, the transformer that wraps the project's own, and
// the environment that turns Jest's test events into the recorder's test starts and ends.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createRecordingTransformer, jestTestId, recordingEnvironment } from "../../src/repomap/_plugin/js/jest.mjs";
import { GLOBAL } from "../../src/repomap/_plugin/js/instrument.mjs";

const ROOT = { name: "ROOT_DESCRIBE_BLOCK", parent: undefined };

/** A jest-circus test object inside the given describe blocks (outermost first). */
function circusTest(name, blocks = [], errors = []) {
  let parent = ROOT;
  for (const block of blocks) parent = { name: block, parent };
  return { name, parent, errors };
}

/** A project folder with a package folder 'src/pkg' and a stand-in for ts-jest: a CommonJS transformer that
 *  returns the code it gets, with an identity source map, as { code, map }. */
function projectWithTransformer() {
  const project = mkdtempSync(path.join(tmpdir(), "repomap-jest-"));
  mkdirSync(path.join(project, "src", "pkg"), { recursive: true });
  const transformer = path.join(project, "fake-transformer.cjs");
  writeFileSync(transformer, `
    module.exports = {
      createTransformer(options) {
        return {
          process(sourceText, sourcePath) {
            const lines = sourceText.split("\\n").map(() => "AAAA").join(";");
            return { code: sourceText, map: { version: 3, sources: [sourcePath], names: [], mappings: lines } };
          },
        };
      },
    };`);
  return { project, transformer };
}

test("test ids are file::describe::name, relative to the project (decision D4)", () => {
  // the same ids Vitest tests get, so impact and refresh treat both runners alike
  assert.equal(jestTestId(circusTest("counts", ["Cart", "add"]), "/repo/tests/cart.test.ts", "/repo"),
               "tests/cart.test.ts::Cart::add::counts");
  assert.equal(jestTestId(circusTest("top level"), "/repo/tests/cart.test.ts", "/repo"),
               "tests/cart.test.ts::top level");
});

test("the transformer rewrites package files after the project's own transformer", () => {
  // the rewritten code reports calls under the .ts file's key, so it ran the original first and kept its map
  const { project, transformer } = projectWithTransformer();
  const file = path.join(project, "src", "pkg", "money.ts");
  const recording = createRecordingTransformer({ original: transformer, packageRoot: path.join(project, "src", "pkg") });

  const result = recording.process("function double(x) {\n  return x * 2;\n}\n", file, {});

  assert.match(result.code, /pkg\/money\.ts:double/);
  assert.ok(result.map);
});

test("the transformer leaves tests and installed packages as the project's transformer left them", () => {
  // only the package's own code is recorded
  const { project, transformer } = projectWithTransformer();
  const recording = createRecordingTransformer({ original: transformer, packageRoot: path.join(project, "src", "pkg") });

  const testFile = recording.process("function t() {}\n", path.join(project, "tests", "a.test.ts"), {});
  const installed = recording.process("function t() {}\n", path.join(project, "src", "pkg", "node_modules", "x.js"), {});

  assert.equal(testFile.code, "function t() {}\n");
  assert.equal(installed.code, "function t() {}\n");
});

test("the environment records each test from Jest's events and writes a piece when the file is done", async () => {
  // test_start begins the test, test_fn_start marks its body, test_done ends it with its outcome
  const pieces = mkdtempSync(path.join(tmpdir(), "repomap-pieces-"));
  Object.assign(process.env, { REPOMAP_PIECES: pieces, REPOMAP_PROJECT: "/repo", REPOMAP_ROOT: "/repo/src/pkg" });
  class Base {
    constructor() { this.global = {}; }
    async teardown() { this.tornDown = true; }
  }
  const Environment = recordingEnvironment(Base);
  const environment = new Environment({}, { testPath: "/repo/tests/a.test.ts" });
  assert.equal(environment.global[GLOBAL], environment.recorder);

  const passing = circusTest("adds", ["Math"]);
  const failing = circusTest("breaks", [], [new Error("no")]);
  for (const [name, test] of [["test_start", passing], ["test_fn_start", passing], ["test_fn_success", passing],
                              ["test_done", passing], ["test_start", failing], ["test_fn_start", failing],
                              ["test_fn_failure", failing], ["test_done", failing], ["run_finish", null]]) {
    await environment.handleTestEvent({ name, test }, {});
  }
  await environment.teardown();

  const [piece] = readdirSync(pieces);
  const written = JSON.parse(readFileSync(path.join(pieces, piece), "utf8"));
  assert.equal(written.tests["tests/a.test.ts::Math::adds"].outcome, "pass");
  assert.equal(written.tests["tests/a.test.ts::breaks"].outcome, "fail");
  assert.ok(environment.tornDown);
});
