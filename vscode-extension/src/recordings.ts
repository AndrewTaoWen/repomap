// Finding the recording (.repomap/graph.db) that goes with the file you're in, and the repomap CLI that goes with it,
// with no setup: the recording can sit in a subfolder of the open folder (a repo that keeps its Python project in
// cli/, say), and the CLI is often only installed in the project's virtualenv. Kept free of the vscode API so it can
// be tested on its own.
import * as fs from "fs";
import * as path from "path";

/** How many folders down from the open folder a recording is looked for. */
export const SEARCH_DEPTH = 4;

// Folder names never searched, and the virtualenv folder names a project's own 'repomap' is looked for in.
const SKIPPED = new Set(["node_modules", "site-packages", "__pycache__", "venv", "env", "build", "dist"]);
const VIRTUALENVS = [".venv", "venv", ".env", "env"];

/** Hidden folders, virtualenvs (any folder with a pyvenv.cfg), builds and node_modules hold no recording of ours. */
function isSkipped(parent: string, name: string): boolean {
  return name.startsWith(".") || SKIPPED.has(name) || fs.existsSync(path.join(parent, name, "pyvenv.cfg"));
}

/** Folders under top (top included) that hold a recording, shallowest first. Hidden folders, virtualenvs and
 *  node_modules are not searched. */
export function findRecordings(top: string, depth: number = SEARCH_DEPTH): string[] {
  const found: string[] = [];

  // Walk one level at a time, so shallower recordings come first in the list.
  let currentLevel = [top];
  for (let level = 0; level <= depth && currentLevel.length; level++) {
    const nextLevel: string[] = [];

    for (const folder of currentLevel) {
      if (fs.existsSync(path.join(folder, ".repomap", "graph.db"))) found.push(folder);

      let entries: fs.Dirent[] = [];
      try {
        entries = fs.readdirSync(folder, { withFileTypes: true });
      } catch {
        continue;  // a folder we can't read: skip it
      }

      for (const entry of entries) {
        if (entry.isDirectory() && !isSkipped(folder, entry.name)) nextLevel.push(path.join(folder, entry.name));
      }
    }

    currentLevel = nextLevel.sort();
  }

  return found;
}

/** The recording for a file: the deepest recording folder that holds it, else (a file outside all of them, or no
 *  file) the shallowest recording. */
export function pickRecording(recordings: string[], file?: string): string | undefined {
  // The recordings whose folder holds the file. 'path.relative' is '..'-free only for a folder above the file, so
  // 'cli2/x.py' isn't taken as inside 'cli'.
  const holding = file ? recordings.filter(root => {
    const relative = path.relative(root, file);
    return relative && !relative.startsWith("..") && !path.isAbsolute(relative);
  }) : [];

  // The deepest of them is the closest: a recording in cli/ wins over one at the repo's root for cli/src/x.py.
  if (holding.length) return holding.reduce((closest, root) => (root.length > closest.length ? root : closest));

  return recordings[0];
}

/** The repomap CLI to run for a recording. A 'repomap.command' setting other than the default wins. Otherwise the
 *  'repomap' in a virtualenv of the recording's folder, or of a folder above it up to top, so a CLI installed only
 *  in the project's venv works without setup; else plain 'repomap' from PATH. */
export function commandFor(setting: string, root: string, top?: string): string {
  if (setting && setting.trim() !== "repomap") return setting;

  const windows = process.platform === "win32";

  // From the recording's folder up to the open folder: the first virtualenv with repomap in it wins.
  for (let folder = root; ; folder = path.dirname(folder)) {
    for (const venv of VIRTUALENVS) {
      const executable = windows ? path.join(folder, venv, "Scripts", "repomap.exe") : path.join(folder, venv, "bin", "repomap");
      // Quoted when the path has a space, so 'splitCommand' keeps it in one piece.
      if (fs.existsSync(executable)) return executable.includes(" ") ? `"${executable}"` : executable;
    }

    // Stop at the open folder (never look above it), or at the top of the disk.
    const atOpenFolder = !top || path.relative(top, folder) === "" || path.relative(top, folder).startsWith("..");
    const atDiskTop = path.dirname(folder) === folder;
    if (atOpenFolder || atDiskTop) break;
  }

  return "repomap";
}
