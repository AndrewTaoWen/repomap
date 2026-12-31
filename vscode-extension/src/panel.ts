// The Flow panel beside the terminal. The page inside it (media/host.js) asks for data by message; this side answers
// each message with one 'repomap flow ... --json' run in the folder that holds .repomap. The panel and the editor
// lead each other: the cursor's function is shown in the panel, and double-clicking a box opens its code.
import type { RefreshStatus } from "./refresh";
import { createHash } from "crypto";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { callablesIn } from "./calls";
import { CallablesAnswer, RecordedFunction, RecordedRun, runCall, runCallFrom, runCallables, runFlow } from "./cli";
import { codeLocation, findDefinition, functionAt, relativePath } from "./follow";

import { FORM_QUESTIONS, FormQuestion, Forms } from "./forms";
import { SOURCE_GLOB, definitionFromSpans, isJavaScriptFile } from "./languages";
import { isProjectFile } from "./refresh";
import { repomapCommand } from "./workspace";
import { makeNonce, panelHtml } from "./webview";

type Message =
  | { id: number; type: "tests" | "functions" }
  | { id: number; type: "run"; test: string }
  | { id: number; type: "source"; key: string; test: string | null }
  | ({ id: number } & FormQuestion)
  | { type: "open"; key: string; test: string | null; side?: boolean };

/** A function's code: its file from the recording's folder, its first line (from 1) and the text. */
export interface Source { file: string; start: number; code: string }

export class FlowPanel implements vscode.WebviewViewProvider {
  static readonly viewId = "repomap.flow";
  private view?: vscode.WebviewView;
  private functions = new Map<string, Promise<RecordedFunction[]>>();  // by recording folder
  private functionsFailed = new Set<string>();  // recordings whose function list failed, warned about once
  private runs = new Map<string, Promise<RecordedRun>>();  // by test, for the recording shown
  private callables = new Map<string, Promise<CallablesAnswer>>();  // by folder, file and a hash of its text
  private shown?: string;  // the recording folder the panel's page shows
  private ready = false;
  private opening?: { type: "openFunction"; file: string; name: string };
  private following?: string;
  private refresh: RefreshStatus = { state: "off", message: "" };

  private readonly forms: Forms;

