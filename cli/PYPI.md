# repomap

**Record your tests once. Then see which tests run each function, with what values, and which tests a change needs.** Python 3.12+.

![Lenses in VS Code: 10 tests run this, show flow](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step3-lenses.jpg)

## Start (about 3 minutes)

1. Open a terminal in your project's root folder (where you run `pytest`).
2. Turn on the virtualenv your tests use, then install repomap and pytest into it:
   ```
   source .venv/bin/activate
   pip install "repomap-tests[mcp]" pytest
   ```
3. Record your tests once. repomap runs them and saves what each one called to `.repomap/`:
   ```
   repomap record
   ```
   First it checks, without running anything, that pytest finds your tests. Then it uses the package your tests import (`src/mypkg` or `mypkg`) and says which. If they import several, pass one: `repomap record --package src/mypkg`.
4. Change a function, then ask which tests to re-run:
   ```
   repomap impact
   ```

**Heads up:** recordings keep real test values, which can include secrets. Keep `.repomap/` out of git, or record with `--no-values`.

## Example

On a small to-do app ([taskboard](https://github.com/AndrewTaoWen/repomap/tree/main/cli/examples/taskboard)).

**Record once:**
```
$ repomap record
Using --package src/taskboard (the package your tests import).
Recorded 14 tests, 35 functions, 37 call edges in 2s -> .repomap/memory.json and .repomap/graph.db
```

**What values did a function see?**
```
$ repomap query fn due_label
taskboard/render.py:due_label  (line 28, 26 calls)
  due: datetime.date×18, NoneType×8  [none×8]
  today: datetime.date×26
  -> str×26  [empty×8, nonempty×18]
```

**Edit `due_label`, then ask what it affects:**
```
$ repomap impact
Changed:
  taskboard/render.py:due_label  (10 tests)

Tests that run it: 10 of 14

Run them:
  python -m pytest -q tests/test_app.py::test_mark_done tests/test_render.py::test_due_label ...
```

**Try one call with your own input:**
```
$ repomap call "taskboard.forms:clean_title('  Buy   milk ')"
clean_title('  Buy   milk ') returned 'Buy milk'
```

## What you get

- **Impact:** `repomap impact` lists what your edit touches and the exact tests to re-run
- **Browser view:** `repomap serve --open` shows callers, tests and values
- **VS Code extension:** lenses and hovers above each function (`code --install-extension repomap-tools.repomap`)
- **MCP server:** `repomap-mcp` lets AI agents check impact before editing

## Good to know

- The pip name is `repomap-tests`. The commands and the import are `repomap`.
- Your tests run in your project's own Python (its `.venv` or `venv` if it has one, else this one). It needs pytest.

## Links

- [Demo and docs](https://github.com/AndrewTaoWen/repomap#readme)
- [Command reference](https://github.com/AndrewTaoWen/repomap/tree/main/cli#readme)
- [Issues](https://github.com/AndrewTaoWen/repomap/issues)

MIT license.
