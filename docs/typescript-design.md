# repomap for TypeScript, JavaScript and React: design and trade-offs

**Status: decided on 2026-12-20; nothing built yet.** Andrew took the recommended option in all 15 decisions. Each one still lists the options and what each costs, so later work doesn't reopen them without a reason.

## Why this is harder than Python

repomap records Python tests with `sys.monitoring`, a switch built into Python 3.12 that reports every line, every function start and return, and the values involved. One pytest plugin ([`repomap_trace.py`](../cli/src/repomap/_plugin/repomap_trace.py)) turns that into the recording. Everything after that point (`graph.db`, `impact`, the Graph view, the MCP server, the VS Code panel) reads plain files.

JavaScript has no switch like that. On top of that:

- **TypeScript is compiled before it runs.** Different compilers do it (tsc, esbuild, swc, ts-jest), so the code that runs isn't the code you wrote.
- **There are many test runners.** Python projects almost all use pytest. JS projects use Vitest, Jest, Mocha or `node:test`.
- **Async code.** Many functions return a promise and finish later, often several at once.
- **Workers.** JS runners spread tests across several processes.
- **Nameless functions.** Arrow functions often have no name of their own.
- **React** doesn't follow "a function calls a function" (see [React](#react)).

## The shape of the solution

New code goes only into the part that watches tests run. Everything downstream stays shared:

| Part | Python today | JS/TS |
|---|---|---|
| Watch the tests run | pytest plugin on `sys.monitoring` | **new:** a code rewriter that adds recording calls to every function as files load, plus one small adapter per test runner for test start and end |
| Read source for code no test runs | `static.py` (Python `ast`) | **new:** a reader built on the TypeScript compiler API that prints the same JSON |
| React | n/a | **new:** reads React's own render tree during tests |
| Recording files and `graph.db` | memory, calls, `graph.db` | the same files and tables, plus `language` in meta and one new column (see D13) |
| impact, Graph view, MCP server | as is | as is |
| refresh, call, call --from, trace | pytest | a JS path for each, with the same outputs |
| VS Code extension | Python files only | reads the language from the recording; lenses and hover in `.ts/.js/.tsx/.jsx` |

## Decisions

### D1. How we watch JS code run

Python gets lines, call edges, call order and values from one hook. We need all four for the Flow panel and `call`/`trace`.

| Option | Trade-off |
|---|---|
| **Rewrite each file as it loads to add recording calls (Babel, like Istanbul coverage)** | Gets all four in one pass. We own the rewriter, and every function pays a small cost per call. |
| V8's built-in coverage (`NODE_V8_COVERAGE`, inspector precise coverage) | Free and fast, but only says which lines and functions ran. With no values, no call order and no caller links, the Flow panel and `call`/`trace` can't work. |
| Debugger breakpoints through Node's inspector | Reads values without rewriting code, but stops at every call: roughly 100 times slower or worse. |
| Built-in coverage for lines, rewriting only for values | Lines come faster, but two systems have to agree on one recording. |

Recommended: rewrite as files load. Decision (2026-12-20, Andrew): Rewrite each file as it loads (Babel).

### D2. When to rewrite TypeScript

| Option | Trade-off |
|---|---|
| **After the runner compiles it, using the source map to point back to `.ts` lines** | Works with any compiler. The `.ts` file and line are worked out once, while rewriting, so tests pay nothing extra for it. Depends on the project producing source maps; all the main runners do by default. |
| Before the runner compiles it, on the `.ts` source | Exact lines without source maps, but competes with each runner's own TS settings (decorators, path aliases, JSX). |
| Ask users to compile to JS and test that | Least work for us, worst experience for users. |

Recommended: after compile, with source maps. Decision (2026-12-20, Andrew): Rewrite after the runner compiles, mapping back with source maps.

### D3. Which test runner first

| Option | Trade-off |
|---|---|
| **Vitest, then Jest, then `node:test` and Mocha together** | Vitest has TS built in and a plugin hook for rewriting code, so the first version needs the least glue. Jest has the most users, so it comes right after. `node:test` and Mocha can share one Node module load hook. |
| Jest first | Most existing projects use it, but its transformer and worker setup is fiddlier for a first version. |
| `node:test` first | No dependencies, but few TS projects use it. |

Recommended: Vitest first. Decision (2026-12-20, Andrew): Vitest first, then Jest, then `node:test` and Mocha.

### D4. How a JS test is named

| Option | Trade-off |
|---|---|
| **`file::describe block::test name`, like pytest node ids** | `tests/cart.test.ts::Cart::adds an item`. impact, refresh and the panel already split on `::`, so they work unchanged. |
| Each runner's own format (`file > Cart > adds an item`) | Matches what runner output shows, but every tool needs a second parser. |

Recommended: pytest-style. Decision (2026-12-20, Andrew): `file::describe::name`, like pytest.

### D5. Call order with async code

| Option | Trade-off |
|---|---|
| **Follow each chain of awaits separately (`AsyncLocalStorage`), and record the result when the promise settles** | Every call gets the right caller, even under `Promise.all`, at a small cost per call. |
| One shared call stack | Simpler and faster, but calls running at the same time get the wrong caller. |

