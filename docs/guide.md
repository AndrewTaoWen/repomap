# repomap guide

Everything the [README](../README.md) leaves out.

## Setup, in detail

1. **Folder.** Run repomap from your project's root: the folder you run `pytest` from. It writes `.repomap/` there.
2. **Python.** Use the virtualenv your tests use. repomap runs your tests with it (`./.venv` or `./venv` if there is one, else the Python repomap is installed in; `--python` picks another). It needs Python 3.12+ and pytest.
3. **Package.** `--package` is the folder with your code, the one with `__init__.py`:
   - src layout: `src/mypkg`
   - flat layout: `mypkg`

   Leave it out and repomap uses the package your tests import. Not the project folder itself (`.`).
4. **Tests.** `tests/` if there is one, else whatever pytest finds. repomap asks pytest first (`pytest --collect-only`, which runs nothing) and stops if pytest is missing, a test can't be imported, or there are none. Pick others with `--tests`.
   Your pytest settings (`addopts`) still apply, such as `-m "not slow"`. repomap leaves out the ones that would split or cut short the run: `-n` (xdist), `-x`, `--maxfail`, `--lf`, coverage.
5. **VS Code.** The extension finds `.repomap/` anywhere up to 4 folders under the folder you open, so you can open a whole repo and record in `cli/`. It runs the `repomap` in your project's `.venv` or `venv`, else the one on PATH. The settings `repomap.root` and `repomap.command` change both.

Example, a repo that keeps its Python project in `cli/`:

```
cd cli
source ../venv/bin/activate
repomap record --package src/repomap
code ..
```

## Demo (about 5 minutes)

Runs on the small to-do app in `cli/examples/taskboard`.

**1. Set up** (from a clone of this repo)

```
pip install "./cli[mcp]" flask pytest
cd vscode-extension && npm install && npm run package
code --install-extension repomap-0.1.7.vsix
cd .. && cp -r cli/examples/taskboard /tmp/taskboard && cd /tmp/taskboard
git init -q && git add -A && git commit -qm init
```

**2. Record once.** repomap runs the tests and saves every call.

```
repomap record
```

![Terminal after recording: 14 tests, 35 functions](demo/step2-record.jpg)

**3. Open `src/taskboard/render.py` in VS Code.** Each function shows how many tests run it.

![Lenses above due_label: 10 tests run this, show flow](demo/step3-lenses.jpg)

**4. Hover a function.** See what it was called with and what it returned.

![Hover on due_label: due = None, returned an empty string](demo/step4-hover.jpg)

**5. Open the Flow panel** (command palette: **Repomap: Show flow**) and press **Play**. Boxes are functions. Arrows carry the values.

![Flow panel stepping through one test](demo/step5-flow-panel.jpg)

**6. Change code, ask what it affects.** In `due_label`, change `return "due tomorrow"` to `return "tomorrow"`, save, then:

```
repomap impact
```

![repomap impact: 2 callers, 10 of 14 tests to run](demo/step6-impact.jpg)

**7. Same thing in the browser.**

```
repomap serve --open
```

![Change tab: tests on the left, your edit in the middle, callers on the right](demo/step7a-serve-change.jpg)

![Flow tab: clean_title got '  Buy   milk ' and returned 'Buy milk'](demo/step7b-serve-flow.jpg)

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

1. First-run setup that explains itself
2. Using the VS Code extension on a real project
3. JavaScript and TypeScript support

Full list: [ROADMAP.md](../ROADMAP.md). repomap started as a side tool of [futurebench](https://github.com/AndrewTaoWen/futurebench).

## Where things are

```
vscode-extension/   the VS Code extension
cli/                the Python package and MCP server
  examples/         small projects to try it on
claude-plugin/      Claude Code plugin
docs/               how the pieces fit, how to release
```
