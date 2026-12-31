// The TypeScript source reader (docs/typescript-design.md, D9): the dots and arrows it reads from a package's files,
// and that its keys are the ones the rewriter records, so read and recorded arrows line up in the graph.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { extractStatic, readSources } from "../../src/repomap/_plugin/js/static.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOPKIT = path.resolve(HERE, "..", "..", "examples", "shopkit-ts", "src", "shopkit");

const SHAPES = `export class Shape {
  area(): number { return 0; }
}
export class Square extends Shape {
  constructor(public side: number) { super(); }
  area(): number { return this.side * this.side; }
}
`;

const USE = `import { Square } from "./shapes";
export const total = (items: Square[]) => items.map((item) => item.area()).reduce((a, b) => a + b, 0);
export function build(side: number) {
  function helper() { return new Square(side); }
  const square = helper();
  square.area();
  return total([square]);
}
`;

/** Write the files to a fresh 'pkg' folder and return its path. */
function packageOf(files) {
  const root = path.join(mkdtempSync(path.join(tmpdir(), "repomap-static-")), "pkg");
  mkdirSync(root);
  for (const [name, text] of Object.entries(files)) writeFileSync(path.join(root, name), text);
  return root;
}

/** The arrows of one kind, as 'from -> to' strings. */
function arrowsOf(read, kind) {
  return read.arrows.filter((arrow) => arrow[2] === kind).map(([from, to]) => `${from} -> ${to}`);
}

test("functions, methods and classes get D6 keys, with their parents", () => {
  // methods are 'Class.method', an arrow function takes its variable's name, a nested function is 'outer.inner'
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "use.ts": USE }));
  const parents = Object.fromEntries(read.dots.map((dot) => [dot.key, dot.parent]));

  assert.equal(parents["pkg/shapes.ts:Square.area"], "pkg/shapes.ts:Square");
  assert.equal(parents["pkg/shapes.ts:Square.constructor"], "pkg/shapes.ts:Square");
  assert.equal(parents["pkg/use.ts:total"], "pkg/use.ts");
  assert.equal(parents["pkg/use.ts:build.helper"], "pkg/use.ts:build");
  assert.equal(parents["pkg/use.ts:total.<anonymous:2>"], "pkg/use.ts:total");
  assert.deepEqual(read.errors, []);
});

test("two nameless callbacks on one line are one dot", () => {
  // they share the key '<anonymous:LINE>', and the graph has one row per key
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "use.ts": USE }));
  const keys = read.dots.map((dot) => dot.key);
  assert.equal(keys.filter((key) => key === "pkg/use.ts:total.<anonymous:2>").length, 1);
});

test("a method call points at the method of the object's type, not at every method with that name", () => {
  // 'square.area()' is Square.area because 'square' is a Square; Shape.area has the same name but isn't called
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "use.ts": USE }));
  const calls = arrowsOf(read, "calls");

  assert.ok(calls.includes("pkg/use.ts:build -> pkg/shapes.ts:Square.area"));
  assert.ok(!calls.includes("pkg/use.ts:build -> pkg/shapes.ts:Shape.area"));
  assert.ok(calls.includes("pkg/use.ts:build -> pkg/use.ts:build.helper"));
  assert.ok(calls.includes("pkg/use.ts:build -> pkg/use.ts:total"));
  assert.ok(calls.includes("pkg/use.ts:build.helper -> pkg/shapes.ts:Square.constructor"));
});

test("imports and subclasses are arrows too", () => {
  // the graph shows which modules a module loads and which class a class extends
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "use.ts": USE }));
  assert.deepEqual(arrowsOf(read, "imports"), ["pkg/use.ts -> pkg/shapes.ts"]);
  assert.deepEqual(arrowsOf(read, "inherits"), ["pkg/shapes.ts:Square -> pkg/shapes.ts:Shape"]);
});

test("'only' limits the dots and arrows to the files asked for", () => {
  // after an edit, 'repomap graph update' re-reads just the changed files
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "use.ts": USE }), ["pkg/shapes.ts"]);
  assert.ok(read.dots.every((dot) => dot.key.startsWith("pkg/shapes.ts")));
  assert.ok(read.arrows.every(([from]) => from.startsWith("pkg/shapes.ts")));
});

