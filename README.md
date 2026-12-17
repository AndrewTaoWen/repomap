# repomap: see what your code does when it runs

## The big question

When you open code you didn't write, you can read it, but you can't see it run. Which tests use this function? What values did it actually get, and what did it give back? If I change it, what else is affected, and which tests should I run? Today you answer those by reading a lot of code or by running the whole test suite.

**repomap answers them by watching your tests run once.** Then it shows you what it saw, right next to your code in VS Code, or on a page in your browser that runs on your own computer.

## How it works

1. **Record once.** You run `repomap record` in a Python project. It runs the project's tests and watches them. For each test it saves which lines ran, which function called which and in what order, and the values that went in and came back. Nothing is sent anywhere: it all goes into a `.repomap/` folder in the project.
2. **Look at it where you work.** Open the project in VS Code, or run `repomap serve` and open the link it prints.
3. **Keep it fresh.** After you edit code, `repomap refresh` re-runs only the tests that touch the files you changed. VS Code can do this each time you save.

A real example, from the small Flask to-do app that comes with repomap: a test fills in the "new task" form with the title `"  Buy   milk "`. In the Flow view you follow that request call by call. The route hands the form to `read_task_form`, which calls `clean_title` with `"  Buy   milk "` and gets back `"Buy milk"`. Then the store saves the task and the page is drawn. Each box is a function, and each arrow shows the values passed in and returned.

## Demo

Screenshots of each step below, taken in real VS Code on the to-do app that comes with repomap.

### Try the same demo yourself (about 5 minutes)

You need Python 3.12+, VS Code 1.94+, Node.js (to build the extension) and git.

1. **Set up.** From a clone of this repo, install repomap and build the extension, then copy the to-do app somewhere of its own:
   ```
   pip install "./cli[mcp]" flask pytest
   cd vscode-extension && npm install && npm run package
   code --install-extension repomap-0.1.0.vsix
   cd .. && cp -r cli/examples/taskboard /tmp/taskboard && cd /tmp/taskboard
   git init -q && git add -A && git commit -qm init    # repomap reads git to see what you changed
   ```
2. **Record once.** repomap runs the app's tests and saves every call and value into `.repomap/`:
   ```
   repomap record --package src/taskboard && repomap graph update
   ```

   ![The terminal after recording: 14 tests, 35 functions and 37 calls saved](docs/demo/step2-record.jpg)
3. **Open it in VS Code** with `code .` and open `src/taskboard/render.py`. Above `def due_label` you'll see lenses like "10 tests run this | show flow".

   ![Lenses above def due_label: run with values, 10 tests run this, show flow](docs/demo/step3-lenses.jpg)
4. **Hover `due_label`.** The popup shows the values its first recorded call got (`due = None`) and what came back (`''`).

   ![Hovering due_label shows due = None, today = a date, and that it returned an empty string](docs/demo/step4-hover.jpg)
5. **Open the Flow panel.** Run **Repomap: Show flow** from the command palette (Ctrl+Shift+P, or Cmd+Shift+P on a Mac), or click "show flow" on the lens. Put your cursor inside `due_label` and the panel jumps to a test that called it. Press **Play** to step through that test's calls; each box is a function and each arrow carries the values passed in and returned.

   ![The Flow panel playing one test: boxes for each function, with the values passed between them](docs/demo/step5-flow-panel.jpg)
6. **Change a function and ask what it affects.** In `due_label`, change `return "due tomorrow"` to `return "tomorrow"` and save. Then in a terminal:
   ```
   repomap impact
   ```
   It lists what your edit reaches and the exact tests to run, without running anything.

   ![repomap impact after editing due_label: 2 callers and 10 of 14 tests to run, with the pytest command](docs/demo/step6-impact.jpg)
7. **See the same map in your browser.**
   ```
   repomap serve --open
   ```
   The **Change** tab shows your edit in the middle, the tests that run it on the left and the code that calls it on the right. The **Flow** tab is the same view as the VS Code panel.

   ![The Change tab: the edited due_label in the middle, the test files on the left, its callers on the right](docs/demo/step7a-serve-change.jpg)

   ![The Flow tab in the browser: clean_title got '  Buy   milk ' and returned 'Buy milk'](docs/demo/step7b-serve-flow.jpg)

To undo the edit afterwards, run `git checkout -- .` in `/tmp/taskboard`.

## What you can do with it

### In VS Code

The extension adds a **Flow** panel next to the terminal, in your editor's own theme and fonts.

- **The panel follows your cursor.** Put the cursor in a function and the panel jumps to the first time a test called it, with the values it got.
- **Lenses above each function.** "3 tests run this" lets you pick a test to follow, and "show flow" jumps straight to one.
- **Hover a function** to see the values its first recorded call took and what came back, or the error it raised.
- **Run a function with your own values.** "run with values…" above any function, tested or not, asks for its inputs, runs it, and shows every call along the way. You can also start from a real test's call and change one value. These runs never count as tests.
- **Refresh on save.** When you switch it on, it re-runs only the tests your edit affects, a second after you save.

It runs the repomap command when it needs an answer, so nothing stays running in the background.

### In your browser: `repomap serve`

`repomap serve` starts a page on your own computer (localhost). It only reads what was recorded, so it opens instantly.