Recommended: follow each chain separately. Decision (2026-12-20, Andrew): Follow each chain of awaits with `AsyncLocalStorage`.

### D6. How a JS function is named in `graph.db`

| Option | Trade-off |
|---|---|
| **Same `file:Name.name` shape, using the `.ts` path** | `src/cart.ts:Cart.addItem`. File-level code is `<module>`. An arrow function takes its variable's name (`const total = () => ...` is `total`). Nested functions are `outer.inner`. Nameless ones are `<anonymous:42>`, by line, which changes when code above it moves. |
| Also add the column (`src/cart.ts:Cart.addItem@12:3`) | Never ambiguous, but keys change whenever code above them moves, which breaks matching between recordings. |

Recommended: same shape as Python. Decision (2026-12-20, Andrew): Same `file:Name.name` shape as Python, using the `.ts` path.

### D7. One `graph.db` layout for both languages

| Option | Trade-off |
|---|---|
| **Same tables, plus `language` in meta; one recording per language** | No query changes. A project with both Python and TS folders gets one `.repomap` per folder. |
| A `language` column on dots and tests, for mixed recordings | One graph across both languages, but every query needs a language filter. It can be added later without breaking the first option. |

Recommended: same tables. Decision (2026-12-20, Andrew): Same tables, plus `language` in meta; one recording per language.

### D8. How values are written down

| Option | Trade-off |
|---|---|
| **Node's `util.inspect` for the text; class name or `typeof` for the type** | Handles objects that refer to each other, `Map`, `Set`, `BigInt` and class names. Text is cut to 300 characters. Uses the same summary flags as Python (empty, zero, negative, NaN, edge whitespace) plus `undefined`. A promise shows the value it settled to. |
| `JSON.stringify` | Simple, but fails on objects that refer to each other, and loses `Map`, `Set`, `BigInt` and class names. |

Recommended: `util.inspect`. Decision (2026-12-20, Andrew): `util.inspect`.

### D9. Reading TS source for code no test runs

This is the fallback layer. Recorded calls stay the source of truth.

| Option | Trade-off |
|---|---|
| **TypeScript compiler API, with its type checker** | Uses types to work out which method `obj.save()` really is, so it guesses far fewer arrows than the Python reader. Works on plain JS too. Slower on very large repos. |
| tree-sitter | Fast, and one tool for future languages, but it only reads text, so it can't tell which `save()` is meant. |
| Babel's parser plus our own name lookup | Mirrors `static.py`, but repeats work TypeScript already does. |

Recommended: TypeScript compiler API. Decision (2026-12-20, Andrew): TypeScript compiler API.

### D10. How it is installed

| Option | Trade-off |
|---|---|
| **Ship the JS parts as one prebuilt file inside the pip package** | `pip install repomap` is all. One CLI, one graph format, and the MCP server and extension stay unchanged. Needs both Python 3.12 and Node 20.6 or newer on the machine, which JS developers may not expect. |
| A separate npm package with its own CLI, ported to TS | JS developers wouldn't need Python, but there are two CLIs to keep equal, and the port is large. |
| The first option now, plus a thin npm wrapper later (`npx repomap`) | The wrapper installs and calls the Python CLI. It can be added any time after the first option. |

Recommended: inside the pip package. Decision (2026-12-20, Andrew): Ship the JS parts inside the pip package (an npm wrapper can follow later).

### D11. How the VS Code extension knows the language

| Option | Trade-off |
|---|---|
| **Read the language from the recording, and move language rules into the CLI** | The CLI says the language and which functions in a file can be called. That replaces the Python regex in `calls.ts`. |
| Guess from the files that are open | No CLI change, but each language's rules live in both the extension and the CLI. |

Recommended: read it from the recording. Decision (2026-12-20, Andrew): Read the language from the recording; language rules move into the CLI.

### D12. How `repomap call` runs a JS function

| Option | Trade-off |
|---|---|
| **Write a temporary test file and run it with the project's own runner** | The project's TS settings, path aliases and setup files apply, so a call behaves exactly as it does in the tests. Slower to start. |
| Run it with plain Node and a TS stripper (tsx) | Starts faster, but misses the runner's config, so some imports fail. |

`call --from` can swap arguments in the recording call the rewriter already adds at every function's start. That also works for closures, which the Python version refuses.

Recommended: the project's own runner. Decision (2026-12-20, Andrew): A temporary test file run with the project's own runner.

## React

Plain TypeScript fits the Python model: a function calls a function. React doesn't. A component returns a description of its children, and React calls the children afterwards. A plain call tree would show every component hanging straight off the test, with no state and no reason for each re-render.

What the Flow panel would show for one test, recorded on an example app (sample output):

