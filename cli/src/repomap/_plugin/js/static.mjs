// The source reader for JS/TS (docs/typescript-design.md, D9): reads the package's files with TypeScript's compiler
// API and lists its dots (modules, classes, functions) and arrows (calls, imports, subclasses), in the same JSON
// shape as the Python reader (repomap/static.py). It is the graph's fallback layer: the calls the tests were seen
// making stay the source of truth, and these arrows fill in code no test runs.
//
// Calls are resolved with TypeScript's type checker, so 'cart.add(...)' points at Cart.add because 'cart' is a Cart,
// not because some function is called 'add'. The checker runs without the standard library ('noLib'): repomap only
// needs to resolve the package's own functions, and leaving it out keeps the reader fast.
// TypeScript 6 is bundled in (repomap-reader.mjs), so the reader works the same whatever TypeScript, if any, the
// project uses.
//
// Function keys follow D6 and match the rewriter's (naming.mjs) exactly, so source-read and recorded arrows line up.
import ts from "typescript";
import { readdirSync, statSync } from "node:fs";
import path from "node:path";
import { isHookName, WRAPPERS } from "./naming.mjs";

const SOURCE = /\.(ts|tsx|mts|cts|js|jsx|mjs|cjs)$/;
const NOT_SOURCE_FOLDERS = new Set(["node_modules", "dist", "build", "coverage", "__tests__", ".repomap"]);
const MODULE_LEVEL = "<module>";

/** Whether a file is package source: JS/TS, not a type declaration, not a test. Same rule as lang/javascript.py. */
export function isSource(file) {
  const name = path.basename(file);
  return SOURCE.test(name) && !name.endsWith(".d.ts") && !name.includes(".test.") && !name.includes(".spec.");
}

/** Every source file under a folder, sorted. */
export function sourceFiles(folder) {
  const found = [];
  for (const entry of readdirSync(folder).sort()) {
    const full = path.join(folder, entry);
    if (statSync(full).isDirectory()) {
      if (!NOT_SOURCE_FOLDERS.has(entry)) found.push(...sourceFiles(full));
    } else if (isSource(full)) {
      found.push(full);
    }
  }
  return found;
}

/** Dots and arrows for the package at 'packageRoot'; with 'only', just for those files (relative keys such as
 *  'shopkit/cart.ts'), though calls into the rest of the package still resolve. */
