// Copies the Flow view's shared files from the repomap package into media/, so the panel draws exactly what the
// browser page draws. media/flow.js, media/flow.css and media/d3.min.js are generated: edit them in
// cli/src/repomap/static/ instead. LICENSE is copied from the repository root.
const fs = require("fs");
const path = require("path");

const from = path.join(__dirname, "..", "..", "cli", "src", "repomap", "static");
const to = path.join(__dirname, "..", "media");
for (const name of ["flow.js", "flow.css", "d3.min.js", "d3-LICENSE.txt"]) {
  fs.copyFileSync(path.join(from, name), path.join(to, name));
}
// vsce packages the repository's LICENSE from the extension folder, so copy it in too.
fs.copyFileSync(path.join(__dirname, "..", "..", "LICENSE"), path.join(__dirname, "..", "LICENSE"));
console.log(`copied the Flow view from ${path.relative(process.cwd(), from)} to ${path.relative(process.cwd(), to)}`);
