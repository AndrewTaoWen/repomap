// Finding the recording (.repomap/graph.db) that goes with the file you're in, and the repomap CLI that goes with it,
// with no setup: the recording can sit in a subfolder of the open folder (a repo that keeps its Python project in
// cli/, say), and the CLI is often only installed in the project's virtualenv. Kept free of the vscode API so it can
// be tested on its own.
import * as fs from "fs";
import * as path from "path";

/** How many folders down from the open folder a recording is looked for. */
export const SEARCH_DEPTH = 4;

const SKIPPED = new Set(["node_modules", "site-packages", "__pycache__", "venv", "env", "build", "dist"]);
const VIRTUALENVS = [".venv", "venv", ".env", "env"];

function isSkipped(folder: string, name: string): boolean {
  return name.startsWith(".") || SKIPPED.has(name) || fs.existsSync(path.join(folder, name, "pyvenv.cfg"));
}

/** Folders under top (top included) that hold a recording, shallowest first. Hidden folders, virtualenvs and
 *  node_modules are not searched. */
export function findRecordings(top: string, depth: number = SEARCH_DEPTH): string[] {
  const found: string[] = [];
  let level = [top];
  for (let d = 0; d <= depth && level.length; d++) {
    const next: string[] = [];
    for (const folder of level) {
      if (fs.existsSync(path.join(folder, ".repomap", "graph.db"))) found.push(folder);
      let entries: fs.Dirent[] = [];
      try {
        entries = fs.readdirSync(folder, { withFileTypes: true });
      } catch {
        continue;  // unreadable: skip it
      }
      for (const entry of entries) {
        if (entry.isDirectory() && !isSkipped(folder, entry.name)) next.push(path.join(folder, entry.name));
      }
    }
    level = next.sort();
  }
  return found;
}

/** The recording for a file: the deepest recording folder that holds it, else (a file outside all of them, or no
 *  file) the shallowest recording. */
export function pickRecording(recordings: string[], file?: string): string | undefined {
  const holding = file ? recordings.filter(root => {
    const rel = path.relative(root, file);
    return rel && !rel.startsWith("..") && !path.isAbsolute(rel);
  }) : [];
  if (holding.length) return holding.reduce((a, b) => (b.length > a.length ? b : a));
  return recordings[0];
}

/** The repomap CLI to run for a recording. A 'repomap.command' setting other than the default wins. Otherwise the
 *  'repomap' in a virtualenv of the recording's folder, or of a folder above it up to top, so a CLI installed only
 *  in the project's venv works without setup; else plain 'repomap' from PATH. */
export function commandFor(setting: string, root: string, top?: string): string {
  if (setting && setting.trim() !== "repomap") return setting;
  const windows = process.platform === "win32";
  for (let folder = root; ; folder = path.dirname(folder)) {
    for (const venv of VIRTUALENVS) {
      const exe = windows ? path.join(folder, venv, "Scripts", "repomap.exe") : path.join(folder, venv, "bin", "repomap");
      if (fs.existsSync(exe)) return exe.includes(" ") ? `"${exe}"` : exe;
    }
    const stop = !top || path.relative(top, folder) === "" || path.dirname(folder) === folder ||
      path.relative(top, folder).startsWith("..");
    if (stop) break;
  }
  return "repomap";
}