export function extractStatic(packageRoot, only = null) {
  const root = path.resolve(packageRoot);
  const base = path.dirname(root);
  const files = sourceFiles(root);
  const program = ts.createProgram(files, {
    allowJs: true, noLib: true, noEmit: true, skipLibCheck: true, target: ts.ScriptTarget.ESNext,
    module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.Preserve,
    types: [],
  });
  const checker = program.getTypeChecker();
  const relative = file => path.relative(base, file).split(path.sep).join("/");
  const inPackage = file => path.resolve(file).startsWith(root + path.sep);

  const dots = [];
  const listed = new Set();  // keys already in 'dots'
  const arrows = new Set();
  const errors = [];
  const keys = new Map(); // declaration node -> its key, filled as files are walked and on demand

  /** The key of a function or class declaration anywhere in the package. */
  const keyOf = node => {
    if (!keys.has(node)) keys.set(node, `${relative(node.getSourceFile().fileName)}:${qualifiedName(node)}`);
    return keys.get(node);
  };

  for (const sourceFile of program.getSourceFiles()) {
    const file = sourceFile.fileName;
    if (!inPackage(file)) continue;
    const rel = relative(file);
    if (only && !only.includes(rel)) continue;
    if (sourceFile.parseDiagnostics?.length) {
      const first = sourceFile.parseDiagnostics[0];
      const { line } = sourceFile.getLineAndCharacterOfPosition(first.start ?? 0);
      errors.push(`${rel}:${line + 1}: ${ts.flattenDiagnosticMessageText(first.messageText, " ")}`);
    }

    const lines = sourceFile.getLineAndCharacterOfPosition(sourceFile.end).line + 1;
    dots.push({ key: rel, kind: "module", parent: null, start: 1, end: lines });
    dots.push({ key: `${rel}:${MODULE_LEVEL}`, kind: "module_level", parent: rel, start: 1, end: 1 });

    const lineOf = position => sourceFile.getLineAndCharacterOfPosition(position).line + 1;

    const visit = (node, owner, parent) => {
      let nextOwner = owner;
      let nextParent = parent;

      if (isFunctionLike(node) || ts.isClassLike(node)) {
        const key = keyOf(node);

        // two nameless callbacks on one line share a key (D6); the first one stands for both
        if (!listed.has(key)) {
          listed.add(key);
          dots.push({ key, kind: ts.isClassLike(node) ? "class" : "function", parent,
                      start: lineOf(node.getStart(sourceFile)), end: lineOf(node.end) });
        }
        nextParent = key;
        if (isFunctionLike(node)) nextOwner = key;

        // a subclass points at its base class, when the base is in the package
        if (ts.isClassLike(node)) {
          for (const clause of node.heritageClauses ?? []) {
            if (clause.token !== ts.SyntaxKind.ExtendsKeyword) continue;
            for (const type of clause.types) {
              const target = declarationOf(checker, type.expression);
              if (target && ts.isClassLike(target) && inPackage(target.getSourceFile().fileName)) {
                arrows.add([key, keyOf(target), "inherits"]);
              }
            }
          }
        }
      }

      // imports: module -> module, inside the package
      if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
        const target = checker.getSymbolAtLocation(node.moduleSpecifier)?.valueDeclaration;
        if (target && ts.isSourceFile(target) && inPackage(target.fileName)) {
          arrows.add([rel, relative(target.fileName), "imports"]);
        }
      }

      // calls and 'new', resolved by the checker to a declaration in the package
      if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
        const target = callTarget(checker, node);
        if (target && inPackage(target.getSourceFile().fileName)) arrows.add([owner, keyOf(target), "calls"]);
      }

      // React: '<LineItem item={item} />' inside a component is a 'renders' arrow to LineItem
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        const target = componentTarget(checker, node.tagName);
        // a tag inside a nameless callback ('items.map(item => <LineItem />)') is rendered by the component around it
        const renderer = owner?.replace(/(\.<anonymous:\d+>)+$/, "");
        if (target && renderer && inPackage(target.getSourceFile().fileName)) {
          arrows.add([renderer, keyOf(target), "renders"]);
        }
      }

      ts.forEachChild(node, child => visit(child, nextOwner, nextParent));
    };
    ts.forEachChild(sourceFile, child => visit(child, `${rel}:${MODULE_LEVEL}`, rel));
  }

  const sorted = [...new Set([...arrows].map(arrow => JSON.stringify(arrow)))].map(text => JSON.parse(text)).sort();
  return { dots, arrows: sorted, unresolved: [], errors };
}

// ---------- what a call points at ----------

/** Each source text's functions and first syntax error, without a program: what 'impact' and 'refresh' need to
 *  turn a changed line into the function around it. 'sources' maps a file name (only its extension matters) to its
 *  text; the answer maps the same names to { functions: [[start, end, name], ...], error: [line, message] or null }.
 *  Names match the graph's keys ('Cart.add', 'outer.<anonymous:8>'), and outer functions come before inner ones. */
