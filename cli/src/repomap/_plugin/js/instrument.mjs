// The rewriter (docs/typescript-design.md, D1 and D2). It takes a file as the test runner compiled it (JavaScript,
// with a source map back to the .ts file) and adds calls to the recorder:
//
//   function total(cart, region) { BODY }
//     becomes
//   function total(cart, region) { return __repomap.call("shopkit/checkout.ts:total", 6, ["cart", "region"],
//                                                         [cart, region], () => { BODY }); }
//
// and a '__repomap.line(file, line)' before each statement. Keys and lines are those of the original .ts file, found
// through the source map once, here, so the tests pay nothing extra for it. The body moves into an arrow function,
// which keeps 'this', 'arguments', 'super' and 'new.target' as they were. Async functions use 'callAsync' and an
// async arrow, so their row gets the value the promise settles to.
//
// Not rewritten: generator functions (an arrow can't 'yield'), files outside the package, and code with no source
// position (helpers the compiler adds).
import { transformSync } from "@babel/core";
import { TraceMap, originalPositionFor } from "@jridgewell/trace-mapping";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { qualifiedName } from "./naming.mjs";

/** The global the rewritten code reads; a setup file puts the recorder there. Without one, the code runs as is. */
export const GLOBAL = "__repomap";
const PREAMBLE = `var ${GLOBAL} = globalThis.${GLOBAL} || { line() {}, call(k, f, n, a, body) { return body(); }, ` +
  `callAsync(k, f, n, a, body) { return body(); } };\n`;

/** Rewrite one compiled file. 'filename' is the file the runner loaded, 'map' its source map back to the original
 *  (or null when the file is the original, as with plain JS), and 'packageRoot' the absolute path of the package
 *  folder ('/repo/src/shopkit'). Returns {code, map}, or null when the file isn't package code. */
export function instrument(code, { filename, map = null, packageRoot }) {
  const base = path.dirname(path.resolve(packageRoot));
  const root = path.resolve(packageRoot) + path.sep;
  const traced = map ? new TraceMap(map) : null;

  /** The original file (relative to the package's parent, as keys spell it) and line of a generated position, or
   *  null when it maps outside the package or nowhere. */
  const original = location => {
    if (!location) return null;
    let file = filename;
    let line = location.line;
    if (traced) {
      const found = originalPositionFor(traced, { line: location.line, column: location.column });
      if (!found.source || !found.line) return null;
      file = found.source.startsWith("file:") ? fileURLToPath(found.source) : path.resolve(path.dirname(filename), found.source);
      line = found.line;
    }
    const absolute = path.resolve(file);
    if (!absolute.startsWith(root)) return null;
    return { file: path.relative(base, absolute).split(path.sep).join("/"), line };
  };

  // a file is package code when it is in the package folder, or its source map points into it
  const inPackage = traced ? mapsIntoPackage(traced, filename, root) : path.resolve(filename).startsWith(root);
  if (!inPackage) return null;

  const result = transformSync(code, {
    filename, babelrc: false, configFile: false, sourceType: "unambiguous", sourceMaps: true,
    inputSourceMap: map || undefined, compact: false, retainLines: false,
    plugins: [api => recordingPlugin(api, original)],
  });
  return { code: PREAMBLE + result.code, map: shiftOneLine(result.map) };
}

/** Whether any of a source map's original files is inside the package. */
function mapsIntoPackage(traced, filename, root) {
  if (!traced) return false;
  return traced.resolvedSources.some(source => {
    if (!source) return false;
    const file = source.startsWith("file:") ? fileURLToPath(source) : path.resolve(path.dirname(filename), source);
    return file.startsWith(root);
  });
}

/** The preamble adds one line at the top; move every mapping down by one so stack traces still point right. */
function shiftOneLine(map) {
  if (!map) return map;
  return { ...map, mappings: ";" + map.mappings };
}

function recordingPlugin({ types: t }, original) {
  const recorder = () => t.identifier(GLOBAL);

  /** '__repomap.line("file", n);' for a statement, or null when it has no place in the package. */
  const lineStatement = node => {
    const where = original(node.loc?.start);
    if (!where) return null;
    return t.expressionStatement(t.callExpression(t.memberExpression(recorder(), t.identifier("line")),
      [t.stringLiteral(where.file), t.numericLiteral(where.line)]));
  };

  /** Put a line call before each statement of a list, once per original line. */
  const addLines = statements => {
    const out = [];
    let last = null;
    for (const statement of statements) {
      const marker = statement.type === "FunctionDeclaration" ? null : lineStatement(statement);
      const key = marker && `${marker.expression.arguments[0].value}:${marker.expression.arguments[1].value}`;
      if (marker && key !== last) out.push(marker);
      if (marker) last = key;
      out.push(statement);
    }
    return out;
  };

  return {
    name: "repomap-record",
    visitor: {
      Program: {
        exit(programPath) {
          programPath.node.body = addLines(programPath.node.body);
        },
      },
      BlockStatement: {
        exit(blockPath) {
          if (blockPath.node._repomapDone) return;
          blockPath.node._repomapDone = true;
          blockPath.node.body = addLines(blockPath.node.body);
        },
      },
      Function: {
        enter(functionPath) {
          const where = original(functionPath.node.loc?.start);
          if (!where) return;
          functionPath.setData("repomap:name", qualifiedName(functionPath, where.line));
          functionPath.setData("repomap:where", where);
        },
        exit(functionPath) {
          const node = functionPath.node;
          const where = functionPath.getData("repomap:where");
          if (!where || node.generator || node._repomapDone) return;
          node._repomapDone = true;

          const key = `${where.file}:${functionPath.getData("repomap:name")}`;
          const names = [];
          for (const param of node.params) {
            for (const name of Object.keys(t.getBindingIdentifiers(param))) names.push(name);
          }

          // the original body, now inside an arrow; an expression body gets its line call in front
          let inner;
          if (t.isBlockStatement(node.body)) {
            inner = node.body;
          } else {
            const marker = lineStatement(node.body);
            inner = marker ? t.sequenceExpression([marker.expression, node.body]) : node.body;
          }
          const arrow = t.arrowFunctionExpression([], inner, node.async);
          const call = t.callExpression(
            t.memberExpression(recorder(), t.identifier(node.async ? "callAsync" : "call")),
            [t.stringLiteral(key), t.numericLiteral(where.line), t.arrayExpression(names.map(n => t.stringLiteral(n))),
             t.arrayExpression(names.map(n => t.identifier(n))), arrow]);

          node.body = t.blockStatement([t.returnStatement(call)]);
        },
      },
    },
  };
}
