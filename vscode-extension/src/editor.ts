// In the editor itself: a lens over each recorded function ("3 tests run this · show flow"), "run with values…" over
// every function you can call on its own, and, on a recorded function's 'def' line, a hover with the values its
// first recorded call took and gave back.
import * as vscode from "vscode";
import { callTemplate } from "./calls";
import { compiledLensTitle, compiledTwin } from "./compiled";
import { findDefinition, functionAt, relativePath } from "./follow";
import { LANGUAGE_IDS } from "./languages";
import { FlowPanel } from "./panel";
import { nameOf } from "./prompts";
import { hoverMarkdown, testsLensTitle, testsLensTooltip } from "./values";

export const SHOW_FUNCTION = "repomap.showFunction";
export const PICK_TEST = "repomap.pickTest";
export const CALL_WITH_VALUES = "repomap.callWithValues";
export const RUN_WITH_VALUES = "repomap.runWithValues";

export class RecordedLenses implements vscode.CodeLensProvider, vscode.HoverProvider {
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChangeCodeLenses = this.changed.event;

  constructor(private readonly panel: FlowPanel, private readonly root: (file?: string) => string | undefined) {}

  /** A new recording: lenses are worked out again. */
  refresh(): void {
    this.changed.fire();
  }

  private async functionsIn(document: vscode.TextDocument) {
    const root = this.root(document.uri.fsPath);
    const file = root && relativePath(root, document.uri.fsPath);
    if (!root || !file) return { file: undefined, functions: [] };
    return { file, functions: await this.panel.recordedFunctions(root).catch(() => []) };
  }

  async provideCodeLenses(document: vscode.TextDocument): Promise<vscode.CodeLens[]> {
    if (!vscode.workspace.getConfiguration("repomap").get<boolean>("codeLens", true)) return [];
    const { file, functions } = await this.functionsIn(document);
    const lenses: vscode.CodeLens[] = [];
    const twin = file ? compiledTwin(document.uri.fsPath) : undefined;
    if (twin) {  // the tests run the compiled copy, so this file's functions have no recorded tests
      lenses.push(new vscode.CodeLens(new vscode.Range(0, 0, 0, 0), { title: compiledLensTitle(twin), command: "",
        tooltip: `Python imports ${twin}, built from this file. Rebuild it (for example 'pip install -e .') after editing.` }));
    }
    const root = this.root(document.uri.fsPath);
    if (file && root) {  // any top-level function or method can be called with values you choose, tested or not
      const callables = (await this.panel.fileCallables(root, file, document.getText()).catch(() => undefined))?.callables ?? [];
      for (const f of callables.filter(f => !f.name.startsWith("test_"))) {  // not the tests themselves
        const range = new vscode.Range(f.line, 0, f.line, 0);
        lenses.push(new vscode.CodeLens(range, { title: "run with values…", command: CALL_WITH_VALUES, arguments: [file, nameOf(f)],
          tooltip: "Call this function with values you choose, and follow the call in the Flow panel" }));
      }
    }
    for (const f of functions) {
      if (f.path !== file) continue;
      const range = new vscode.Range(f.start - 1, 0, f.start - 1, 0);
      lenses.push(new vscode.CodeLens(range, { title: testsLensTitle(f), command: PICK_TEST, arguments: [f.key, f.tests], tooltip: testsLensTooltip(f) }));
      lenses.push(new vscode.CodeLens(range, { title: "show flow", command: SHOW_FUNCTION, arguments: [f.key, f.tests[0]], tooltip: `Its first call in ${f.tests[0]}` }));
    }
    return lenses;
  }

  async provideHover(document: vscode.TextDocument, position: vscode.Position): Promise<vscode.Hover | undefined> {
    const { file, functions } = await this.functionsIn(document);
    const found = file ? functionAt(functions, file, position.line + 1) : undefined;
    if (!found || found.start !== position.line + 1) return undefined;  // only on the 'def' line
    const run = await this.panel.recordedRun(found.tests[0])?.catch(() => undefined);
    const text = run && hoverMarkdown(found, run, SHOW_FUNCTION);
    if (!text) return undefined;
    const markdown = new vscode.MarkdownString(text);
    markdown.isTrusted = { enabledCommands: [SHOW_FUNCTION] };
    return new vscode.Hover(markdown);
  }
}

/** The lens "N tests run this": pick one, and the panel shows the function's first call in it. */
export async function pickTest(panel: FlowPanel, key: string, tests: string[]): Promise<void> {
  const picked = await vscode.window.showQuickPick(tests.map(test => ({ label: test.split("::").slice(1).join("::"), description: test.split("::")[0], test })),
    { placeHolder: "Follow which test through this function? (fewest calls first)" });
  if (picked) await panel.showFunction(key, picked.test);
}

/** The command: the function the cursor is in, or one picked from the file. */
export async function runWithValuesHere(panel: FlowPanel, root: string | undefined): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  const file = root && editor && LANGUAGE_IDS.includes(editor.document.languageId) ? relativePath(root, editor.document.uri.fsPath) : undefined;
  if (!editor || !root || !file) {
    vscode.window.showWarningMessage("repomap: open a Python, TypeScript or JavaScript file of the recorded project first.");
    return;
  }
  const text = editor.document.getText(), line = editor.selection.active.line;
  let functions;
  try {
    functions = (await panel.fileCallables(root, file, text)).callables.filter(f => !f.name.startsWith("test_"));
  } catch (error) {
    vscode.window.showWarningMessage(`repomap: ${(error as Error).message}`);
    return;
  }

  // the function the cursor is in: its lines from the CLI, or found in the text for an older CLI's Python
  const here = functions.find(f => {
    const found = f.start !== undefined && f.end !== undefined ? { start: f.start - 1, end: f.end } : findDefinition(text, nameOf(f), f.line);
    return found && found.start <= line && line < found.end;
  });
  const f = here ?? (await vscode.window.showQuickPick(functions.map(f => ({ label: nameOf(f), description: callTemplate(f), f })),
    { placeHolder: "Run which function?" }))?.f;
  if (f) await panel.openFunction(file, nameOf(f));
}