export function readSources(sources) {
  const read = {};
  for (const [fileName, text] of Object.entries(sources)) {
    const sourceFile = ts.createSourceFile(fileName, text, ts.ScriptTarget.ESNext, true, scriptKindOf(fileName));
    const lineOf = position => sourceFile.getLineAndCharacterOfPosition(position).line + 1;

    // every function, in source order: a parent always starts before the functions inside it
    const functions = [];
    const visit = node => {
      if (isFunctionLike(node)) functions.push([lineOf(node.getStart(sourceFile)), lineOf(node.end), qualifiedName(node)]);
      ts.forEachChild(node, visit);
    };
    visit(sourceFile);

    // the first syntax error, as Python's 'compile' reports one
    const first = sourceFile.parseDiagnostics?.[0];
    const error = first ? [lineOf(first.start ?? 0), ts.flattenDiagnosticMessageText(first.messageText, " ")] : null;
    read[fileName] = { functions, error, callables: callablesIn(sourceFile) };
  }
  return read;
}

// ---------- what 'repomap call' can call (decision D11: the editor asks the CLI) ----------

/** The functions in a file that can be called on their own, with the call to offer for each: top-level functions
 *  and stored arrows, and the constructors, methods and static methods of top-level classes. Each is
 *  {name, className?, line (0-based), start, end (1-based), args: [{name, default?, kind}], receiver, params,
 *  template}. 'receiver' is "this" for a method called on an instance, else "". Private and '#' members, getters and
 *  setters are left out. */
function callablesIn(sourceFile) {
  const found = [];
  const lineOf = position => sourceFile.getLineAndCharacterOfPosition(position).line;
  const add = (node, name, fields) => {
    const args = node.parameters.filter(param => !(ts.isIdentifier(param.name) && param.name.text === "this"))
      .map((param, index) => parameterOf(param, index, sourceFile));
    const params = args.map(arg => (arg.kind === "rest" ? `...${arg.name}` : arg.name));
    const start = lineOf(node.getStart(sourceFile));
    found.push({ name, ...fields, line: start, start: start + 1, end: lineOf(node.end) + 1, args, params });
  };

  for (const statement of sourceFile.statements) {
    if (ts.isFunctionDeclaration(statement) && statement.body && statement.name) {
      add(statement, statement.name.text, { receiver: "" });
    } else if (ts.isVariableStatement(statement)) {
      for (const declaration of statement.declarationList.declarations) {
        let value = declaration.initializer && unwrap(declaration.initializer);
        // 'const Row = memo((props) => ...)': the component inside
        while (value && ts.isCallExpression(value) && WRAPPERS.has(calleeName(value.expression)) && value.arguments[0]) {
          value = unwrap(value.arguments[0]);
        }
        if (ts.isIdentifier(declaration.name) && value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value))) {
          add(value, declaration.name.text, { receiver: "" });
        }
      }
    } else if (ts.isClassDeclaration(statement) && statement.name) {
      const owner = statement.name.text;
      const constructor = statement.members.find(member => ts.isConstructorDeclaration(member) && member.body);
      const made = constructor ? found.length : -1;
      if (constructor) add(constructor, "constructor", { className: owner, receiver: "" });
      const construct = `new ${owner}(${made >= 0 ? found[made].params.join(", ") : ""})`;
      for (const member of statement.members) {
        if (!ts.isMethodDeclaration(member) || !member.body || ts.isPrivateIdentifier(member.name)) continue;
        const modifiers = ts.getModifiers?.(member) ?? member.modifiers ?? [];
        if (modifiers.some(modifier => modifier.kind === ts.SyntaxKind.PrivateKeyword ||
                                       modifier.kind === ts.SyntaxKind.ProtectedKeyword)) continue;
        const name = propertyName(member.name);
        if (!name) continue;
        const isStatic = modifiers.some(modifier => modifier.kind === ts.SyntaxKind.StaticKeyword);
        add(member, name, { className: owner, receiver: isStatic ? "" : "this", construct });
      }
    }
  }

  // React components in .tsx and .jsx files are rendered with props rather than called: '<Row item={item} />'
  if (/\.[tj]sx$/.test(sourceFile.fileName)) {
    for (const callable of found) asComponent(callable, sourceFile);
  }

  for (const callable of found) {
    if (callable.component) continue;
    const args = callable.params.join(", ");
    if (callable.name === "constructor") callable.template = `new ${callable.className}(${args})`;
    else if (callable.receiver === "this") callable.template = `${callable.construct}.${callable.name}(${args})`;
    else callable.template = `${callable.className ? callable.className + "." : ""}${callable.name}(${args})`;
    delete callable.construct;
  }
  return found;
}

