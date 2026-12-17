# repomap

**Record your tests once. Then see which tests run each function, with what values, and which tests a change needs.** Python 3.12+.

![Lenses in VS Code: 10 tests run this, show flow](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step3-lenses.jpg)

## Start (about 2 minutes)

1. Install:
   ```
   pip install "repomap-tests[mcp]"
   ```
2. Record your tests once:
   ```
   cd path/to/your/project
   repomap record --package src/mypkg
   ```
3. Ask what an edit affects:
   ```
   repomap impact
   ```

**Heads up:** recordings keep real test values, which can include secrets. Keep `.repomap/` out of git, or record with `--no-values`.

## What you get

- **Impact:** `repomap impact` lists what your edit touches and the exact tests to re-run
- **Browser view:** `repomap serve --open` shows callers, tests and values
- **VS Code extension:** lenses and hovers above each function (`code --install-extension andrewtaowen.repomap`)
- **MCP server:** `repomap-mcp` lets AI agents check impact before editing
- **JSON:** add `--json` to any command

## Good to know

- The pip name is `repomap-tests`. The commands and the import are `repomap`.
- No dependencies, except the MCP SDK for `[mcp]`.
- Your tests run in your project's own Python (its `.venv` if it has one), which needs pytest.

## Links

- [Demo and docs](https://github.com/AndrewTaoWen/repomap#readme)
- [Command reference](https://github.com/AndrewTaoWen/repomap/tree/main/cli#readme)
- [Issues](https://github.com/AndrewTaoWen/repomap/issues)

MIT license.
