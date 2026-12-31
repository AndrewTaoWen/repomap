// The runner parts for tests that Node itself loads: node:test now, Mocha next (docs/typescript-design.md, D3).
// Neither runner has a plugin hook or a test environment, so repomap uses Node's own:
//
//   a module load hook   (module.registerHooks) rewrites package files as Node loads them. It runs after the
//                        project's loader (tsx...), so it sees JavaScript with a source map back to the .ts file
//   root test hooks      a beforeEach and afterEach added before the test files load tell the recorder when each
//                        test starts and ends; each test file's process writes a piece when it exits
//   a reporter           in the main process, hears which tests failed, then merges the pieces into one file
//
// The hook and the recorder are started by a small file 'repomap record' writes and Node loads with '--import'.
import { randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import module from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { GLOBAL, instrument } from "./instrument.mjs";
import { Recorder, mergeOutputs } from "./recorder.mjs";

// ---------- the module load hook ----------

/** Split compiled code from the inline source map at its end, as tsx and ts-node leave it. */
function inlineMap(code) {
  const match = /\n\/\/# sourceMappingURL=data:application\/json;(?:charset=utf-8;)?base64,([A-Za-z0-9+/=]+)\s*$/.exec(code);
  if (!match) return { code, map: null };
  return { code: code.slice(0, match.index), map: JSON.parse(Buffer.from(match[1], "base64").toString("utf8")) };
}

/** A function that rewrites a package file's compiled code (with any inline source map) for the recorder, or
 *  returns null for files outside the package at 'root' and code the rewriter leaves alone. */
function rewriterFor(root) {
  const packageRoot = path.resolve(root);
  return (source, filename) => {
    if (!filename.startsWith(packageRoot + path.sep) || filename.includes(`${path.sep}node_modules${path.sep}`)) {
      return null;
    }
    const { code, map } = inlineMap(source);
    const rewritten = instrument(code, { filename, map, packageRoot });
    if (!rewritten) return null;
    const inline = Buffer.from(JSON.stringify(rewritten.map)).toString("base64");
    return `${rewritten.code}\n//# sourceMappingURL=data:application/json;base64,${inline}`;
  };
}

/** A load hook for module.registerHooks: load the module the usual way (through the project's loader, such as
 *  tsx), then rewrite it if it is a file of the package at 'root'. */
export function loadHook(root) {
  const rewrite = rewriterFor(root);
  return (url, context, nextLoad) => {
    const loaded = nextLoad(url, context);
    if (!url.startsWith("file:") || loaded.source == null || !["module", "commonjs"].includes(loaded.format)) {
      return loaded;
    }
    const rewritten = rewrite(String(loaded.source), fileURLToPath(url));
    return rewritten ? { ...loaded, source: rewritten } : loaded;
  };
}

/** Rewrite package files in this process from now on, however they load:
 *
 *  - imports go through a load hook, which runs before hooks registered earlier (the project's loader, given first
 *    with '--import'), so it gets their output. Needs Node 22.15 or later.
 *  - require() can skip load hooks: tsx compiles a required .ts file in its own require handler (Mocha requires
 *    test files). Every CommonJS module still passes through Module.prototype._compile, so that is wrapped too. */
export function registerLoadHook(root) {
  if (typeof module.registerHooks !== "function") {
    throw new Error(`repomap needs Node 22.15 or later to record node:test or Mocha tests (this is ${process.version}).`);
  }
  module.registerHooks({ load: loadHook(root) });

  const rewrite = rewriterFor(root);
  const compile = module.Module.prototype._compile;
  module.Module.prototype._compile = function (content, filename, ...rest) {
    return compile.call(this, rewrite(String(content), filename) ?? content, filename, ...rest);
  };
}

// ---------- the recorder in each test file's process ----------

/** The test id of a node:test test (decision D4): its file relative to the project, then its describe blocks and
 *  name, which Node joins with ' > ' in 'fullName'. */
export function nodeTestId(filePath, fullName, projectRoot) {
  const relative = filePath.startsWith(projectRoot + path.sep) ? filePath.slice(projectRoot.length + 1) : filePath;
  return [relative.split(path.sep).join("/"), ...fullName.split(" > ")].join("::");
}

/** Start recording node:test tests in this process: a recorder on the global object, root hooks that begin and
 *  end each test, and a piece written when the process exits. 'testHooks' is node:test's { beforeEach, afterEach }.
 *  Outcomes come from the reporter: these hooks can't see whether a test passed. */
export function recordNodeTests(testHooks, env = process.env) {
  const recorder = (globalThis[GLOBAL] = new Recorder(path.basename(env.REPOMAP_ROOT ?? "")));

  testHooks.beforeEach(context => {
    recorder.beginTest(nodeTestId(context.filePath, context.fullName, env.REPOMAP_PROJECT ?? ""));
    recorder.markPhase("call");
  });
  testHooks.afterEach(() => {
    recorder.endTest("pass");
  });

  process.on("exit", () => {
    recorder.shareOutsideLines();
    mkdirSync(env.REPOMAP_PIECES, { recursive: true });
    recorder.write(path.join(env.REPOMAP_PIECES, `${randomUUID()}.json`));
  });
  return recorder;
}

// ---------- the reporter in the main process ----------

/** A node:test reporter: notes which tests failed and, when the run ends, merges the pieces into REPOMAP_OUT with
 *  those outcomes. It prints nothing; the run's own reporter does that. */
export async function* nodeTestReporter(source) {
  const env = process.env;
  const failed = new Set();
  const names = new Map(); // file -> the names of the tests and suites open at each nesting level

  for await (const event of source) {
    const data = event.data ?? {};
    if (!data.file) continue;
    const open = names.get(data.file) ?? [];
    names.set(data.file, open);
    if (event.type === "test:start") {
      open.length = data.nesting;
      open.push(data.name);
    } else if (event.type === "test:fail" && data.details?.type !== "suite") {
      const fullName = [...open.slice(0, data.nesting), data.name].join(" > ");
      failed.add(nodeTestId(data.file, fullName, env.REPOMAP_PROJECT ?? ""));
    }
  }

  // each run gets a new folder for its pieces, so every piece in it is from this run
  mkdirSync(env.REPOMAP_PIECES, { recursive: true });
  const pieces = readdirSync(env.REPOMAP_PIECES).filter(name => name.endsWith(".json"))
    .map(name => JSON.parse(readFileSync(path.join(env.REPOMAP_PIECES, name), "utf8")));
  const merged = mergeOutputs(pieces);
  for (const id of failed) if (merged.tests[id]) merged.tests[id].outcome = "fail";
  writeFileSync(env.REPOMAP_OUT, JSON.stringify(merged));
}