/** Make a callable a component when it looks like one: a capitalised top-level function whose one parameter is its
 *  props, destructured ('{ item, onRemove }') or not ('props'). Its args become the props by name, and its template
 *  the JSX that renders it. */
function asComponent(callable, sourceFile) {
  if (callable.className || !/^[A-Z]/.test(callable.name) || callable.args.length > 1) return;
  const node = findFunctionAt(sourceFile, callable.line);
  const param = node?.parameters?.[0];
  if (param && !ts.isObjectBindingPattern(param.name) && !ts.isIdentifier(param.name)) return;

  const props = param && ts.isObjectBindingPattern(param.name)
    ? param.name.elements.filter(element => !element.dotDotDotToken).map(element => {
        const name = element.propertyName ? propertyName(element.propertyName) : element.name.getText(sourceFile);
        const prop = { name, kind: "prop" };
        if (element.initializer) prop.default = element.initializer.getText(sourceFile);
        return prop;
      })
    : [];
  callable.component = true;
  callable.args = props;
  callable.params = props.map(prop => prop.name);
  callable.template = `<${callable.name}${props.map(prop => ` ${prop.name}={${prop.name}}`).join("")} />`;
}

/** The function that starts on a 0-based line: a declaration, or the function stored in a variable. */
function findFunctionAt(sourceFile, line) {
  let found = null;
  const visit = node => {
    if (found) return;
    if (isFunctionLike(node) && sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line === line) {
      found = node;
      return;
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return found;
}

/** A parameter as the caller sees it: its name ('arg1' for a destructured one), its default as written ('1',
 *  'undefined' for an optional one), and whether it gathers the rest of the arguments. */
function parameterOf(param, index, sourceFile) {
  const name = ts.isIdentifier(param.name) ? param.name.text : `arg${index + 1}`;
  const kind = param.dotDotDotToken ? "rest" : "any";
  if (param.initializer) return { name, default: param.initializer.getText(sourceFile), kind };
  if (param.questionToken) return { name, default: "undefined", kind };
  return { name, kind };
}

/** How TypeScript should parse a file, from its extension: JSX is only allowed in .tsx and .jsx files. */
function scriptKindOf(fileName) {
  if (/\.tsx$/.test(fileName)) return ts.ScriptKind.TSX;
  if (/\.jsx$/.test(fileName)) return ts.ScriptKind.JSX;
  if (/\.[mc]?js$/.test(fileName)) return ts.ScriptKind.JS;
  return ts.ScriptKind.TS;
}

function isFunctionLike(node) {
  return ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) || ts.isArrowFunction(node) ||
    ts.isMethodDeclaration(node) || ts.isConstructorDeclaration(node) || ts.isGetAccessorDeclaration(node) ||
    ts.isSetAccessorDeclaration(node);
}

/** The declaration an expression's symbol stands for, following imports and re-exports. */
function declarationOf(checker, expression) {
  let symbol = checker.getSymbolAtLocation(ts.isPropertyAccessExpression(expression) ? expression.name : expression);
  if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
  return symbol?.valueDeclaration ?? symbol?.declarations?.[0] ?? null;
}

/** The function a call runs: a function, a method, a stored arrow, or for 'new' the class's constructor (the class
 *  itself when it declares none). */
function callTarget(checker, call) {
  let declaration = declarationOf(checker, call.expression);
  if (!declaration) return null;
  if (ts.isVariableDeclaration(declaration) || ts.isPropertyDeclaration(declaration) ||
      ts.isPropertyAssignment(declaration)) {
    declaration = declaration.initializer && unwrap(declaration.initializer);
  }
  if (!declaration) return null;
  if (ts.isClassLike(declaration)) {
    if (!ts.isNewExpression(call)) return null;
    return declaration.members.find(member => ts.isConstructorDeclaration(member) && member.body) ?? declaration;
  }
  return isFunctionLike(declaration) && declaration.body ? declaration : null;
}

/** The component a JSX tag names: a function or class component, also through 'memo(...)' and 'forwardRef(...)'.
 *  Lower-case tags ('div') are HTML elements, not components. */
function componentTarget(checker, tagName) {
  const name = ts.isPropertyAccessExpression(tagName) ? tagName.name.text : ts.isIdentifier(tagName) ? tagName.text : "";
  if (!/^[A-Z]/.test(name)) return null;
  let declaration = declarationOf(checker, tagName);
  if (declaration && ts.isVariableDeclaration(declaration)) declaration = declaration.initializer && unwrap(declaration.initializer);

  // 'memo(forwardRef(function Row() {...}))': the component is the innermost function
  while (declaration && ts.isCallExpression(declaration) && WRAPPERS.has(calleeName(declaration.expression)) &&
         declaration.arguments[0]) {
    declaration = unwrap(declaration.arguments[0]);
  }
  if (!declaration) return null;
  if (ts.isClassLike(declaration)) return declaration;
  return isFunctionLike(declaration) && declaration.body ? declaration : null;
}

/** An expression without the parentheses and type-only wrappers the compiler removes: '(x => x) as F' is the arrow. */
function unwrap(node) {
  while (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isSatisfiesExpression(node) ||
         ts.isTypeAssertionExpression(node) || ts.isNonNullExpression(node)) {
    node = node.expression;
  }
  return node;
}

/** The node a wrapped expression sits in, skipping the wrappers 'unwrap' skips. */
function outerParent(node) {
  let parent = node.parent;
  while (parent && (ts.isParenthesizedExpression(parent) || ts.isAsExpression(parent) ||
         ts.isSatisfiesExpression(parent) || ts.isTypeAssertionExpression(parent) || ts.isNonNullExpression(parent))) {
    node = parent;
    parent = parent.parent;
  }
  return [parent, node];
}

// ---------- names (D6), kept in step with naming.mjs ----------

function propertyName(name) {
  if (!name) return null;
  if (ts.isIdentifier(name) || ts.isPrivateIdentifier(name)) return name.text;
  if (ts.isStringLiteral(name) || ts.isNumericLiteral(name)) return name.text;
  return null;
}

function hasDefaultModifier(node) {
  return (ts.getModifiers?.(node) ?? node.modifiers ?? []).some(modifier => modifier.kind === ts.SyntaxKind.DefaultKeyword);
}

/** The name a function's or class's own syntax gives it, or null for a nameless one. */
function ownName(node) {
  if (ts.isConstructorDeclaration(node)) return "constructor";
  if ((ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) || ts.isClassLike(node)) && node.name) {
    return node.name.text;
  }
  if (ts.isMethodDeclaration(node) || ts.isGetAccessorDeclaration(node) || ts.isSetAccessorDeclaration(node)) {
    return propertyName(node.name);
  }
  if ((ts.isFunctionDeclaration(node) || ts.isClassDeclaration(node)) && hasDefaultModifier(node)) return "default";

  const [parent, self] = outerParent(node);
  if (!parent) return null;
  if (ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name) && parent.initializer === self) {
    return parent.name.text;
  }
  if ((ts.isPropertyAssignment(parent) || ts.isPropertyDeclaration(parent)) && parent.initializer === self) {
    return propertyName(parent.name);
  }
  if (ts.isBinaryExpression(parent) && parent.operatorToken.kind === ts.SyntaxKind.EqualsToken && parent.right === self) {
    if (ts.isIdentifier(parent.left)) return parent.left.text;
    if (ts.isPropertyAccessExpression(parent.left)) return parent.left.name.text;
  }
  if (ts.isExportAssignment(parent)) return "default";

  // React: a hook's callback is named after the hook, and a component wrapped in memo or forwardRef after its variable
  if (ts.isCallExpression(parent) && parent.arguments[0] === self) {
    const callee = calleeName(parent.expression);
    if (isHookName(callee)) return hookCallbackName(node, parent, callee);
    if (WRAPPERS.has(callee)) return wrappedComponentName(parent);
  }
  return null;
}

