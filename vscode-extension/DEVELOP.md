# Developing the repomap VS Code extension

The Marketplace page is README.md; this file is for building and changing the extension.

## How it gets its data

Nothing stays running. Each question is one short run of the repomap CLI against the recording in `.repomap/`:

- `repomap flow tests --json` for the test picker,
- `repomap flow run TEST --json` for one test's calls and values,
- `repomap flow functions --json` for the Function box,
- `repomap call FILE:EXPRESSION --json` for "run with values…", or `repomap call --from TEST` when it starts from a test.

When `.repomap/graph.db` or `.repomap/runs.json` changes (after `repomap record`, `repomap graph update` or a
`repomap call` in a terminal), the panel reloads.

## Build and install from source

```
cd vscode-extension
npm install
npm run package          # makes repomap-0.1.7.vsix
code --install-extension repomap-0.1.7.vsix
```

Or open this folder in VS Code and press F5 to start a window with the extension loaded.
Open a recorded project, then **Repomap: Show flow** from the command palette (or the Repomap tab in the panel).

If repomap isn't on your `PATH`, set **repomap.command**, e.g. `python -m repomap` or
`/path/to/.venv/bin/repomap`.

## Develop

`npm test` copies the shared Flow files into `media/`, compiles, and runs the unit tests (the CLI runner and the
panel page). `media/flow.js`, `media/flow.css` and `media/d3.min.js` are copies: edit them in
`cli/src/repomap/static/`.

