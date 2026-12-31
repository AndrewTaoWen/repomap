// Vitest setup file added by 'repomap record': runs before each test file, in the process that runs it. It starts a
// recorder for the file, tells it when each test starts and ends, and writes what it saw when the file is done.
import { afterAll, afterEach, beforeEach } from "vitest";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { GLOBAL, installReactHook, Recorder, recordUserActionsFromProject, vitestTestId } from "./repomap-js.mjs";

const PACKAGE = process.env.REPOMAP_ROOT;
const PROJECT = process.env.REPOMAP_PROJECT;
const PIECES = process.env.REPOMAP_PIECES;

// one recorder per test file: the file's imports, which run before its tests, are recorded as lines outside any test
const recorder = (globalThis[GLOBAL] = new Recorder(path.basename(PACKAGE)));

// React reads its DevTools hook when react-dom loads, which is after this file: renders become rows (react.mjs)
installReactHook(recorder);

// clicks and typing through Testing Library become step rows (testing-library.mjs)
await recordUserActionsFromProject(() => globalThis[GLOBAL]);

beforeEach(context => {
  recorder.beginTest(vitestTestId(context.task, PROJECT));
  recorder.markPhase("call");
  context.onTestFailed(() => { recorder.failed = true; });
});

afterEach(() => {
  recorder.endTest(recorder.failed ? "fail" : "pass");
  recorder.failed = false;
});

afterAll(() => {
  recorder.shareOutsideLines();
  recorder.write(path.join(PIECES, `${randomUUID()}.json`));
});
