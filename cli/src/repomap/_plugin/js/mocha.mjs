// The Mocha runner's parts (docs/typescript-design.md, D3). Mocha runs every test file in one process, so:
//
//   the load hook from node-test.mjs rewrites package files as Node loads them, after the project's loader (tsx...)
//   root hooks (a Mocha "root hook plugin") begin and end each test; Mocha tells them how each test ended
//   the recording is written once, when the run ends: there are no pieces to merge
//
// Lines that run outside any test are credited the way Python credits fixtures: what runs while the test files are
// imported, to every test (they all load those modules), and a file's 'before' hooks, to that file's tests.
import path from "node:path";
import { GLOBAL } from "./instrument.mjs";
import { Recorder } from "./recorder.mjs";

/** The test id of a Mocha test (decision D4): its file relative to the project, then its describe blocks and name.
 *  'test' is Mocha's test object. */
export function mochaTestId(test, projectRoot) {
  const file = test.file ?? "";
  const relative = file.startsWith(projectRoot + path.sep) ? file.slice(projectRoot.length + 1) : file;
  return [relative.split(path.sep).join("/"), ...test.titlePath()].join("::");
}

/** Mocha's root hooks for recording, with a recorder on the global object. Export the result as 'mochaHooks'. */
export function mochaRecordingHooks(env = process.env) {
  const recorder = (globalThis[GLOBAL] = new Recorder(path.basename(env.REPOMAP_ROOT ?? "")));
  const projectRoot = env.REPOMAP_PROJECT ?? "";
  let loadLines = null; // lines run while the test files were imported
  let file = null; // the test file whose tests are running
  let fileTests = []; // the ids of its tests so far
  let fileLines = new Set(); // lines its 'before' hooks ran

  // credit 'lines' to each of 'ids'
  const credit = (ids, lines) => {
    for (const id of ids) for (const line of lines) recorder.tests.get(id)?.lines.add(line);
  };

  return {
    beforeEach() {
      const test = this.currentTest;

      // a new test file: the lines since the last test ran for it (its 'before' hooks), or for the first one, for
      // importing every test file
      if (test.file !== file) {
        credit(fileTests, fileLines);
        if (loadLines === null) loadLines = new Set(recorder.outside);
        else fileLines = new Set(recorder.outside);
        recorder.outside = new Set();
        file = test.file;
        fileTests = [];
      }

      recorder.beginTest(mochaTestId(test, projectRoot));
      recorder.markPhase("call");
    },

    afterEach() {
      const test = this.currentTest;
      recorder.endTest(test.state === "failed" ? "fail" : "pass");
      fileTests.push(mochaTestId(test, projectRoot));
    },

    afterAll() {
      credit(fileTests, fileLines);
      credit([...recorder.tests.keys()], loadLines ?? []);
      recorder.write(env.REPOMAP_OUT);
    },
  };
}
