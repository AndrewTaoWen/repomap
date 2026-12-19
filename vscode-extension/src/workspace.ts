// The recording and the CLI for what you're working on, read from the open folders and the settings. The finding
// itself is in recordings.ts.
import * as path from "path";
import * as vscode from "vscode";
import { commandFor, findRecordings, pickRecording } from "./recordings";

// The recording folders found in the open folders, kept until something changes (see 'forgetRecordings').
let foundRecordings: string[] | undefined;

/** Look for recordings again next time (one was made or deleted, or the folders or settings changed). */
export function forgetRecordings(): void {
  foundRecordings = undefined;
}

function settings() {
  return vscode.workspace.getConfiguration("repomap");
}

/** The recording folders in the open folders: the 'repomap.root' setting when set (absolute, or from the first open
 *  folder), else every folder with a .repomap/graph.db up to a few folders down. */
export function recordings(): string[] {
  const openFolders = (vscode.workspace.workspaceFolders || []).map(folder => folder.uri.fsPath);

  // The setting wins: a relative path is read from the first open folder.
  const chosenRoot = settings().get<string>("root", "").trim();
  if (chosenRoot) return [path.resolve(openFolders[0] ?? "", chosenRoot)];

  // Otherwise search once, and keep the answer until a recording appears or goes away.
  foundRecordings ??= openFolders.flatMap(openFolder => findRecordings(openFolder));
  return foundRecordings;
}

/** The recording for a file (by default the one in the active editor): the closest one around it. */
export function findRecording(file?: string): string | undefined {
  // With no file given, the file in the active editor (only a file on disk, not an untitled or output editor).
  const activeDocument = vscode.window.activeTextEditor?.document;
  const activeFile = activeDocument?.uri.scheme === "file" ? activeDocument.uri.fsPath : undefined;

  return pickRecording(recordings(), file ?? activeFile);
}

/** How to run the CLI for a recording: the 'repomap.command' setting, else the project's virtualenv's repomap. */
export function repomapCommand(root: string): string {
  // The open folder that holds the recording: the search for a virtualenv stops there.
  const openFolder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(root))?.uri.fsPath;

  return commandFor(settings().get<string>("command", "repomap"), root, openFolder);
}
