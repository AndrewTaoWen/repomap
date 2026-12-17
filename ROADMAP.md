# Roadmap

repomap's focus is the VS Code extension and the local web view (`repomap serve`). The CLI, the code graph and the MCP server are the engine underneath them. Items are in priority order within each horizon. "Done" points at the write-up.

futurebench, the reward benchmark repomap grew out of, has its own repo and roadmap: [AndrewTaoWen/futurebench](https://github.com/AndrewTaoWen/futurebench).

## Done so far

| Area | What | Where |
|---|---|---|
| Engine | repomap CLI: record, impact, refresh, status, serve | [cli](cli/README.md) |
| Engine | Accuracy on werkzeug history (85/85 at 24% of the suite) and 200 injected faults (171/171 at a median 0.6%) | [cli](cli/README.md) |
| Engine | v0.1 package (`repomap`, `repomap-mcp`), `--json` everywhere, MCP server, Claude Code plugin with the skill | [claude-plugin](claude-plugin/README.md), [mcp-server](docs/mcp-server.md) |
| Engine | Code graph: traced calls as truth with source-read fallback, recompute rules, `impact --graph`, per-test call order and values, graphbench | [cli](cli/README.md#the-code-graph-on-werkzeug) |
| Web view | Map, Impact and Graph pages; readable graph views (Flow, Overview, Neighborhood, Test replay, Change) with whole values, a bold main path and the VS Code look | [cli](cli/README.md#readable-graph-views) |
| Web view | Five-question check on taskboard (2026-11-30): finding functions is fast; values were cut off too short, now fixed | [cli](cli/README.md#readable-graph-views) |
| VS Code | First version: Flow panel that follows the cursor, "N tests run this" lenses, hover values, refresh on save | [vscode-extension](vscode-extension/README.md) |
| VS Code | Your own runs: `repomap call`, "run with values…" from a function or a test's call, `repomap trace -- CMD` | [cli](cli/README.md#your-own-calls-repomap-call) |

## Next (weeks)

1. **Use the VS Code extension on a real project.** Install the `.vsix` and use it day to day, then fix what gets in the way. Then add the impact view for the current diff in the panel, a "run affected tests" command, and gutter marks per line. ([vscode-extension](vscode-extension/README.md))
2. **Make the local web view easier to learn.** A short "how to read this" line with a worked example in the Flow panel. Run the five-question check against an AI agent too: the views versus plain code search. ([cli](cli/README.md#readable-graph-views))
3. **Ship it.** MIT license, the `repomap-tests` pip package and the `repomap-tools.repomap` extension, released from one tag ([docs/releasing.md](docs/releasing.md)). Add a `pytest --repomap` entry point and a versioned JSON schema for `.repomap/` and the `--json` output, so the extension and other tools can rely on it. ([cli](cli/README.md), [mcp-server](docs/mcp-server.md))

## Then (1 to 2 months)

4. **JavaScript and TypeScript support.** A JS/TS tracer so the extension and web view work on JS/TS projects. A separate plan is being worked out now.
5. **GitHub Action.** On each PR: refresh the map from a cached base, run only selected tests, and post the impact graph as a comment. Fall back to the full suite when the map is stale. ([github-action](github-action/README.md))
6. **Data-flow arrows.** On werkzeug only 5% of the functions a fault really changes are its callers, the direction impact walks today. Most effects travel through values that are stored and read later in the same test. Build "result of A was later passed to B" arrows from the per-test call order and values, show them in Flow and Change, and score with graphbench. ([cli](cli/README.md#the-code-graph-on-werkzeug))
7. **Per-commit change graphs.** Record the graph for every commit in a repo's history, as a timeline of how change impact spreads, viewable in the web page.

## Later (bigger bets)

8. **Other languages.** Go after JS/TS.
9. **Public benchmark.** Publish the mutbench faults and real-history impact so any test-impact tool (or model) can be scored on them.
10. **Ideas worth a stub when someone picks them up:**
    - **Test-pollution detector.** mutbench's last misses were order-dependent tests. repomap already sees shared state, so it can flag tests that pass only after others.
    - **Agent memory service.** Serve value summaries and call edges as long-lived memory for coding agents across sessions, refreshed incrementally.
    - **Dead and untested code report.** Functions no test reaches, ranked by how many callers they have.

## Open questions

- How stale can a recording get before the extension or the Action should re-record in full? The werkzeug snapshot map kept 89% recall across 54 commits.
- What should the panel show for a diff: the Change graph, a list of affected tests, or both?