  constructor(private readonly extensionUri: vscode.Uri, private readonly findRoot: (file?: string) => string | undefined,
              memory: vscode.Memento) {
    const folder = () => {
      const root = this.root();
      if (!root) throw new Error("No .repomap recording in this workspace. Run 'repomap record' in your project's root folder.");
      return root;
    };
    const command = () => repomapCommand(folder());
    this.forms = new Forms({
      files: async () => (await vscode.workspace.findFiles(new vscode.RelativePattern(folder(), SOURCE_GLOB), "**/node_modules/**", 3000))
        .filter(uri => isProjectFile(folder(), uri.fsPath)).flatMap(uri => relativePath(folder(), uri.fsPath) ?? []),
      read: async file => {  // as the editor has it, when it is open there
        const at = path.join(folder(), file);
        return vscode.workspace.textDocuments.find(open => open.uri.fsPath === at)?.getText() ?? fs.promises.readFile(at, "utf8");
      },
      callables: async (file, text) => (await this.fileCallables(folder(), file, text)).callables,
      functions: async () => this.recordedFunctions(folder()),
      run: test => this.recordedRun(test),
      call: async spec => runCall(command(), folder(), spec),
      callFrom: async from => runCallFrom(command(), folder(), from),
      show: name => this.showRun(name),
      memory,
    });
  }

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    this.ready = false;
    view.onDidDispose(() => { this.view = undefined; this.ready = false; });
    const media = vscode.Uri.joinPath(this.extensionUri, "media");
    view.webview.onDidReceiveMessage((message: RefreshMessage) => {
      if (message.type === "refreshStatus") this.loaded();
      else if (message.type === "refreshOnSave") void this.switchRefresh(message.on);
    });
    view.webview.options = { enableScripts: true, localResourceRoots: [media] };
    const uri = (name: string) => view.webview.asWebviewUri(vscode.Uri.joinPath(media, name)).toString();
    view.webview.html = panelHtml({
      cspSource: view.webview.cspSource, nonce: makeNonce(),
      d3: uri("d3.min.js"), flowJs: uri("flow.js"), flowCss: uri("flow.css"), panelCss: uri("panel.css"), formJs: uri("form.js"), hostJs: uri("host.js"),
    });
    view.webview.onDidReceiveMessage((message: Message) => 
      message.type === "open" ? this.open(message.key, message.test, message.side) : this.answer(message));
  }

  /** Re-read the recording, e.g. after 'repomap record' or 'repomap graph update' changed .repomap/graph.db. */
  reload(): void {
    this.functions.clear();
    this.runs.clear();
    this.following = undefined;
    this.view?.webview.postMessage({ type: "reload" });
  }

  /** Show whether saving refreshes the recording, and how the last refresh went. */
  showRefresh(status: RefreshStatus): void {
    this.refresh = status;
    this.view?.webview.postMessage({ type: "refresh", status });
  }

  /** The panel's switch: kept in the project's own settings, so other projects stay as they are. */
  private async switchRefresh(on: boolean): Promise<void> {
    try {
      await vscode.workspace.getConfiguration("repomap").update("refreshOnSave", on, vscode.ConfigurationTarget.Workspace);
    } catch (error) {
      vscode.window.showWarningMessage(`repomap: couldn't save the setting: ${(error as Error).message}`);
      this.showRefresh(this.refresh);
    }
  }

  /** Open the panel. */
  async show(): Promise<void> {
    await vscode.commands.executeCommand(`${FlowPanel.viewId}.focus`);
  }

  /** Show the cursor's function in the panel: its first call in the test shown, or in the shortest test that calls
   *  it. Moving inside the same function does nothing, so stepping through its calls isn't interrupted. */
  async follow(document: vscode.TextDocument, line: number): Promise<void> {
    const root = this.root(document.uri.fsPath);
    if (!this.view?.visible || !root) return;
    const file = relativePath(root, document.uri.fsPath);
    if (!file) return;
    const found = functionAt(await this.recordedFunctions(root).catch(() => []), file, line + 1);
    if (!found || found.key === this.following) return;
    this.following = found.key;
    this.view.webview.postMessage({ type: "goTo", key: found.key, tests: found.tests });
  }

  /** Open the panel at a function's first call in the given test (from a lens or a hover link). */
  async showFunction(key: string, test?: string): Promise<void> {
    await this.show();
    const root = this.root();
    if (!root) return;
    const found = (await this.recordedFunctions(root).catch(() => [])).find(f => f.key === key);
    const tests = test ? [test] : found ? found.tests : [];
    this.following = key;
    // a panel opened just now loads its page first; it asks for the tests, then takes this
    setTimeout(() => this.view?.webview.postMessage({ type: "goTo", key, tests, switchTest: Boolean(test) }), this.view ? 0 : 500);
  }

  /** Open the panel with a function in its function form. A panel opened just now gets it once its page has loaded. */
  async openFunction(file: string, name: string): Promise<void> {
    this.opening = { type: "openFunction", file, name };
    await this.show();
    if (this.ready) this.loaded();
  }

  // the page has loaded and listens
  private loaded(): void {
    this.ready = true;
    this.showRefresh(this.refresh);
    if (this.opening) this.view?.webview.postMessage(this.opening);
    this.opening = undefined;
  }

  /** Open the panel on a run you started ('repomap call'), after re-reading the list it was just added to. */
  async showRun(name: string): Promise<void> {
    this.runs.delete(name);
    await this.show();
    this.following = undefined;
    setTimeout(() => this.view?.webview.postMessage({ type: "reload", test: name }), this.view ? 0 : 500);
  }

  /** One test's recorded calls, read once per recording. */
  recordedRun(test: string): Promise<RecordedRun> | undefined {
    const root = this.root();
    if (!root) return undefined;
    if (!this.runs.has(test)) {
      const run = runFlow<RecordedRun>(repomapCommand(root), root, "run", test);
      run.catch(() => this.runs.delete(test));
      this.runs.set(test, run);
    }
    return this.runs.get(test);
  }

  /** What 'repomap callables' says about a file's text: the functions that can be called on their own, and every
   *  function's lines. Asked once per text. For a Python file, a CLI too old to answer is stood in for by the
   *  extension's own reader. */
  fileCallables(root: string, file: string, text: string): Promise<CallablesAnswer> {
    const id = `${root}\0${file}\0${createHash("sha1").update(text).digest("hex")}`;
    let answer = this.callables.get(id);

    if (!answer) {
      answer = runCallables(repomapCommand(root), root, file, text)
        .then(found => ({ ...found, callables: found.callables.map(f => ({ ...f, language: found.language })) }))
        .catch(error => {
          this.callables.delete(id);  // asked again next time
          if (!file.endsWith(".py")) throw error;
          return { language: "python" as const, file, callables: callablesIn(text), functions: [] };
        });
      this.callables.set(id, answer);

      // a text is asked about while it is being edited: keep only the latest answers
      if (this.callables.size > 200) this.callables.delete(this.callables.keys().next().value!);
    }

    return answer;
  }

  /** The recorded functions of one recording, read once (a workspace can hold several recordings). */
  recordedFunctions(root: string): Promise<RecordedFunction[]> {
    let functions = this.functions.get(root);

    if (!functions) {
      functions = runFlow<RecordedFunction[]>(repomapCommand(root), root, "functions");
      functions.catch(error => {
        this.functions.delete(root);  // a failed read is tried again next time
        // without the list there are no lenses, hovers or cursor-follow: say why, once per recording
        if (!this.functionsFailed.has(root)) {
          this.functionsFailed.add(root);
          vscode.window.showWarningMessage(`repomap: couldn't read the recorded functions, so lenses and hovers are off: ${(error as Error).message}`);
        }
      });
      this.functions.set(root, functions);
    }

    return functions;
  }

  /** The recording for a file (by default the active editor's). When it isn't the one the panel shows (you moved to
   *  a file of another recording), the panel switches to it. */
  private root(file?: string): string | undefined {
    const root = this.findRoot(file);

    // Another recording than the one on screen: forget the old one's runs and have the page load the new one.
    if (root && this.shown && root !== this.shown) {
      this.runs.clear();
      this.following = undefined;
      this.view?.webview.postMessage({ type: "reload" });
    }

    this.shown = root ?? this.shown;
    return root;
  }

  /** The file that defines a box's function or test, as the editor has it now (unsaved edits included), and its lines
   *  there. */
  private async locate(root: string, key: string, test: string | null) {
    const where = codeLocation(key, test, await this.recordedFunctions(root));
    if (!where) return undefined;
    const document = await vscode.workspace.openTextDocument(path.join(root, where.file));

    // TypeScript/JavaScript functions are found from the lines the CLI reads for them; Python's from the text here
    const definition = isJavaScriptFile(where.file)
      ? definitionFromSpans((await this.fileCallables(root, where.file, document.getText())).functions, where.qualname, where.near)
      : findDefinition(document.getText(), where.qualname, where.near);
    return { ...where, document, definition };
  }

  /** A box's code for the preview: the function's or test's lines as they are now. */
  private async source(root: string, key: string, test: string | null): Promise<Source> {
    const found = await this.locate(root, key, test);
    if (!found?.definition) throw new Error(`Couldn't find ${found ? `${found.qualname} in ${found.file}` : "its code"}.`);
    const { start, end } = found.definition, document = found.document;
    const code = document.getText(new vscode.Range(start, 0, end - 1, document.lineAt(end - 1).text.length));
    return { file: found.file, start: start + 1, code };
  }

  /** Open a box's code: a function at its first line, or the test at its 'def'; in the next editor group if side. */
  private async open(key: string, test: string | null, side = false): Promise<void> {
    const root = this.root();
    if (!root) return;
    try {
      const found = await this.locate(root, key, test);
      if (!found) return;  // module-level code, or a run you started: nothing to open
      const line = found.definition ? found.definition.start : found.near;
      this.following = key;  // opening it moves the cursor there: don't jump the panel back to its first call
      const position = new vscode.Position(line, 0);
      await vscode.window.showTextDocument(found.document.uri, { selection: new vscode.Range(position, position), preserveFocus: false,
        viewColumn: side ? vscode.ViewColumn.Beside : undefined });
    } catch (error) {
      vscode.window.showWarningMessage(`repomap: couldn't open ${key === "test" ? test : key}: ${(error as Error).message}`);
    }
  }

  private async answer(message: Exclude<Message, { type: "open" }>): Promise<void> {
    if (!message.id) return;  // not a question (the refresh line's messages)
    const root = this.root();
    try {
      if (!root) throw new Error("No .repomap recording in this workspace. In a terminal, from your project's root folder: 'repomap record'.");
      const data = isFormQuestion(message) ? await this.forms.answer(message)
        : message.type === "source" ? await this.source(root, message.key, message.test)
        : message.type === "functions" ? await this.recordedFunctions(root)
        : await runFlow(repomapCommand(root), root, message.type, message.type === "run" ? message.test : undefined);
      this.view?.webview.postMessage({ id: message.id, data });
    } catch (error) {
      this.view?.webview.postMessage({ id: message.id, error: (error as Error).message });
    }
  }
}

function isFormQuestion(message: { type: string }): message is { id: number } & FormQuestion {
  return FORM_QUESTIONS.has(message.type);
}

/** What the refresh line in the panel sends. */
type RefreshMessage = { type: "refreshStatus" } | { type: "refreshOnSave"; on: boolean };
