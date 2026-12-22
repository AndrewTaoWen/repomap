// repomap in VS Code: a Flow panel next to the terminal that follows a test's calls with the values that moved
// between functions. The data comes from the repomap CLI, run on demand; nothing stays running.
import * as vscode from "vscode";
import { CALL_WITH_VALUES, PICK_TEST, RUN_WITH_VALUES, RecordedLenses, SHOW_FUNCTION, pickTest, runWithValuesHere } from "./editor";
import { LANGUAGE_IDS } from "./languages";
import { FlowPanel } from "./panel";
import { Refresher, isProjectFile, runRefresh } from "./refresh";
import { findRecording, forgetRecordings, repomapCommand } from "./workspace";

export function activate(context: vscode.ExtensionContext): void {
  const panel = new FlowPanel(context.extensionUri, findRecording, context.workspaceState);
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(FlowPanel.viewId, panel, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.commands.registerCommand("repomap.showFlow", () => panel.show()),
    vscode.commands.registerCommand("repomap.reload", () => { panel.reload(); lenses.refresh(); }),
  );
  // lenses over recorded functions and values on hover, in Python, TypeScript and JavaScript files
  const lenses = new RecordedLenses(panel, findRecording);
  const sources = LANGUAGE_IDS.map(language => ({ language, scheme: "file" }));
  context.subscriptions.push(
    vscode.languages.registerCodeLensProvider(sources, lenses),
    vscode.languages.registerHoverProvider(sources, lenses),
    vscode.commands.registerCommand(SHOW_FUNCTION, (key: string, test?: string) => panel.showFunction(key, test)),
    vscode.commands.registerCommand(PICK_TEST, (key: string, tests: string[]) => pickTest(panel, key, tests)),
    vscode.commands.registerCommand(CALL_WITH_VALUES, (file: string, name: string) => panel.openFunction(file, name)),
    vscode.commands.registerCommand(RUN_WITH_VALUES, () => runWithValuesHere(panel, findRecording())),
  );
  // the panel follows the cursor to the function it is in (setting repomap.followCursor), a moment after it stops
  let pending: NodeJS.Timeout | undefined;
  context.subscriptions.push(vscode.window.onDidChangeTextEditorSelection(event => {
    if (!vscode.workspace.getConfiguration("repomap").get<boolean>("followCursor", true)) return;
    if (pending) clearTimeout(pending);
    pending = setTimeout(() => panel.follow(event.textEditor.document, event.selections[0].active.line), 250);
  }));
  // with repomap.refreshOnSave, saving a project file re-traces the tests that run it, once the saves stop; the watchers
  // below then reload the panel
  const setting = <T>(name: string, fallback: T) => vscode.workspace.getConfiguration("repomap").get<T>(name, fallback);
  const refresher = new Refresher(async () => {
    const root = findRecording();
    if (root) await runRefresh(repomapCommand(root), root);
  }, status => panel.showRefresh(status));
  const followSetting = () => refresher.setOn(setting("refreshOnSave", false));
  followSetting();
  context.subscriptions.push(refresher,
    vscode.workspace.onDidChangeConfiguration(event => {
      if (event.affectsConfiguration("repomap.refreshOnSave")) followSetting();
      if (event.affectsConfiguration("repomap.root")) { forgetRecordings(); panel.reload(); lenses.refresh(); }
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(() => { forgetRecordings(); panel.reload(); lenses.refresh(); }),
    vscode.workspace.onDidSaveTextDocument(document => {
      const root = findRecording(document.uri.fsPath);
      if (root && isProjectFile(root, document.uri.fsPath)) refresher.saved();
    }));
  // a new recording (repomap record / graph update) or a new run (repomap call in a terminal) reloads the panel
  for (const pattern of ["**/.repomap/graph.db", "**/.repomap/runs.json"]) {
    const watcher = vscode.workspace.createFileSystemWatcher(pattern);
    watcher.onDidChange(() => { panel.reload(); lenses.refresh(); });
    watcher.onDidCreate(() => { forgetRecordings(); panel.reload(); lenses.refresh(); });
    watcher.onDidDelete(() => { forgetRecordings(); panel.reload(); lenses.refresh(); });
    context.subscriptions.push(watcher);
  }
}

export function deactivate(): void {}
