// Cython can build a .py file into a compiled extension that sits next to it ('_row_cy.cpython-313-x86_64-linux-gnu.so'
// beside '_row_cy.py', as in SQLAlchemy). Python imports the compiled copy, so no test runs the .py file's lines: its
// functions get no lens, and an edit to it changes nothing until the extension is rebuilt. The editor says so.
import * as fs from "fs";
import * as path from "path";

const COMPILED_SUFFIXES = [".so", ".pyd"];

/** The compiled extension built from this .py file, if one sits next to it. */
export function compiledTwin(pyFile: string): string | undefined {
  if (path.extname(pyFile) !== ".py") return undefined;
  const stem = path.basename(pyFile, ".py");
  let names: string[];
  try {
    names = fs.readdirSync(path.dirname(pyFile));
  } catch {
    return undefined;
  }
  return names.sort().find(name => COMPILED_SUFFIXES.includes(path.extname(name)) && name.split(".")[0] === stem);
}

/** The lens over the top of a compiled file. */
export function compiledLensTitle(twin: string): string {
  return `compiled: tests run ${twin}, not this file · rebuild after editing`;
}
