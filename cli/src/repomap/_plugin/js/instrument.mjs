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

/** The global the rewritten code reads; a setup file puts the recorder there. Without one, the code runs as is: the
 *  stand-in hands each function body its arguments, which the body takes as parameters again. */
export const GLOBAL = "__repomap";
const PREAMBLE = `var ${GLOBAL} = globalThis.${GLOBAL} || { line() {}, call(k, f, n, a, body) { return body(...a); }, ` +
  `callAsync(k, f, n, a, body) { return body(...a); } };\n`;

/** Whether a file is a test file, by the names repomap's Python side also skips (lang/javascript.py). */
export function isTestFile(filename) {
  const parts = filename.split(/[\\/]/);
  const name = parts[parts.length - 1];
  return name.includes(".test.") || name.includes(".spec.") || parts.includes("__tests__");
}

/** Rewrite one compiled file. 'filename' is the file the runner loaded, 'map' its source map back to the original
 *  (or null when the file is the original, as with plain JS), and 'packageRoot' the absolute path of the package
 *  folder ('/repo/src/shopkit'). Returns {code, map}, or null when the file isn't package code. */
export function instrument(code, { filename, map = null, packageRoot }) {
  // test files inside the package (src/x.test.ts, src/__tests__/) are the tests, not code they test
  if (isTestFile(filename)) return null;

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

/** Whether a statement only declares a function ('function f() {}', 'export function f() {}'): declaring it runs
 *  none of its code, so its first line must not count as run when the module loads. */
function isFunctionDeclaration(statement) {
  if (statement.type === "FunctionDeclaration") return true;
  return (statement.type === "ExportNamedDeclaration" || statement.type === "ExportDefaultDeclaration") &&
    statement.declaration?.type === "FunctionDeclaration";
}

// Statements compilers add next to the code they compile. esbuild: '__name(fn, "fn")' (keepNames),
// '__export(exports, {...})' and 'module.exports = __toCommonJS(...)'; tsc (ts-jest): 'exports.fn = fn;'. Their
// source maps point at the function or export they belong to, so a line call for them would claim a function's
// first line ran when the module loaded.
const BOOKKEEPING = new Set(["__name", "__export", "__toCommonJS"]);

/** Whether a statement is compiler bookkeeping, rather than code the project wrote. */
function isCompilerBookkeeping(statement) {
  if (statement.type !== "ExpressionStatement") return false;
  let expression = statement.expression;

  // 'exports.fn = fn': tsc exporting a declared function by name
  if (expression.type === "AssignmentExpression" && expression.right.type === "Identifier" &&
      expression.left.type === "MemberExpression" && expression.left.object.type === "Identifier" &&
      expression.left.object.name === "exports") {
    return true;
  }

  if (expression.type === "AssignmentExpression") expression = expression.right;
  return expression.type === "CallExpression" && expression.callee.type === "Identifier" &&
    BOOKKEEPING.has(expression.callee.name);
}

/** Whether a function is one of the getters a compiler writes when it turns ES exports into CommonJS: esbuild's
 *  '__export(exports, { Cart: () => Cart })' (as tsx does for required files), or tsc's and Babel's
 *  'Object.defineProperty(exports, "Cart", { enumerable: true, get: function () { return cart_1.Cart; } })' for a
 *  re-export (as ts-jest does). Its source map points at the export, so without this check reading an export would
 *  be recorded as a call. */
function isExportGetter(functionPath) {
  const property = functionPath.parentPath;
  const object = property?.parentPath;
  const call = object?.parentPath;
  if (!(property?.isObjectProperty() && property.node.value === functionPath.node && object.isObjectExpression() &&
        call?.isCallExpression())) {
    return false;
  }
  const { callee, arguments: args } = call.node;

  // esbuild: '__export(target, { name: () => name })'
  if (callee.type === "Identifier" && callee.name === "__export") return args[1] === object.node;

  // tsc and Babel CommonJS: 'Object.defineProperty(exports, "name", { enumerable: true, get: function () {...} })'
  return callee.type === "MemberExpression" && callee.object.type === "Identifier" && callee.object.name === "Object" &&
         callee.property.type === "Identifier" && callee.property.name === "defineProperty" &&
         args[0]?.type === "Identifier" && args[0].name === "exports" && args[2] === object.node;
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
      const marker = isFunctionDeclaration(statement) || isCompilerBookkeeping(statement)
        ? null : lineStatement(statement);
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
          if (isExportGetter(functionPath)) return;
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

          // the original body, now inside an arrow that takes the parameters again: the recorder passes it the
          // arguments, so 'repomap call --from' can hand it other values; an expression body gets its line call
          // in front
          let inner;
          if (t.isBlockStatement(node.body)) {
            inner = node.body;
          } else {
            const marker = lineStatement(node.body);
            inner = marker ? t.sequenceExpression([marker.expression, node.body]) : node.body;
          }
          const arrow = t.arrowFunctionExpression(names.map(n => t.identifier(n)), inner, node.async);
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
