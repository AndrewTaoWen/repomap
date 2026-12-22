// The Vitest adapter's plugin: rewrites the project's code as Vitest loads it. It runs after Vitest's own transforms
// ('enforce: post'), so it sees JavaScript with a source map back to the .ts file (decision D2). Everything else the
// runner needs is in vitest-setup.mjs (test start and end) and vitest-global.mjs (merging what each file recorded).
import { instrument } from "./instrument.mjs";

/** A Vite plugin that rewrites files inside 'packageRoot' (an absolute path) to report to the recorder. */
export function repomapPlugin(packageRoot) {
  return {
    name: "repomap-record",
    enforce: "post",
    transform(code, id) {
      const filename = id.split("?")[0];
      if (filename.includes("/node_modules/") || !filename.startsWith(packageRoot)) return null;
      const result = instrument(code, { filename, map: this.getCombinedSourcemap(), packageRoot });
      return result && { code: result.code, map: result.map };
    },
  };
}

/** The test id a Vitest test gets in the recording (decision D4): its file relative to the project, then each
 *  describe block, then its name, joined by '::'. */
export function vitestTestId(task, projectRoot) {
  const names = [task.name];
  for (let suite = task.suite; suite && suite.type === "suite" && suite.name && suite !== task.file; suite = suite.suite) {
    names.unshift(suite.name);
  }
  const filepath = task.file?.filepath ?? "";
  const relative = filepath.startsWith(projectRoot + "/") ? filepath.slice(projectRoot.length + 1) : filepath;
  return [relative, ...names].join("::");
}
