// How a JS function is named in a recording and in graph.db (docs/typescript-design.md, D6): "file:Name.name", the
// same shape as Python's keys, so impact and the panel need no second parser.
//
//   function total() {}              total
//   class Cart { add() {} }          Cart.add      (the constructor is Cart.constructor)
//   const bulkDiscount = () => ...   bulkDiscount
//   { save: () => ... }              save          (an object's method or arrow-function property)
//   class Cart { onAdd = () => ... } Cart.onAdd
//   export default function () {}    default
//   function outer() { function inner() {} }   outer.inner
//   __name(() => ..., "bulkDiscount") bulkDiscount  (esbuild's 'keepNames' output, as tsx compiles it)
//   useEffect(() => ...)             useEffect     (a React hook's callback, inside its component: CartPage.useEffect;
//                                                   with two of the same hook in one function, useEffect:14 by line)
//   const Row = memo((props) => ...) Row           (also forwardRef, and memo(forwardRef(...)))
//   anything without a name          <anonymous:42>, by the line it starts on in the original file

/** The name a function's own syntax gives it, or null for a nameless one. 'path' is the function's Babel path and
 *  'line' the line it starts on in the original file. */
export function ownName(path, line) {
  const node = path.node;
  const parent = path.parent;

  // declarations and methods carry their name
  if (node.id?.name) return node.id.name;
  if ((path.isClassMethod() || path.isClassPrivateMethod() || path.isObjectMethod()) && node.key) {
    return keyName(node.key, node.computed);
  }

  // compilers that keep names (esbuild's 'keepNames', which tsx turns on) wrap the function as
  // '__name(() => ..., "bulkDiscount")': the name is the string next to it
  if (parent.type === "CallExpression" && parent.callee.type === "Identifier" && parent.callee.name === "__name" &&
      parent.arguments[0] === node && parent.arguments[1]?.type === "StringLiteral") {
    return parent.arguments[1].value;
  }

  // a function expression or arrow takes the name of what it is stored in
  if (parent.type === "VariableDeclarator" && parent.id.type === "Identifier") return parent.id.name;
  if ((parent.type === "ObjectProperty" || parent.type === "ClassProperty" || parent.type === "ClassPrivateProperty") &&
      parent.value === node) {
    return keyName(parent.key, parent.computed);
  }
  if (parent.type === "AssignmentExpression" && parent.right === node) {
    // 'exports.total = function () {}' and 'Cart.prototype.add = function () {}' are common in compiled code
    const target = parent.left;
    if (target.type === "Identifier") return target.name;
    if (target.type === "MemberExpression" && !target.computed) return target.property.name;
  }
  if (parent.type === "ExportDefaultDeclaration") return "default";

  // React: a hook's callback is named after the hook, and a component wrapped in memo or forwardRef after its variable
  if (parent.type === "CallExpression" && parent.arguments[0] === node) {
    const callee = calleeName(parent.callee);
    if (isHookName(callee)) return hookCallbackName(path, callee, line);
    if (WRAPPERS.has(callee)) return wrappedComponentName(path.parentPath);
  }

  return null;
}

/** React's wrappers whose first argument is the component itself. */
export const WRAPPERS = new Set(["memo", "forwardRef"]);

/** 'useEffect', 'useMemo', 'useCartTotals': React's rule for hook names. */
export function isHookName(name) {
  return typeof name === "string" && /^use[A-Z0-9]/.test(name);
}

/** The name a call's callee goes by, as compilers leave it: 'useEffect', 'React.useEffect', Vitest's
 *  '__vi_import_0__.useEffect' and ts-jest's '(0, react_1.useEffect)' all give 'useEffect'. */
export function calleeName(callee) {
  if (callee.type === "SequenceExpression") callee = callee.expressions.at(-1);
  if (callee.type === "Identifier") return callee.name;
  if (callee.type === "MemberExpression" && !callee.computed && callee.property.type === "Identifier") {
    return callee.property.name;
  }
  return null;
}

/** 'useEffect', or 'useEffect:14' when the function around it calls the same hook with a callback more than once. */
function hookCallbackName(path, hook, line) {
  const around = path.parentPath.getFunctionParent();
  if (!around) return hook;

  let callbacks = 0;
  around.traverse({
    Function(inner) {
      inner.skip();  // hooks are only called at a component's top level, never inside its nested functions
    },
    CallExpression(call) {
      const first = call.node.arguments[0];
      if (calleeName(call.node.callee) === hook && first && /Function/.test(first.type)) callbacks += 1;
    },
  });
  if (callbacks < 2) return hook;
  return `${hook}:${line}`;
}

/** The variable a 'memo(...)' or 'forwardRef(...)' call is stored in, looking through 'memo(forwardRef(...))'. */
function wrappedComponentName(callPath) {
  let outer = callPath;
  while (outer.parent.type === "CallExpression" && outer.parent.arguments[0] === outer.node &&
         WRAPPERS.has(calleeName(outer.parent.callee))) {
    outer = outer.parentPath;
  }
  const holder = outer.parent;
  if (holder.type === "VariableDeclarator" && holder.id.type === "Identifier") return holder.id.name;
  if (holder.type === "ExportDefaultDeclaration") return "default";
  return null;
}

function keyName(key, computed) {
  if (key.type === "Identifier" && !computed) return key.name;
  if (key.type === "PrivateName") return `#${key.id.name}`;
  if (key.type === "StringLiteral" || key.type === "NumericLiteral") return String(key.value);
  return null;
}

/** The full qualified name of a function: the names of the functions and classes around it, then its own. 'line'
 *  is where it starts in the original source, used for nameless functions. */
export function qualifiedName(path, line) {
  const parts = [ownName(path, line) ?? `<anonymous:${line}>`];

  // methods and class-field arrows belong to their class
  const owner = enclosingClassName(path);
  if (owner && (path.isClassMethod() || path.isClassPrivateMethod() || isClassField(path))) parts.unshift(owner);

  // functions inside functions: 'outer.inner'
  let scope = path.parentPath;
  while (scope) {
    if (scope.isFunction()) {
      const name = scope.getData("repomap:name");
      if (name) {
        parts.unshift(name);
        break;
      }
    }
    scope = scope.parentPath;
  }
  return parts.join(".");
}

function isClassField(path) {
  return path.parent.type === "ClassProperty" || path.parent.type === "ClassPrivateProperty";
}

/** The name of the class a method or class field belongs to: its own name, or the variable it is stored in. */
function enclosingClassName(path) {
  const classPath = path.findParent(parent => parent.isClass());
  if (!classPath) return null;
  if (classPath.node.id?.name) return classPath.node.id.name;
  const holder = classPath.parent;
  if (holder.type === "VariableDeclarator" && holder.id.type === "Identifier") return holder.id.name;
  return "<class>";
}
