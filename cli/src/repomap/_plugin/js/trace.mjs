// 'repomap trace -- node script.ts': records a whole Node program as one run, the way 'repomap trace' records a
// Python script. Node loads a small file 'repomap trace' writes with '--import', after the project's own loader
// (tsx...), and that file calls recordProgram: package files are rewritten as they load (node-test.mjs), the whole
// program is one test, and when the process exits the recording and how the program ended are written down.
import { writeFileSync } from "node:fs";
import path from "node:path";
import { GLOBAL } from "./instrument.mjs";
import { registerLoadHook } from "./node-test.mjs";
import { Recorder } from "./recorder.mjs";

/** The one test id a traced program is recorded under. */
export const PROGRAM = "program";

/** Record this process as one program run. Reads REPOMAP_ROOT (the package), REPOMAP_OUT (where the recording
 *  goes) and REPOMAP_RESULT (where its exit code and any uncaught error go). */
export function recordProgram(env = process.env) {
  registerLoadHook(env.REPOMAP_ROOT);
  const recorder = (globalThis[GLOBAL] = new Recorder(path.basename(env.REPOMAP_ROOT ?? "")));
  recorder.beginTest(PROGRAM);
  recorder.markPhase("call");

  // an error nobody caught ends the program; note it before Node prints it and exits
  let raised = null;
  process.on("uncaughtExceptionMonitor", error => {
    raised = `${error?.name ?? "Error"}: ${error?.message ?? error}`.slice(0, 300);
  });

  process.on("exit", code => {
    recorder.endTest(code === 0 && !raised ? "pass" : "fail");
    recorder.shareOutsideLines();
    recorder.write(env.REPOMAP_OUT);
    writeFileSync(env.REPOMAP_RESULT, JSON.stringify(raised ? { exit: code, raised } : { exit: code }));
  });
  return recorder;
}