```
tests/Cart.test.tsx::Cart::applies a discount code
render <CartPage items=[2 items]>
  CartPage render 1  props {items: [2 items]}  state {code: ""}
    useCartTotals(items) -> {subtotal: 40, tax: 3.2}
    LineItem render x2  props {item: {sku: "A1", qty: 1}}
    DiscountForm  props {onApply: ƒ applyCode}
type "SAVE10" into "Discount code"
  DiscountForm render 2  why: state code "" -> "SAVE10"
click "Apply"
  applyCode("SAVE10")
    parseCode("SAVE10") -> {percent: 10}
  CartPage render 2  why: state discount null -> {percent: 10}
    LineItem skipped: memo, same props
  effect saveCart({items, discount})  after the update
```

What changes in recording:

- **JSX needs nothing extra.** The runner already compiles JSX to plain function calls, and the rewriter works on that output.
- **Renders come from React.** A test setup file installs the hook React DevTools uses (`__REACT_DEVTOOLS_GLOBAL_HOOK__`). After each update, React hands it the tree: which components rendered, under which parent, and with what props, state and hook values.
- **Why it re-rendered.** Comparing a component's props and state with its last render gives the reason.
- **The test's actions become headings.** Clicks and typing from Testing Library become step rows, so handlers, re-renders and effects sit under the action that caused them.
- **Values read like JSX.** An element shows as `<Button label="Buy">` and a function prop as `ƒ applyCode`.
- **The graph learns "renders".** Each `<Child/>` use in JSX becomes a `renders` arrow, so changing `Button` points impact at the tests that render it.
- **"Run with values" becomes "render with props".** You see the render tree and the HTML it produced.

**Risk:** React's render tree is internal and changes between major versions. React DevTools depends on the same hook, which keeps it fairly stable, but we'd test against React 18 and 19 and treat each new major version as work.

### D13. What the Flow panel shows for a React test

| Option | Trade-off |
|---|---|
| **Components as React sees them, merged with the calls** | Renders sit under the component that rendered them, with props, state and why. Hooks, handlers and helpers sit under the render or user action that ran them. `test_calls` gets a `kind` column (call, render, effect, step), and older graphs read every row as a call. |
| Plain call tree only | No extra work, but components show up under the test instead of their parent, with no state and no re-render reasons. |
| A separate component view beside the call view | A clear split, but two panels to keep in step and to look between. |

Recommended: merged. Decision (2026-12-20, Andrew): Components as React sees them, merged with the calls.

### D14. Where React tests are recorded first

| Option | Trade-off |
|---|---|
| **Fake-DOM tests (jsdom or happy-dom) under Vitest and Jest** | This is where most Testing Library component tests run. Everything stays in Node, so the same recorder works. |
| Also real-browser tests (Vitest browser mode, Playwright component tests) | The code runs in a browser page, so the recorder has to send its data out of the page. A good second step. |
| Also the whole running app (end-to-end tests, the dev server) | Records real user sessions, but needs the dev server rewritten and data streamed out. A project of its own. |

Recommended: fake-DOM tests first. Decision (2026-12-20, Andrew): Fake-DOM tests (jsdom, happy-dom) under Vitest and Jest first.

### D15. Which React setups first

| Option | Trade-off |
|---|---|
| **Plain React (Vite or Jest setups), React 18 and 19; Next.js after** | Plain client components cover most component tests and keep the first version small. |
| Next.js first | The most popular framework, but server components render on the server in a separate step, which makes for a much harder start. |

Recommended: plain React first. Decision (2026-12-20, Andrew): Plain React 18 and 19 first; Next.js after.

## Smaller calls (made unless someone objects)

- **Node 20.6 or newer.** It is the first version whose module load hooks cover both `require` and `import`.
- **For JS, refresh re-runs whole test files at first.** Picking single tests by name means escaping regexes and matching names built by `test.each`, and both differ per runner.
- **Code that runs when a file is imported** is credited to every test in the test files that import it, the way Python credits shared fixtures.
- **The same caps as Python:** 500 call rows per test, values cut to 300 characters, and value summaries for the first 30 calls of a function per test.
- **`node_modules` and test files are not rewritten.** Only the project's own source is recorded.
- **Plain TypeScript first, React on top.** React reuses the rewriter, runners and graph. Right after stack 1, a throwaway check of the DevTools hook catches surprises early.
- **Recorded values stay local.** They can hold secrets from test fixtures, so `.repomap` stays out of git.

## Build order (assuming the recommended options)

25 small PRs in 4 stacks. Each one does one thing and ships its own tests.

1. **Record and impact for JS (Vitest), 9 PRs:** split the pytest-only parts of the CLI behind a language adapter; store the language in the recording; add a TypeScript copy of the shopkit example; add the JS recorder; add the rewriter; bundle both into the pip package; add the Vitest adapter and `repomap record`; add the TS source reader; add impact and refresh.
2. **More test runners, 2 PRs:** Jest; `node:test` and Mocha.
3. **Runs and the editor, 5 PRs:** `call`, `call --from`, `trace`, VS Code support for TS/JS files, and results on a real TS library.
4. **React components, 9 PRs:** a React example app; component names and readable props; render rows from React; user actions as steps; `renders` arrows; React under Jest; the panel for renders and steps; render with props; results on a real React app.
