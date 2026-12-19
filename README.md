<img src="docs/logo/repomap.svg" width="64" height="64" alt="repomap logo: a call graph with one test's path lit up">

# repomap

**See which tests run each function, and with what values.** Python 3.12+, pytest.

![Lenses above a function: 10 tests run this, show flow](docs/demo/step3-lenses.jpg)

## Try it on your project (about 3 minutes)

1. Open a terminal in your project's root folder (where you run `pytest`).
2. Turn on the virtualenv your tests use:
   ```
   source .venv/bin/activate
   ```
3. Install repomap and pytest into it:
   ```
   pip install repomap-tests pytest
   ```
4. Record your tests once. repomap runs them and saves what each one called to `.repomap/`:
   ```
   repomap record
   ```
   First it checks, without running anything, that pytest finds your tests. Then it uses the package your tests import (`src/mypkg` or `mypkg`) and says which. If they import several, pass one: `repomap record --package src/mypkg`.
5. Install the VS Code extension and open the same folder:
   ```
   code --install-extension repomap-tools.repomap
   code .
   ```

Done: each function now shows "N tests run this". Click it to step through a test's calls.

## One use case: you changed a function

Ask which tests to re-run:

```
$ repomap impact
Changed:
  taskboard/render.py:due_label  (10 tests)

Tests that run it: 10 of 14
Run them:
  python -m pytest -q tests/test_app.py::test_mark_done tests/test_render.py::test_due_label ...
```

**Heads up:** recordings keep real test values, which can include secrets. Keep `.repomap/` out of git.

## More

- [Guide](docs/guide.md): setup in detail, a 5-minute demo, results, other ways to use it
- [Command reference](cli/README.md)
- [Roadmap](ROADMAP.md)

MIT license.