test("tests and type declarations are not package source", () => {
  // test files are not code under test, and .d.ts files have no code to run
  const read = extractStatic(packageOf({ "shapes.ts": SHAPES, "shapes.test.ts": "export function t() {}",
                                         "types.d.ts": "export declare function f(): void;" }));
  const modules = read.dots.filter((dot) => dot.kind === "module").map((dot) => dot.key);
  assert.deepEqual(modules, ["pkg/shapes.ts"]);
});

test("on shopkit-ts every function key is one the rewriter can record", () => {
  // the example's hand map (expected.json) names the functions its tests call; each must be a dot the reader found
  const read = extractStatic(SHOPKIT);
  const keys = new Set(read.dots.map((dot) => dot.key));
  for (const key of ["shopkit/cart.ts:Cart.add", "shopkit/money.ts:roundCents", "shopkit/checkout.ts:total",
                     "shopkit/export.ts:toCsv", "shopkit/checkout.ts:receipt.<anonymous:15>"]) {
    assert.ok(keys.has(key), key);
  }
  assert.deepEqual(read.errors, []);
});

test("readSources gives each text's functions, outer ones first, with the graph's names", () => {
  // impact turns a changed line into the function around it with these spans
  const read = readSources({ "use.ts": USE });
  assert.deepEqual(read["use.ts"].functions, [
    [2, 2, "total"], [2, 2, "total.<anonymous:2>"], [2, 2, "total.<anonymous:2>"],
    [3, 8, "build"], [4, 4, "build.helper"],
  ]);
  assert.equal(read["use.ts"].error, null);
});

test("readSources reports the first syntax error with its line", () => {
  // refresh stops on a file that doesn't parse rather than record a broken run
  const read = readSources({ "bad.ts": "export const a = 1;\nexport const b = ;\nexport const c = 3;\n" });
  assert.equal(read["bad.ts"].error[0], 2);
});

test("readSources parses JSX only in .tsx and .jsx files", () => {
  // '<T>(x)' is a type cast in .ts and an element in .tsx, so the extension decides
  const read = readSources({ "view.tsx": "export const View = () => <div>hi</div>;\n" });
  assert.equal(read["view.tsx"].error, null);
  assert.deepEqual(read["view.tsx"].functions, [[1, 1, "View"]]);
});

test("React hook callbacks and memo components get the same names as in the rewriter", () => {
  // impact maps a changed line to a function by these names, so they must match what a recording calls
  const read = readSources({ "page.tsx": [
    "export function Page() {",                         // 1
    "  useEffect(() => save());",                       // 2
    "  React.useEffect(() => load());",                 // 3
    "  const total = useMemo(() => 2, []);",            // 4
    "  return <p>{total}</p>;",                         // 5
    "}",                                                // 6
    "export const Row = memo(forwardRef((props, ref) => <li ref={ref} />));", // 7
  ].join("\n") });
  assert.deepEqual(read["page.tsx"].functions.map(([, , name]) => name),
                   ["Page", "Page.useEffect:2", "Page.useEffect:3", "Page.useMemo", "Row"]);
});

test("a component's JSX tags are 'renders' arrows, through memo and inside callbacks", () => {
  // a change to Badge must point impact at the components (and so the tests) that render it, even though React,
  // not the parent, calls it at run time
  const read = extractStatic(packageOf({
    "Badge.tsx": "export function Badge({ label }: { label: string }) { return <b>{label}</b>; }\n",
    "Row.tsx": "import { memo } from 'react';\nimport { Badge } from './Badge';\n" +
               "export const Row = memo(function Row({ name }: { name: string }) { return <li><Badge label={name} /></li>; });\n",
    "Page.tsx": "import { Row } from './Row';\nimport { Badge } from './Badge';\n" +
                "export function Page({ names }: { names: string[] }) {\n" +
                "  return <ul><Badge label=\"all\"></Badge>{names.map(name => <Row key={name} name={name} />)}</ul>;\n}\n",
  }));
  assert.deepEqual(arrowsOf(read, "renders").sort(), [
    "pkg/Page.tsx:Page -> pkg/Badge.tsx:Badge",
    "pkg/Page.tsx:Page -> pkg/Row.tsx:Row",
    "pkg/Row.tsx:Row -> pkg/Badge.tsx:Badge",
  ]);
});
