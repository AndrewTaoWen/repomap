# repomap

**See what your code does when it runs.**

repomap watches your Python tests run once. Then, right next to your code, it shows:

- which tests run each function
- the real values each function got and gave back
- what a change affects, and which tests to re-run

Everything stays on your computer, in a `.repomap/` folder.

## Demo

Uses the small to-do app in `cli/examples/taskboard`.

**1. Set up** (from a clone of this repo)

```
pip install "./cli[mcp]" flask pytest
cd vscode-extension && npm install && npm run package
code --install-extension repomap-0.1.0.vsix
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

Undo the edit with `git checkout -- .`

## Install

```
pip install "repomap-tests[mcp]"      # Python 3.12+
code --install-extension andrewtaowen.repomap   # VS Code 1.94+ (also on Open VSX)

cd path/to/your/project
repomap record --package src/mypkg    # once
repomap serve                         # browser view at http://localhost:8765
repomap impact                        # what your uncommitted changes affect
```

Claude Code plugin:

```
/plugin marketplace add AndrewTaoWen/repomap
/plugin install repomap@repomap
```

> **Heads up:** recordings keep real test values, which can include secrets. Keep `.repomap/` out of git, or record with `--no-values`.

## Does it work?

- **Picks the right tests.** On werkzeug (a popular Python web library), it found all 85 tests whose results changed across 54 real commits, running only 24% of the suite.
- **Catches bugs cheaply.** Of 200 planted bugs, it caught all 171 that any test could catch, usually by running 6 of 1,003 tests.
- **Limit: not a bug finder.** It shows what code does. It doesn't guess where bugs are.
- **Limit: misses some side effects.** It follows who calls whom, not values saved and read later.

## Other ways to use it

- **Command line:** `repomap impact`, `repomap flow run TEST`, and more. Add `--json` to any command.
- **AI coding tools:** an MCP server and a Claude Code plugin, so agents can check impact before editing.
- **GitHub Action:** run only the affected tests on each PR (planned).

## Now working on

- Using the VS Code extension on a real project
- JavaScript and TypeScript support
- Publishing: pip package `repomap-tests`, VS Code extension `andrewtaowen.repomap` (see [docs/releasing.md](docs/releasing.md))

Full list: [ROADMAP.md](ROADMAP.md). repomap started as a side tool of [futurebench](https://github.com/AndrewTaoWen/futurebench).

## Where things are

```
vscode-extension/   the VS Code extension
cli/                the repomap Python package and MCP server
  examples/         small projects to try it on
claude-plugin/      Claude Code plugin
github-action/      affected-tests Action (planned)
docs/               how the pieces fit
```

## License

MIT, see [LICENSE](LICENSE).