- **Flow:** the same view as the VS Code panel. Pick a test and press Play to step through its calls, with whole values shown one argument per line. The main path (route, view, form, store, page) is drawn bold, and small helpers are drawn light.
- **Overview:** every function as a square, laid out by folder and file. The squares stay in place as the code changes, so you learn where things are. You can light up untested code, the most important functions, or the parts that change often.
- **Neighborhood:** click a function to see what calls it and what it calls.
- **Test replay:** watch a test's calls light up on the map in the order they ran.
- **Change:** your uncommitted edits in the middle, the tests that run them on the left, and the code that calls them on the right, with a ready-to-copy command that runs just those tests.

## What we learned

- **It picks the right tests.** On werkzeug, a popular Python web library, it found all 85 tests whose results changed across 54 real commits, while running only 24% of the test suite.
- **It catches planted bugs with a tiny slice of the tests.** We planted 200 small bugs on purpose. It caught all 171 that any test could catch, usually by running 6 of werkzeug's 1,003 tests (about 0.6%).
- **People find functions fast in the Flow view.** In a five-question check on the to-do app, every "which function does this" question was answered correctly in about 2 minutes or less. The main problem was that values were cut off too short, which hid an error message and most of a list. Values are now kept up to 300 characters and shown whole.
- **It is weaker at saying what else a change affects.** On werkzeug, only 5% of the functions a planted bug really changes are callers of the changed code, which is the direction repomap follows today. Most effects travel through values that are saved and read later. Arrows that follow values are on the roadmap.
- **It is not a bug finder.** Its notes on untested inputs ("this was never empty in any test") almost never pointed at the bugs people reported later. So it is for showing what code does, not for guessing where bugs are.

## Other ways to use it

- **Command line.** Every view's data is also a command, such as `repomap impact` (what your change reaches and which tests to run) or `repomap flow run TEST`. Add `--json` to any command.
- **AI coding tools.** An MCP server (a standard way for AI tools to call other programs) gives the same answers to Claude Code and other agents. A Claude Code plugin teaches the agent to check impact before an edit and run only the affected tests after.
- **GitHub (planned).** A GitHub Action that runs only the affected tests on each pull request.

## Where this started

repomap began as a side tool in an experiment called **futurebench**. It asked whether an AI can fix bugs before anyone reports them, by checking the AI's work against tests a project added later. That benchmark, its scripts and its experiments now live in their own repo, [AndrewTaoWen/futurebench](https://github.com/AndrewTaoWen/futurebench), with their history.

## What I'm working on now

- **Trying the VS Code extension on a real project.** The first version is built and its 121 unit tests pass, but it hasn't been used day to day in real VS Code yet. Next in the panel: the impact of the change you're making right now, and a "run the affected tests" button.
- **Making the local web view easier to learn.** A short "how to read this" line with a worked example in the panel, and checking whether the views help an AI agent more than plain code search.
- **JavaScript and TypeScript support.** Being planned now, so repomap can record JS/TS projects too.
- **Shipping it.** MIT licensed. The pip package is `repomap-tests` (PyPI refuses `repomap` as too close to `repo-map`), and the extension is `andrewtaowen.repomap`. Tagging a version publishes both; see [docs/releasing.md](docs/releasing.md).

The full priority list is in [ROADMAP.md](ROADMAP.md).

## Words you'll see

- **Recording:** what repomap saved while watching your tests once, kept in `.repomap/`.
- **Flow:** one test's calls drawn as boxes and arrows, with the values passed between them.
- **Impact:** the code and tests a change reaches.
- **Lens:** a small clickable line VS Code shows above a function.
- **MCP server:** a program AI coding tools can call to ask repomap questions directly.

## Where things are

```
vscode-extension/   the VS Code extension: Flow panel, lenses, hover values, run with values
cli/                the repomap Python package: record, impact, refresh, serve (the browser page), flow, call, trace,
                    the MCP server, and the accuracy checks (mutbench.py, impact.py, graphbench.py)
  examples/         shopkit and taskboard, small projects to try it on
claude-plugin/      Claude Code plugin: the repomap skill and MCP server config
github-action/      run only the affected tests on every PR (planned)
docs/               how the pieces fit, and the MCP server's tools
tests/              repo-level tests for repomap's tracer and snapshot
```

## Try it

```
# install, record a project's tests once, then look
pip install "repomap-tests[mcp]"    # the commands are repomap and repomap-mcp; or pip install "./cli[mcp]" from a checkout
cd path/to/your/project
repomap record --package src/mypkg  # also builds the code graph the Flow and Graph views use
                                    # needs Python 3.12+; pytest options: --pytest-args="--nomemory"
repomap serve                       # the browser page at http://localhost:8765
repomap impact                      # your uncommitted changes, on the command line

# VS Code (1.94+): install "repomap" by andrewtaowen from the Marketplace, or
code --install-extension andrewtaowen.repomap
# (Cursor and VSCodium: the same name on Open VSX. To build it yourself: cd vscode-extension && npm install && npm run package)

# Claude Code: the repomap skill + MCP server as a plugin
/plugin marketplace add AndrewTaoWen/repomap
/plugin install repomap@repomap
```

Live pages (private until shared): [Werkzeug Repo Map](https://claude.ai/artifact/RVd9ak5h1iP4Zhkck5CoPc), [Werkzeug Change Impact](https://claude.ai/artifact/9AEvdA1qQ2EcVkbdqfVmjq), [Shopkit Impact Examples](https://claude.ai/artifact/5QMS2QWpJhtr9LEPttiyeG).

Recordings keep real values from your tests, which can include secrets from test fixtures. `.repomap/` is local data: keep it out of git, and use `repomap record --no-values` on suites with real credentials.

## License

MIT, see [LICENSE](LICENSE).
