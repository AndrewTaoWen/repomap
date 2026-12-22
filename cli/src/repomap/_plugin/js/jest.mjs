// The Jest runner's parts (docs/typescript-design.md, D1 to D4). Jest has no plugin hook like Vite's, so repomap
// adds two things through Jest's own config:
//
//   a transformer   wraps the project's own transformer (ts-jest, babel-jest...): the project's runs first, then
//                   the rewriter, with the source map of the compiled code back to the .ts file (D2)
//   an environment  wraps the project's test environment (node, jsdom...): it holds the recorder for one test file,
//                   puts it on the test's global object where the rewritten code finds it, and hears Jest's test
//                   events, which say when each test starts, when its body runs and how it ended
//
// plus a global setup and teardown that merge what each test file recorded, as Vitest's global setup does.
//
// Both run in Jest's worker processes, outside the sandbox the tests run in; only the recorder's global crosses.
import { randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { GLOBAL, instrument } from "./instrument.mjs";
import { installReactHook } from "./react.mjs";
import { recordUserActions } from "./testing-library.mjs";
import { Recorder, mergeOutputs } from "./recorder.mjs";

// the describe block Jest wraps every test file in; it isn't part of a test's name
const ROOT_DESCRIBE_BLOCK_NAME = "ROOT_DESCRIBE_BLOCK";

/** The test id a Jest test gets in the recording (decision D4): its file relative to the project, then each
 *  describe block, then its name, joined by '::'. 'test' is jest-circus's test object. */
export function jestTestId(test, testPath, projectRoot) {
  const names = [test.name];
  for (let block = test.parent; block && block.name !== ROOT_DESCRIBE_BLOCK_NAME; block = block.parent) {
    names.unshift(block.name);
  }
  const relative = testPath.startsWith(projectRoot + path.sep) ? testPath.slice(projectRoot.length + 1) : testPath;
  return [relative.split(path.sep).join("/"), ...names].join("::");
}

/** Split compiled code from the inline source map at its end, the way babel-jest and some others return it. */
function inlineMap(code) {
  const match = /\n\/\/# sourceMappingURL=data:application\/json;(?:charset=utf-8;)?base64,([A-Za-z0-9+/=]+)\s*$/.exec(code);
  if (!match) return { code, map: null };
  return { code: code.slice(0, match.index), map: JSON.parse(Buffer.from(match[1], "base64").toString("utf8")) };
}

/** The transformer a Jest config names: a module whose export is a transformer, or a factory that makes one. */
function loadTransformer(modulePath, options) {
  const loaded = createRequire(import.meta.url)(modulePath);
  const exported = loaded.default ?? loaded;
  return typeof exported.createTransformer === "function" ? exported.createTransformer(options) : exported;
}

/** A Jest transformer that runs 'original' (the project's own, with its options) and then the rewriter on files
 *  inside 'packageRoot'. Jest gives it { original, originalOptions, packageRoot } as its transformer config. */
export function createRecordingTransformer({ original, originalOptions = {}, packageRoot }) {
  const inner = loadTransformer(original, originalOptions);
  const root = path.resolve(packageRoot) + path.sep;

  // the original's result as { code, map }, whichever shape it returned
  const normalise = result => {
    if (typeof result === "string") return inlineMap(result);
    if (result.map) return { code: result.code, map: typeof result.map === "string" ? JSON.parse(result.map) : result.map };
    return inlineMap(result.code);
  };

  // rewrite the compiled code of package files; leave tests, setup files and installed packages as they are
  const rewrite = (compiled, sourcePath) => {
    if (!path.resolve(sourcePath).startsWith(root) || sourcePath.includes(`${path.sep}node_modules${path.sep}`)) {
      return compiled;
    }
    const { code, map } = normalise(compiled);
    const rewritten = instrument(code, { filename: sourcePath, map, packageRoot });
    return rewritten ? { code: rewritten.code, map: rewritten.map } : compiled;
  };

  const transformer = {
    canInstrument: false,
    process(sourceText, sourcePath, options) {
      return rewrite(inner.process(sourceText, sourcePath, options), sourcePath);
    },
  };
  if (inner.processAsync) {
    transformer.processAsync = async (sourceText, sourcePath, options) =>
      rewrite(await inner.processAsync(sourceText, sourcePath, options), sourcePath);
  }
  return transformer;
}

/** A Jest test environment class that records: 'Base' is the project's own environment class. Each test file gets
 *  one environment, so one recorder; when the file is done, the recorder writes a piece into REPOMAP_PIECES. */
export function recordingEnvironment(Base) {
  return class RepomapEnvironment extends Base {
    constructor(config, context) {
      super(config, context);
      this.testPath = context.testPath;
      this.recorder = new Recorder(path.basename(process.env.REPOMAP_ROOT ?? ""));
      this.global[GLOBAL] = this.recorder;
      this.failed = false;

      // React: each test file has its own global and loads its own react-dom, which reads this hook (react.mjs)
      installReactHook(this.recorder, this.global);

      // Testing Library: the setup file 'steps.cjs' loads the packages through Jest and hands them here
      // (testing-library.mjs), since the test's modules live in Jest's registry, not ours
      this.global.__repomapRecordUserActions = modules => recordUserActions(() => this.recorder, modules);
    }

    async handleTestEvent(event, state) {
      if (super.handleTestEvent) await super.handleTestEvent(event, state);
      const recorder = this.recorder;
      const projectRoot = process.env.REPOMAP_PROJECT ?? "";

      switch (event.name) {
        case "test_start": // before its beforeEach hooks: those are the test's setup
          recorder.beginTest(jestTestId(event.test, this.testPath, projectRoot));
          break;
        case "test_fn_start": // the test's own body
          recorder.markPhase("call");
          break;
        case "test_fn_success":
        case "test_fn_failure": // afterEach hooks from here on are the test's teardown
          recorder.markPhase("teardown");
          break;
        case "test_done":
          recorder.endTest(event.test.errors.length ? "fail" : "pass");
          break;
        case "test_skip":
        case "test_todo":
          break;
        case "run_finish": // beforeAll lines are shared by the file's tests
          recorder.shareOutsideLines();
          break;
      }
    }

    async teardown() {
      if (process.env.REPOMAP_PIECES) this.recorder.write(path.join(process.env.REPOMAP_PIECES, `${randomUUID()}.json`));
      await super.teardown();
    }
  };
}

/** Jest's global setup, before any test file: start with an empty pieces folder. */
export function jestGlobalSetup() {
  rmSync(process.env.REPOMAP_PIECES, { recursive: true, force: true });
  mkdirSync(process.env.REPOMAP_PIECES, { recursive: true });
}

/** Jest's global teardown, after every test file: merge what each one recorded into the file repomap reads. */
export function jestGlobalTeardown() {
  const pieces = process.env.REPOMAP_PIECES;
  const outputs = readdirSync(pieces).filter(name => name.endsWith(".json"))
    .map(name => JSON.parse(readFileSync(path.join(pieces, name), "utf8")));
  writeFileSync(process.env.REPOMAP_OUT, JSON.stringify(mergeOutputs(outputs)));
}
