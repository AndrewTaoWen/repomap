// The recording and the CLI for what you're working on, read from the open folders and the settings. The finding
// itself is in recordings.ts.
import * as path from "path";
import * as vscode from "vscode";
import { commandFor, findRecordings, pickRecording } from "./recordings";

let found: string[] | undefined;

/** Look for recordings again next time (one was made or deleted, or the folders or settings changed). */
export function forgetRecordings(): void {
  found = undefined;
}

function settings() {
  return vscode.workspace.getConfiguration("repomap");
}

/** The recording folders in the open folders: the 'repomap.root' setting when set (absolute, or from the first open
 *  folder), else every folder with a .repomap/graph.db up to a few folders down. */
export function recordings(): string[] {
  const folders = (vscode.workspace.workspaceFolders || []).map(folder => folder.uri.fsPath);
  const chosen = settings().get<string>("root", "").trim();
  if (chosen) return [path.resolve(folders[0] ?? "", chosen)];
  found ??= folders.flatMap(top => findRecordings(top));
  return found;
}

/** The recording for a file (by default the one in the active editor): the closest one around it. */
export function findRecording(file?: string): string | undefined {
  const editor = vscode.window.activeTextEditor?.document;
  return pickRecording(recordings(), file ?? (editor?.uri.scheme === "file" ? editor.uri.fsPath : undefined));
}

/** How to run the CLI for a recording: the 'repomap.command' setting, else the project's virtualenv's repomap. */
export function repomapCommand(root: string): string {
  const top = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(root))?.uri.fsPath;
  return commandFor(settings().get<string>("command", "repomap"), root, top);
}