/** 'useEffect' for 'useEffect', 'React.useEffect' and the like. */
function calleeName(expression) {
  if (ts.isIdentifier(expression)) return expression.text;
  if (ts.isPropertyAccessExpression(expression)) return expression.name.text;
  return null;
}

/** 'useEffect', or 'useEffect:14' when the function around it calls the same hook with a callback more than once. */
function hookCallbackName(node, call, hook) {
  let around = call.parent;
  while (around && !isFunctionLike(around)) around = around.parent;
  if (!around) return hook;

  let callbacks = 0;
  const visit = child => {
    if (isFunctionLike(child)) return;  // hooks are only called at a component's top level
    if (ts.isCallExpression(child) && calleeName(child.expression) === hook && child.arguments[0] &&
        (ts.isArrowFunction(child.arguments[0]) || ts.isFunctionExpression(child.arguments[0]))) {
      callbacks += 1;
    }
    ts.forEachChild(child, visit);
  };
  ts.forEachChild(around.body ?? around, visit);
  if (callbacks < 2) return hook;

  const sourceFile = node.getSourceFile();
  return `${hook}:${sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1}`;
}

/** The variable a 'memo(...)' or 'forwardRef(...)' call is stored in, looking through 'memo(forwardRef(...))'. */
function wrappedComponentName(call) {
  let [holder, self] = outerParent(call);
  while (holder && ts.isCallExpression(holder) && holder.arguments[0] === self && WRAPPERS.has(calleeName(holder.expression))) {
    [holder, self] = outerParent(holder);
  }
  if (holder && ts.isVariableDeclaration(holder) && ts.isIdentifier(holder.name)) return holder.name.text;
  if (holder && ts.isExportAssignment(holder)) return "default";
  return null;
}

