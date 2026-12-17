# Pytest Flow Graph (repomap for VS Code)

**Turn pytest runs into a call graph. See which tests run each function, and with what values, beside your code.**

## Start (about 2 minutes)

1. Install the CLI: `pip install repomap-tests`
2. Record your tests once, in your project:
   ```
   repomap record
   repomap graph update
   ```
3. Open the project in VS Code. Lenses appear above each tested function.

Needs VS Code 1.94+ and Python 3.12+. Cursor and VSCodium: same name on Open VSX.

## What you get

- **Lenses.** "10 tests run this" (pick one to follow) and "show flow" above each function.

  ![Lenses above a function: 10 tests run this, show flow](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step3-lenses.jpg)
- **Hover values.** Hover a `def` line: the values its first recorded call took, and what came back or was raised.

  ![Hover showing a call's arguments and return value](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step4-hover.jpg)
- **Flow panel.** One test's calls as boxes and arrows, with the values that went in and came back. It follows your cursor; double-click a box to open its code.

  ![Flow panel stepping through one test](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step5-flow-panel.jpg)
- **Run with values.** Re-run any function with values you choose, from a test's call or from scratch.
- **Refresh on save** (off by default). Re-runs only the tests that touch the files you saved.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `repomap.command` | `repomap` | How to run the CLI, e.g. `python -m repomap` or a virtualenv's `repomap`. |
| `repomap.followCursor` | on | The panel jumps to the function under the cursor. |
| `repomap.refreshOnSave` | off | After a save, re-trace the tests that run the changed files. Runs your tests without asking. |
| `repomap.codeLens` | on | "N tests run this · show flow" and "run with values…" above functions. |

## Privacy

Recorded values can include secrets from test fixtures. They stay on your machine: the extension only reads `.repomap/` and loads nothing from the network.

More: [repomap on GitHub](https://github.com/AndrewTaoWen/repomap) · [build and develop](https://github.com/AndrewTaoWen/repomap/blob/main/vscode-extension/DEVELOP.md)
