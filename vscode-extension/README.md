# Pytest Code Graph (repomap for VS Code)

**See which tests run each function, and with what values, beside your code.**

## Start (about 3 minutes)

The extension shows a recording made by the repomap command line tool:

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
5. Open that folder in VS Code, or any folder above it. Lenses appear above each tested function.

It finds `.repomap/` up to 4 folders down, and uses your project's `.venv` or `venv` repomap.

Needs VS Code 1.94+ and Python 3.12+. Also on Open VSX.

TypeScript or JavaScript project? Same steps, in a project whose tests run with Vitest, Jest, Mocha or `node --test`: `repomap record` finds the runner in `package.json`. Needs Node 20.6+ (22.15+ for Mocha and `node --test`).

## What you get

- **Lenses.** "10 tests run this" and "show flow" above each function.

  ![Lenses above a function: 10 tests run this, show flow](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step3-lenses.jpg)
- **Hover values.** Hover a `def` line: what its first recorded call got and returned.

  ![Hover showing a call's arguments and return value](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step4-hover.jpg)
- **Flow panel.** One test's calls as boxes and arrows, with values. It follows your cursor.

  ![Flow panel stepping through one test](https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/docs/demo/step5-flow-panel.jpg)
- **Run with values.** Re-run a function with your own values.
- **Refresh on save** (off by default). Re-runs only the tests that touch saved files.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `repomap.root` | found | The folder with `.repomap/`, e.g. `cli`. Empty: the closest one around the file you're in. |
| `repomap.command` | `repomap` | How to run the CLI. Left as is: your project's `.venv`/`venv` repomap, else the one on PATH. |
| `repomap.followCursor` | on | The panel jumps to the function under the cursor. |
| `repomap.refreshOnSave` | off | Re-trace the tests that run a saved file. Runs your tests without asking. |
| `repomap.codeLens` | on | The lenses above functions. |

## Privacy

Recorded values can include secrets. They stay on your machine: nothing loads from the network.

More: [repomap on GitHub](https://github.com/AndrewTaoWen/repomap) · [build and develop](https://github.com/AndrewTaoWen/repomap/blob/main/vscode-extension/DEVELOP.md)
