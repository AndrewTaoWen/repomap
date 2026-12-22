// Which files the extension works in, and the little it needs to know about each language. Everything else a
// language needs (which functions can be called, and the call to offer) comes from the CLI ('repomap callables'),
// so the language rules live in one place (docs/typescript-design.md, D11). Kept free of the vscode API so it can
// be tested on its own.
import type { Definition } from "./follow";

/** The editor languages the lenses and hovers work in. */
export const LANGUAGE_IDS = ["python", "typescript", "javascript", "typescriptreact", "javascriptreact"];

const JS_SUFFIXES = [".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"];

/** Whether a file is TypeScript or JavaScript source (not a type declaration). */
export const isJavaScriptFile = (file: string) => JS_SUFFIXES.some(suffix => file.endsWith(suffix)) && !file.endsWith(".d.ts");

/** Whether a file is source in a language repomap records: Python, TypeScript or JavaScript. */
export const isSourceFile = (file: string) => file.endsWith(".py") || isJavaScriptFile(file);

/** The glob for every source file, to list a project's files. */
export const SOURCE_GLOB = "**/*.{py,ts,tsx,mts,cts,js,jsx,mjs,cjs}";

/** Whether a file holds tests rather than the code they test: Python's test_*.py, *_test.py, conftest.py and tests/
 *  folders, and JavaScript's *.test.ts, *.spec.js and __tests__/ folders. */
export function isTestFile(file: string): boolean {
  return /(^|\/)(tests?\/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$)/.test(file) ||
    /(^|\/)__tests__\//.test(file) || /\.(test|spec)\.[cm]?[jt]sx?$/.test(file);
}

/** The language to show a file's values in, in a hover's code block. */
export const codeLanguageOf = (file: string) => isJavaScriptFile(file) ? "typescript" : "python";

/** Where a function is in a TypeScript/JavaScript file, from the lines 'repomap callables' gives for every function
 *  ([start, end, name], counting from 1): the one named 'qualname' nearest to the line 'near' (counting from 0). */
export function definitionFromSpans(spans: Array<[number, number, string]>, qualname: string, near = 0): Definition | undefined {
  const found = spans.filter(([, , name]) => name === qualname)
    .map(([start, end]): Definition => ({ start: start - 1, def: start - 1, end }));
  const distance = (definition: Definition) => Math.abs(definition.start - near);
  return found.sort((a, b) => distance(a) - distance(b))[0];
}
