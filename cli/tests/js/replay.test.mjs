// 'repomap call --from' inside the test process: the recorder swaps the arguments of one chosen call, records only
// what that call does, writes the result and stops the test (recorder.mjs, replayCall). The recorder reads
// REPOMAP_REPLAY when it loads, so each case runs in a Node process of its own.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const JS = path.resolve(HERE, "../../src/repomap/_plugin/js");

// a module with a sync function, an async one and a closure, rewritten and run by the child process
const SOURCE = `
export function scale(amount, factor) {
  return amount * factor;
}
export async function later(amount) {
  await null;
  return scale(amount, 2);
}
export function makeAdder(step) {
  return function add(value) { return value + step; };
}
`;

/** Rewrite SOURCE, run 'body' (JavaScript using its exports) as test 't' with REPOMAP_REPLAY set to 'replay', and
 *  return [what the recorder wrote for 'repomap call', how the test ended]. */
function replay(replaySpec, body) {
  const folder = mkdtempSync(path.join(tmpdir(), "repomap-replay-"));
  const packageRoot = path.join(folder, "pkg");
  const out = path.join(folder, "result.json");
  const script = path.join(folder, "run.mjs");
  writeFileSync(script, `
    import { writeFileSync } from "node:fs";
    import { instrument, GLOBAL } from ${JSON.stringify(pathToFileURL(path.join(JS, "instrument.mjs")).href)};
    import { Recorder } from ${JSON.stringify(pathToFileURL(path.join(JS, "recorder.mjs")).href)};
    const filename = ${JSON.stringify(path.join(packageRoot, "mod.js"))};
    const rewritten = instrument(${JSON.stringify(SOURCE)}, { filename, packageRoot: ${JSON.stringify(packageRoot)} });
    writeFileSync(${JSON.stringify(path.join(folder, "mod.mjs"))}, rewritten.code);
    const recorder = (globalThis[GLOBAL] = new Recorder("pkg"));
    const mod = await import("./mod.mjs");
    recorder.beginTest("t");
    recorder.markPhase("call");
    let ended = "finished";
    try {
      ${body}
    } catch (error) {
      ended = error.name;
    }
    console.log(ended);
  `);
  const env = { ...process.env, REPOMAP_REPLAY: JSON.stringify({ test: "t", phase: "test", set: {}, out, ...replaySpec }) };
  const ended = execFileSync(process.execPath, [script], { env, encoding: "utf8" }).trim();
  let written = null;
  try {
    written = JSON.parse(readFileSync(out, "utf8"));
  } catch {
    written = null;
  }
  return [written, ended];
}

test("the chosen call gets the new value, worked out from its own arguments", () => {
  const [result, ended] = replay({ key: "pkg/mod.js:scale", nth: 2, set: { factor: "factor * 10" } },
                                 "mod.scale(1, 3); mod.scale(2, 3); mod.scale(5, 3);");

  assert.deepEqual(result.returned, { type: "number", repr: "60" });
  assert.deepEqual(result.run.rows.map(row => [row[3], row[4].factor.repr]), [["pkg/mod.js:scale", "30"]]);
  assert.equal(ended, "ReplayStop");
});

test("an async call is replayed too: its result is what the promise settles to", () => {
  const [result, ended] = replay({ key: "pkg/mod.js:later", nth: 1, set: { amount: "amount + 1" } },
                                 "await mod.later(4);");

  assert.deepEqual(result.returned, { type: "number", repr: "10" });
  assert.deepEqual(result.run.rows.map(row => row[3]), ["pkg/mod.js:later", "pkg/mod.js:scale"]);
  assert.equal(ended, "ReplayStop");
});

test("a closure can be replayed, unlike in Python: it keeps the variables it closed over", () => {
  const [result] = replay({ key: "pkg/mod.js:makeAdder.add", nth: 1, set: { value: "100" } },
                          "mod.makeAdder(5)(1);");

  assert.deepEqual(result.returned, { type: "number", repr: "105" });
});

test("a name that isn't a parameter is refused, saying which ones there are", () => {
  const [result] = replay({ key: "pkg/mod.js:scale", nth: 1, set: { size: "2" } }, "mod.scale(1, 3);");

  assert.deepEqual(result, { refused: "size is not one of its parameters (amount, factor)" });
});

test("a test that never reaches the call writes nothing and runs to its end", () => {
  const [result, ended] = replay({ key: "pkg/mod.js:scale", nth: 3 }, "mod.scale(1, 3);");

  assert.equal(result, null);
  assert.equal(ended, "finished");
});