/** The class a method or class field belongs to: its name, the variable it is stored in, or '<class>'. */
function className(classNode) {
  if (classNode.name) return classNode.name.text;
  const [holder] = outerParent(classNode);
  if (holder && ts.isVariableDeclaration(holder) && ts.isIdentifier(holder.name)) return holder.name.text;
  return "<class>";
}

function isMember(node) {
  if (ts.isMethodDeclaration(node) || ts.isConstructorDeclaration(node) || ts.isGetAccessorDeclaration(node) ||
      ts.isSetAccessorDeclaration(node)) {
    return ts.isClassLike(node.parent);
  }
  const [parent] = outerParent(node);
  return Boolean(parent && ts.isPropertyDeclaration(parent) && ts.isClassLike(parent.parent));
}

/** 'Cart.add', 'outer.inner', 'outer.<anonymous:8>': the names of the functions around a node, then its own. */
export function qualifiedName(node) {
  const sourceFile = node.getSourceFile();
  const line = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1;
  const parts = [ownName(node) ?? `<anonymous:${line}>`];

  if (isMember(node)) {
    const [parent] = outerParent(node);
    const classNode = ts.isClassLike(node.parent) ? node.parent : parent.parent;
    parts.unshift(className(classNode));
  }

  // the nearest function around it gives the rest of the name ('outer.inner'); classes add theirs only through
  // their methods, as in the rewriter
  for (let around = node.parent; around; around = around.parent) {
    if (isFunctionLike(around)) {
      parts.unshift(qualifiedName(around));
      break;
    }
  }
  return parts.join(".");
}
