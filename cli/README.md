# repomap: a traced map of a repo, for change impact and agent memory

A prototype built on werkzeug. It runs the test suite under Python's `sys.monitoring` and records three things:

- which package lines each test runs;
- who calls whom;
- a compact summary of the argument and return values every function actually saw.

From that map it answers two questions:

1. **What does this change affect?** It lists the pieces (modules and functions) and the tests a diff reaches. The prediction was scored against werkzeug's real commits after the snapshot.
2. **What has the code actually been exercised with?** It shows per-function value summaries and gaps (for example, "this argument was never empty"), for an agent to query instead of guessing from source.

The viewer is [Werkzeug Change Impact](https://claude.ai/artifact/9AEvdA1qQ2EcVkbdqfVmjq), a private artifact: pick a commit to see the changed functions, their callers grouped by module, and the predicted tests next to the ones actually affected.

## Install

```
pip install "repomap-tests[mcp]"   # `repomap` and `repomap-mcp` commands; drop [mcp] for the CLI only
pip install "./cli[mcp]"           # or from a checkout of the repo
python cli/repomap.py ...          # or run it from the checkout without installing
```

PyPI calls the package `repomap-tests` because `repomap` is too close to the existing `repo-map` project there; the commands and the import are still `repomap`. The package is pure Python with no dependencies besides the optional MCP SDK. The tests you trace run in the repo's own interpreter (its `.venv` if it has one, or `--python`), which needs pytest and Python 3.12+. Every command takes `--json`. See [`docs/mcp-server.md`](https://github.com/AndrewTaoWen/repomap/blob/main/docs/mcp-server.md) for the MCP tools and [`claude-plugin/`](https://github.com/AndrewTaoWen/repomap/blob/main/claude-plugin/README.md) for the Claude Code plugin.

## Everyday use: `repomap`

Record once, then look up a change before (or after) you make it, without running the tests:

```
repomap record --package src/werkzeug          # traces the suite once; werkzeug: 33 s, memory in .repomap/
repomap record --part-size 2000 --jobs 3       # a big suite in parts, each saved as it ends; run again to resume
repomap impact Range.range_for_length          # or path.py:LINE, or no argument for your uncommitted diff
repomap refresh                                # after a change: re-trace only tests that run the changed files
                                               # code that can't run (a syntax or import error) is refused: the recording stays
repomap status
repomap query gaps routing --public --limit 20  # also: query fn NAME, query callers NAME, query tests FILE:LINE
repomap serve                                  # the map in your browser at http://localhost:8765
repomap flow run TEST --json                   # one test's calls and values, for editors (also: flow tests, flow functions)
repomap call "pkg.mod:func('x', 3)"            # trace one call with values you choose; follow it in the Flow view
repomap trace -- python scripts/x.py ARGS      # trace a whole Python command or script the same way
```

```
$ repomap impact src/werkzeug/datastructures/range.py:110
Impact of named targets  (992 tests in memory, looked up in 0.12s)

Changed:
  werkzeug/datastructures/range.py:Range.range_for_length  (5 tests)

Callers (pieces that depend on it):
  direct  werkzeug.datastructures.range: Range.make_content_range, Range.to_content_range_header
  direct  werkzeug.wrappers.response: Response._process_range_request
    level 2  werkzeug.wrappers.response: Response.make_conditional

Tests that run it: 5 of 992
     5  tests/test_wrappers.py

Run them:
  python -m pytest -q tests/test_wrappers.py::test_range_request_basic …
```

The memory remembers the exact tree it traced (as a git commit under `refs/repomap/memory`, untracked files included), so `impact` with no arguments diffs your working tree against what was traced, not against HEAD. It also lists changed functions that no test runs: the memory can't say what depends on those.

**Tried on werkzeug's real history.** The first 8 upstream commits after the snapshot that touched library code were applied one at a time as uncommitted edits. Each was looked up with `impact` and then folded in with `refresh`:

- **Lookups** took 0.2 to 0.8 s each and named 16 to 335 of about 1,000 tests.
- **Refreshes** re-ran 55 to 419 tests and took 2 to 16 s each, compared with 33 s for a full record.
- **Accuracy after all 8 refreshes,** compared with a fresh full record of the same code:
  - same tests and identical call graph (1,707 edges);
  - identical line sets for 989 of 1,003 tests.

  The other 14 differ only in setup work that runs once per process (a shared routing map built by whichever test needs it first, file objects closed when garbage is collected). Which test gets credited for that depends on test order. A full re-record now and then resets it.

## The map in a browser: `repomap serve`

`repomap serve` prints a localhost link (port 8765, or the next free one; `--open` opens it). The page reads only the memory and git, so it starts instantly and runs nothing:

- **Map.** Every module is a box and every function a cell, shaded by how many tests run it. Hollow cells are functions no test runs.
- **Impact.** The page opens on your uncommitted changes (the same diff `impact` uses). Changed functions turn orange, direct callers amber and callers of callers a lighter amber. The panel lists the callers by module, the tests that run the change, and a copyable pytest command. Shift-click any cell, or search for a function or `path.py:LINE`, to add it to the change and see what it would reach. A 1 to 4 control sets how far up the callers go.
- **Graph.** The page opens here. The Graph tab has five views, described in [Readable graph views](#readable-graph-views) below: Flow, Overview, Neighborhood, Test replay, and Change.
- **Change** (in the Graph tab) draws the same change as a node-and-arrow graph: the changed functions in the middle, the test files that run them on the left (thicker links for more tests), and their callers level by level on the right, with arrows pointing from a function to its callers. Hovering a node traces everything it connects to, clicking inspects it and shift-click adds or removes it from the change. Wide columns are capped at 24 nodes plus a "+N more" node. On the shopkit examples, test files also show how many of their tests really broke.
- **Function.** Clicking a cell shows its callers and callees, its tests, and the argument and return values the suite actually passed, with gaps such as "never empty".

The page reloads the memory when it changes, so a `refresh` in another terminal shows up on the next diff. `serve --export map.html` writes the same page as one self-contained file with the current changes baked in. [Werkzeug Repo Map](https://claude.ai/artifact/RVd9ak5h1iP4Zhkck5CoPc) is such an export, with a one-line edit to `Range.range_for_length` as the uncommitted change.

## How accurate is it? A mutation benchmark

There is no standard accuracy benchmark for this in Python. The closest prior work is regression test selection for Java (Ekstazi, STARTS), which measures two things on real histories: safety (did the selection include every test whose result the change affects?) and how much of the suite it selected. We use the same two measures with two sources of truth that don't come from our tracer:

1. **Real history** (next section): 85 tests whose result changed across 54 upstream werkzeug commits.
2. **Injected bugs** (`mutbench.py`): 200 single-line faults, each in a random function the memory says some test runs. The fault types are a flipped comparison, swapped and/or, an int + 1, a negated `if`, or `return None`. For each one the whole suite runs, and the tests that break are compared with the tests `repomap.py impact <function>` selects. The broken tests are stored in full (`werkzeug/mutbench.json`), so any later memory can be scored again without re-running the suite (`mutbench.py --score mutbench.json MEMORY.json`).

Results on werkzeug (200 faults, about 28 minutes):

| | Memory before the fixture fix | Memory after the fixture fix |
|---|---|---|
| Faults that broke at least one test | 171 of 200 | 171 of 200 |
| Faults where a selected test fails (the lookup would have caught it) | 171 of 171 | 171 of 171 |
| Broken tests that were selected | 2,135 of 2,171 (98.3%) | 2,164 of 2,171 (99.7%) |
| Share of the suite selected, median (mean) | 0.6% (3.8%) | 0.6% (3.9%) |

- **Every fault was caught.** In all 171 faults that break something, at least one selected test fails, while the median lookup selects 6 of 1,003 tests. 29 faults broke nothing (12 of them `int + 1`); those say nothing about the lookup. 5 broke an import, which fails every test, selected ones included.
- **The benchmark found a real gap, now fixed.** The first memory missed 36 broken tests, mostly in routing. Work done in class-, module- or session-scoped setup (`setup_class`, scoped fixtures) runs once, inside the first test that needs it, so the memory credited it to that test only. `TestHostMatching` builds its URL map once in `setup_class`, so a fault in `StateMachineMatcher.add` broke 4 tests the memory said never touched it. The tracer now credits a scoped fixture's lines to every test that uses it. That cut the misses to 7.
- **The last 7 misses are test pollution, not dependencies.** Each missed test passes when run alone against its fault. It fails in the full run only because an earlier test, broken by the fault, left something behind (for example a file left open, which werkzeug's warnings-as-errors setting turns into a failure in a later, unrelated test). A per-test map can't predict these. For each of these 7 faults the selected tests still fail, so the fault is still caught.

Full per-fault scores are in `werkzeug/mutbench-score.txt`.

To make this a public benchmark: run `record` and `mutbench.py` on the other 11 pilot repos and publish the faults and broken tests per repo. Any test-impact tool can then be scored on the same faults and on the real-history set.

## Change impact on werkzeug's real history

There were 54 first-parent commits after the 2026-06-01 snapshot that touched `src/werkzeug`. For each commit C with parent P:

- **Map.** P's test suite is traced on P's code.
- **Ground truth.** P's tests are traced again on C's code. A test counts as affected if any of these holds:
  - it ran a changed line before or after the change;
  - it reached newly added code;
  - it took a different path through unchanged code (line numbers aligned through the diff);
  - its result changed.

  One test that varies between two runs of identical code was excluded.

| Predict from | Recall, any effect (3,286 test × commit pairs) | Recall, result changed (85) | Precision | Share of suite run |
|---|---|---|---|---|
| Changed lines | 99.9% | 83 of 85 | 73% | 8% |
| Changed functions | 100% | 85 of 85 | 24% | 24% |
| Changed files | 100% | 85 of 85 | 19% | 32% |
| Changed functions, map traced once at the snapshot and never refreshed | 89% | 80 of 85 | 51% | 10% |

What this says:

- **For existing tests, a fresh traced map predicts impact almost perfectly.** Selecting tests by changed functions caught every test whose result changed while running a quarter of the suite. Selecting by changed lines ran 8% of the suite and missed 2 of 85.
- **The map goes stale, but slowly.** A map traced once at the snapshot and never refreshed still caught 89% of affected tests (80 of 85 result changes) across five months of history. It fails on code that moved: when `HeaderSet` and `header_property` were moved or renamed, the old map no longer knows the names (`deprecate header_property`: 0 of 123).
- **Callers spread fast.** Following callers up 3 levels reaches a median of 7 modules per commit, and up to 36, because helpers like `cached_property` and `Request.url` sit under everything. In the viewer this is the "Callers" column. A useful "pieces" view probably needs clustering or a depth cut-off, not raw reach.

### Caveats

- **The ground truth comes from the same tracer as the prediction.** "Ran a changed line" is close to the line predictor by construction. The independent checks are the 85 tests whose result changed and the 567 whose path changed; the function map caught all of both.
- **Only existing tests are covered.** Tests that a commit adds can't be predicted from the parent's map. Effects that travel through data or configuration without changing any test's path or result are invisible here.
- **The history numbers predate the fixture fix.** They were traced with the earlier plugin. The fix only adds tests to selections, so it can only raise their recall.
- **One repo, pure Python.** Tracing cost was about 1.4x a normal test run without the call graph and 2x with it.

## Value summaries as agent memory

`query.py` answers questions an agent would otherwise guess at:

```
$ query.py snapshot-map.json fn FloatConverter.to_url
werkzeug/routing/converters.py:FloatConverter.to_url  (line 232, 3 calls)
  value: float×3  [positive×3]  never: zero, negative
$ query.py snapshot-map.json fn Range.range_for_length
  length: int×9  [positive×9]  never: zero, negative
```

Both are places where werkzeug later fixed real bugs: float URLs for whole numbers and small values, and suffix ranges longer than the content. The full `gaps` view lists 375 functions with an argument never tried empty, zero or negative, so on its own it's a long list rather than a pointer. Whether it helps hardening agents find more future bugs is the next experiment.

## The code graph: `repomap graph`

`repomap graph update` keeps `.repomap/graph.db` current. The graph merges two layers: the calls the tests were seen making (trusted), and calls, imports and subclasses read from the source (used only for code no test runs). Since the trusted layer comes from running tests, updating it means re-running tests, and the rules choose how many:

- **Usually:** re-trace only the tests that run the changed files, and re-read just those files' source.
- **Full re-trace** when what the tests run may have shifted everywhere: dependencies changed (`pyproject.toml`, `setup.py`/`.cfg`, `requirements*.txt`, lock files), test setup changed (`conftest.py`, `pytest.ini`, `tox.ini`, anything under a `fixtures/` folder), more than 20% of the package's files changed (`--max-share`), or more than 50 commits passed (`--max-commits`) since the last full trace. `--no-full` only reports that one is due.

`repomap impact --graph` answers from the graph instead of the trace alone. It prints four things:

- **Tests to run:** every test that ran the changed code (the same set as plain `impact`), closest first. `direct` means the test calls the changed function itself; `3 deep` means the changed function sits three calls down.
- **Code that may now behave differently:** found by walking arrows backwards from the change. Each step keeps 90% confidence, an arrow seen only in source counts half, and a call matched by method name alone a little less again. The walk stops below 0.3 (`--cutoff`).
- **Public functions at risk:** affected functions with no `_private` part in their name or path.
- **No test covers:** affected code that no test runs.

`--level class|module|file` rolls the result up. The MCP `impact` tool takes `graph=true` and `level`. For now the graph is opt-in, until the scorecard (codegraph PR 6) shows it does at least as well as plain `impact`.

`repomap graph show` prints how stale the graph is and which functions no test runs. `repomap graph show price_of --level function` lists what uses a function and what it uses, and says whether each arrow was seen in tests or only read from source. `--level class|module|file` rolls the same arrows up. `repomap status` also says when a full re-trace is due.

## The code graph on werkzeug

The code graph (`repomap graph update`, `repomap impact --graph`) was built on werkzeug at the 2026-06-01 snapshot (`1b00618`) and scored with `graphbench.py` and the existing 200 mutbench faults. Raw results: `werkzeug/graphbench.json` (40 new faults) and `werkzeug/graphbench-score.txt`.

**What the graph holds.** 1,318 functions, of which tests run 1,003. The other 261 are known only from the source. 1,706 calls were seen in tests and 1,360 arrows were read from source. Reading the source takes 0.4s and building the graph 2s.

**Cost of recording call order and values.** The plain suite takes 9.5s. Tracing without call order took 27.4s, with call order 28.1s, and with values as well 30.6s. `calls.json` holds 70,345 calls (17 MB). 22 of 992 tests hit the 500-calls-per-test cap.

**Tests: as safe as before, and failures show up sooner.**

- The graph picks the same tests as plain `impact` on all 200 mutbench faults. The one difference it first showed, a property whose getter and setter share a name, was a graph bug and is fixed.
- On this fresh recording both select 2,096 of 2,171 broken tests and catch 170 of 171 faults. The older table above was recorded in a different setup (1,003 tests; here watchdog isn't installed, so 992 run).
- On the 40 new faults both select 490 of 514 broken tests. All 24 misses are dev-server tests, whose code runs in a subprocess the tracer can't see.
- Closest-first ordering helps: run in that order, the first broken test comes at position 3.1 on average, against 7.2 in alphabetical order. It comes sooner on 37 faults, later on 6, and at the same place on the other 122.

**Downstream code: the caller walk is right about callers, but callers are a small part of a bug's reach.** For each of the 40 faults the whole suite was re-traced with values. Every function whose arguments, results or exceptions changed in some test was counted, after dropping what differs between two clean runs anyway (timestamps, temp paths).

| Where the functions that really behaved differently sit | Functions | Listed by the graph |
|---|---|---|
| Callers of the changed function (the direction the graph walks) | 153 | 136 (89%) |
| Functions it calls (it passed them bad arguments) | 147 | not walked |
| Elsewhere: later calls in the same test that read state the fault left behind | 2,902 | not walked |

- Of the 806 callers the graph listed, 670 (83%) did not behave differently. A fault often doesn't change what a caller returns: the caller ignores the bad value, catches it, or the tests never take the path where it matters.
- So the caller list is a fair "who could break" list for a reviewer, but it is not where most of a bug's effects travel. Most of them go through data: the bad value is stored, returned in an object, and read later.
- The per-test call order and values (`calls.json`) already show where each value goes next. Data-flow arrows built from them ("this function's result was later passed to that one") are the natural next step, and they are the "values travelling between parts" view the readable-graphs work wants to show.

## Readable graph views

A graph of who calls whom is correct but hard for a person to read. These views borrow what makes a city learnable: one relationship per picture, places that stay put, fast and slow layers, landmarks, and different ways of moving around. The proposal and the decisions behind them are in [Readable Code Graphs](https://claude.ai/artifact/BVT2bQ8wNkyhnU8KksTMNy). They need the code graph (`repomap graph update`) and are drawn with d3, which ships inside the package so the page works offline.

In `repomap serve`, open **Graph**:

- **Flow** (the view the page opens on). Pick a test and follow its calls as boxes and arrows: each function is a box, further right means deeper in the calls, and an arrow goes from caller to callee. Press Play or Next to step through the calls in order. The arrow in use shows what was passed in (→) and what came back (←), or the exception raised (✕). The panel under the graph shows the current call's values whole, one argument per line, and a list or tuple one item per line, so you can compare what went in with what came back. A list below has every call with its values; click a line or a box to jump to that call, or its ▸ to expand it in place. **Function** finds a function by name and jumps to its first call, switching to the shortest recorded test that calls it when the current one doesn't. The main path is drawn bold: calls that hand work from one file to another (route → view → form, store, page), plus what the test body calls first. Helpers called inside the same file are drawn light. Setup, the calls fixtures make before the test body (like `create_app`) and cleanup after it, gets its own teal colour with dashed outlines instead of joining the main path; recordings made before this change count every call as part of the test. Import-time module code is left out, and nested code (genexprs, lambdas) folds into the function that holds it. The Flask example in `examples/taskboard` shows one request from the form a user filled in to the page sent back. Square-grid views were hard to read in a first try (2026-11-25), so this one comes first. The page uses VS Code's look (Light Modern or Dark Modern, following your system setting): square boxes, the editor's own fonts, the debugger's yellow for the current call, and blue only for links and focus.
- **Overview.** Every function is a cell, laid out by folder and file. The layout depends only on which functions exist, so a cell stays in place while its code changes. Shade the cells by references, by the tests that run them, or by runtime calls. Layers you can turn on: **landmarks** (labelled at every zoom), **untested code** (red and dashed), **calls between functions**, and **fast and slow parts** (changed often, or many dependents and unchanged). **History** sets the git window: the last 12 months by default, longer, or all of it. Switch **Layout** to **Coupling groups** to regroup the cells by which code calls which, across folders. Scroll to zoom and drag to pan.
- **Neighborhood.** Click a function to light the functions that call it and the ones it calls, with a line for each call. The panel shows the values it really saw.
- **Test replay.** Pick a test and press Play (or Next) to step through its calls in the order they ran. The map lights each call and draws a line from caller to callee. A box shows the arguments passed and the value returned, or the exception raised. A call tree below shows the whole run, with time left to right and depth downward. Click a bar to jump to that call. A test cut off by the `--steps` cap says so.
- **Change.** The change graph described above.

The same numbers are available on the command line:

```
repomap graph metrics [KEY] [--since "24 months ago" | --all] [--sort reach|references|dependents|tests|calls|changes] [--json]
repomap graph landmarks [--json]
repomap graph groups [--json]
```

- **references:** distinct functions that call it, plus tests that call it directly.
- **dependents:** functions that reach it through any chain of calls.
- **reach:** distinct functions that run underneath it in the recorded tests. This is how landmarks are ranked, so pipelines (a request dispatcher, `receipt` in shopkit) beat helpers that everything calls (`round_cents`). Functions that tests or package users call directly get a 1.5x boost. Code no test runs falls back to the arrows read from source.
- **tests**, **calls:** tests that run it, and how often the traced suite called it.
- **changes:** commits in the git window that edited its lines, matched by function name at each commit, so it survives line shifts.
- **pace:** `fast` if changed 2+ times in the window. `slow` if unchanged and its dependents are in the top quarter (at least 3). `ordinary` otherwise.

Landmarks can be overridden in `.repomap/landmarks.toml`:

```toml
count  = 8                          # default: 1 per 100 functions, between 5 and 10
pin    = ["werkzeug/routing/map.py:MapAdapter.match"]   # always first, in this order
add    = ["werkzeug/serving.py:run_simple"]             # always included, ranked with the rest
remove = ["werkzeug/_internal.py:_wsgi_encoding_dance"] # never a landmark
```

Coupling groups come from greedy modularity merging (Clauset, Newman and Moore) over the call arrows. It is deterministic, and functions with no calls in or out stay grouped with their file.

Whether these views actually help a newcomer is the [five-question check](https://github.com/AndrewTaoWen/repomap/blob/main/cli/werkzeug/readable-check.md): five werkzeug questions answered with the views and with plain code search.

## Call order and values per test

`record` also saves every package call each test made, in order, to `.repomap/calls.json`. Each row has the function, how deep it was nested, which call made it, a short `repr` of its arguments and return value, and the exception that left it, if any. This lets a test be replayed step by step, from its input to the final result. The code graph (`src/repomap/graph.py`, `.repomap/graph.db`) loads these rows into `test_calls` and `test_runs`.

- A generator expression gets no row of its own (one inside a loop would fill the recording): the calls it makes are rows under the function that runs it.
- `--steps N` keeps at most N rows per test (default 500; `test_runs.truncated` marks tests that hit it). `--steps 0` turns call order off.
- `--no-values` keeps the order but no values; `--repr-len N` sets how much of each value is kept (default 300 characters; lists, dicts and tuples keep up to 20 items). `self`/`cls` keep only their type.
- **Values come from your tests, so they can include secrets from fixtures (tokens, passwords, keys).** `.repomap/` is local data: keep it out of git and don't upload it. Use `--no-values` on suites with real credentials.

`repomap flow` prints the same data for editors (the VS Code extension runs it on demand; nothing stays running). Add `--json` for machine-readable output:

```
repomap flow tests                 # every recorded test and how many calls it made
repomap flow run TEST              # one test's calls in order, with values and where the test body starts
repomap flow functions             # each recorded function's file and lines, and the tests that call it (fewest calls first)
```

## Your own calls: `repomap call`

To follow a function with values no test uses, call it yourself. repomap traces the call the way it traces a test and
saves it in `.repomap/runs.json`; the Flow view lists it first, as "your call":

```
repomap call "taskboard.forms:parse_due('next week', date(2026, 11, 25))"
# parse_due('next week', date(2026, 11, 25)) raised FormError: 'next week' is not a date. ...
repomap call "taskboard.views:create_task(taskboard.store.TaskStore(), {'title': 'Buy milk'}, date.today())"
```

Before the `:` is the module (or its file, `taskboard/forms.py`); after it, any Python expression. The module's names
are in scope, plus its top package and `date`, `datetime` and `timedelta`. It works before `repomap record` and in a
repo with no tests. Runs never count as tests: impact, test picking and metrics only see the suite, and `record` and
`graph update` leave runs alone. Calling the same expression again replaces its run. Like `calls.json`, `runs.json`
holds real values, so keep it local.

### From a recorded test: `repomap call --from`

Some values can't be typed: a store with tasks in it, an open client, `self`. Start from a test that already makes the
call, and change only what you want:

```
repomap call --from tests/test_app.py::test_add_task_shows_on_the_list \
  --function taskboard/views.py:create_task --set "form={'title': 'Walk dog', 'due': 'today'}"
```

repomap re-runs that test up to the call (`--nth N` for a later one), uses your values for the parameters you `--set`
and the test's own objects for the rest, records what the call does, and stops the test there; its fixtures still clean
up. Everything before the call runs for real, like running the test. The suite's recording doesn't change. Functions that
use `super()` or variables of an enclosing function, generators and async functions are refused.

### Whole commands: `repomap trace`

`repomap trace -- CMD` does the same for a Python command: a script (`python scripts/plan_week.py "Buy milk" tomorrow`,
or just `scripts/plan_week.py ...`), a module (`python -m pkg ...`) or an installed Python command such as `flask`. The
command sees its own arguments in `sys.argv`; repomap prints its output and exit code and saves the run as
`run::CMD`, shown in the Flow view as "your command". It keeps the first 2000 calls (`--steps N` to change that).
Programs that aren't Python can't be traced.

## Files

- `pyproject.toml` and `src/repomap/`: the package.
  - `cli.py`: the everyday command (`record`, `impact`, `refresh`, `status`, `serve`, `query`).
  - `query.py`: value summaries, callers, tests for a line, and gaps.
  - `static.py`: dots and arrows read from source (calls, imports, subclasses), the code graph's fallback layer.
  - `recompute.py`: when an update re-traces only changed files' tests and when it re-traces everything.
  - `graph.py`: the code graph in `.repomap/graph.db`: traced arrows as truth, static arrows for untested code, roll-ups, per-test call order.
  - `graphmetrics.py`: per-function references, dependents, reach, tests, calls, git changes and pace (`repomap graph metrics`).
  - `landmarks.py`, `coupling.py`: landmarks ranked by reach with the `.repomap/landmarks.toml` override, and coupling groups.
  - `readable.py`: the readable Graph views' layouts (folders, and coupling groups) and per-cell numbers.
  - `static/d3.min.js`: d3 7.9.0 (ISC licence, `static/d3-LICENSE.txt`), bundled so the page works offline. Exported pages inline it.
  - `mcp_server.py`: `repomap-mcp`.
  - `ui.html`: the page `serve` shows.
  - `_plugin/repomap_trace.py`: the pytest plugin (`-p repomap_trace`, with `REPOMAP_ROOT`, `REPOMAP_OUT` and optional `REPOMAP_EDGES=1`). Only this directory goes on the traced interpreter's path.
- `repomap.py`, `query.py`: run the package from the checkout without installing it.
- `tests/`: CLI, graph, page and MCP server tests on the shopkit example (`python -m pytest cli/tests`). `tests/page_check.js` drives the page in a headless browser and is skipped when node and Playwright aren't installed.
- `werkzeug/readable-check.md`: the five-question check for the readable views.
- `mutbench.py`: the mutation benchmark; `werkzeug/mutbench.json` and `werkzeug/mutbench-score.txt`: its faults, broken tests and scores.
- `graphbench.py`: scorecard for `impact --graph`: injects faults, re-traces with values to find which functions really behaved differently, and scores the graph's downstream list and test ranking against that.
- `werkzeug/graphbench.json`, `werkzeug/graphbench-score.txt`: the 40 faults with the functions that really behaved differently, and the code graph's scores.
- `impact.py`: replays a repo's history and scores the predictors; `build_ui.py`: bundles results for the viewer.
- `werkzeug/`:
  - `impact.json`: per-commit truth and predictions;
  - `snapshot-map.json.gz`: the traced map with values and call graph;
  - `index.html` and `data.json`: the viewer.

## Next

- **Pieces by clustering.** Coupling groups now cluster by calls. Still to check: whether later upstream commits stay inside one group, and whether "changes together" groups (from git) would fit better.
- **More readable views.** These are planned as later stacks: the path between two functions, a change shown on the readable layout, a reading order for a first week, and views for reviewers and agents.
- **Patch impact for agents.** Show an agent's own patch in the viewer before it commits, so a reviewer sees what it reaches.
