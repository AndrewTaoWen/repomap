<img src="docs/logo/repomap.svg" width="64" height="64" alt="repomap logo: a call graph with one test's path lit up">

# repomap

**Install, record your tests once, then see which tests run each function and with what values.** In VS Code and in your browser. Python 3.12+.

## Start on your project (about 2 minutes)

1. Install:
   ```
   pip install "repomap-tests[mcp]"
   code --install-extension repomap-tools.repomap
   ```
   Before the first release, install from a clone instead (Demo step 1).
2. Record your tests once:
   ```
   cd path/to/your/project
   repomap record --package src/mypkg
   ```
3. Open the project in VS Code. Lenses above each function show which tests run it.

**Heads up:** recordings keep real test values, which can include secrets. Keep `.repomap/` out of git, or record with `--no-values`.

## What you get

- **Lenses:** "10 tests run this" above each function
- **Hover:** the values a function got and what it returned
- **Flow panel:** step through one test, call by call, with values
- **Impact:** `repomap impact` lists what your edit affects and the exact tests to re-run
- **Browser view:** `repomap serve` shows the same, at http://localhost:8765

## Demo (about 5 minutes)

Runs on the small to-do app in `cli/examples/taskboard`.

**1. Set up** (from a clone of this repo)

```
pip install "./cli[mcp]" flask pytest
cd vscode-extension && npm install && npm run package
code --install-extension repomap-0.1.6.vsix
cd .. && cp -r cli/examples/taskboard /tmp/taskboard && cd /tmp/taskboard
git init -q && git add -A && git commit -qm init
```

**2. Record once.** repomap runs the tests and saves every call.

```
repomap record --package src/taskboard && repomap graph update
```

![Terminal after recording: 14 tests, 35 functions](docs/demo/step2-record.jpg)

**3. Open `src/taskboard/render.py` in VS Code.** Each function shows how many tests run it.

![Lenses above due_label: 10 tests run this, show flow](docs/demo/step3-lenses.jpg)

**4. Hover a function.** See what it was called with and what it returned.

![Hover on due_label: due = None, returned an empty string](docs/demo/step4-hover.jpg)

**5. Open the Flow panel** (command palette: **Repomap: Show flow**) and press **Play**. Boxes are functions. Arrows carry the values.

![Flow panel stepping through one test](docs/demo/step5-flow-panel.jpg)

**6. Change code, ask what it affects.** In `due_label`, change `return "due tomorrow"` to `return "tomorrow"`, save, then:

```
repomap impact
```

![repomap impact: 2 callers, 10 of 14 tests to run](docs/demo/step6-impact.jpg)

**7. Same thing in the browser.**

```
repomap serve --open
```

![Change tab: tests on the left, your edit in the middle, callers on the right](docs/demo/step7a-serve-change.jpg)

![Flow tab: clean_title got '  Buy   milk ' and returned 'Buy milk'](docs/demo/step7b-serve-flow.jpg)

Done. Undo the edit with `git checkout -- .`

## Does it work?

- **Picks the right tests.** On werkzeug (a popular Python web library): found all 85 tests whose results changed across 54 real commits, running 24% of the suite.
- **Catches bugs cheaply.** 200 planted bugs: caught all 171 that any test could catch, usually by running 6 of 1,003 tests.
- **Not a bug finder.** It shows what code does. It doesn't guess where bugs are.
- **Misses some side effects.** It follows who calls whom, not values saved and read later.

## Other ways to use it

- **Command line:** every view is a command. Add `--json` to any of them.
- **Claude Code plugin:** agents check impact before editing.
  ```
  /plugin marketplace add AndrewTaoWen/repomap
  /plugin install repomap@repomap
  ```
- **GitHub Action:** re-run only the affected tests on each PR (planned).

## Now working on

1. Using the VS Code extension on a real project
2. JavaScript and TypeScript support
3. First release to PyPI and the VS Code Marketplace ([docs/releasing.md](docs/releasing.md))

Full list: [ROADMAP.md](ROADMAP.md). repomap started as a side tool of [futurebench](https://github.com/AndrewTaoWen/futurebench).

## Where things are

```
vscode-extension/   the VS Code extension
cli/                the Python package and MCP server
  examples/         small projects to try it on
claude-plugin/      Claude Code plugin
docs/               how the pieces fit, how to release
```

## License

MIT, see [LICENSE](LICENSE).
