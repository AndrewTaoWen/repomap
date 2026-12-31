// Keeping the recording current as you save: after the last save in a burst, 'repomap refresh' and 'repomap graph
// update' run once, and a save made meanwhile queues exactly one more run. VS Code's autosave saves too, so it needs no
// timer of its own. Kept free of the vscode API so it can be tested on its own.
import { execFile } from "child_process";
import { Exec, splitCommand } from "./cli";
import { relativePath } from "./follow";
import { isSourceFile } from "./languages";

/** Refreshing is off, has nothing to do ('idle'), is waiting for saves to stop, is running, or failed. */
export interface RefreshStatus { state: "off" | "idle" | "waiting" | "running" | "failed"; message: string; at?: number }

export const WAIT_MS = 1000;

/** Whether saving this file should refresh: a Python, TypeScript or JavaScript file in the recording's folder,
 *  outside hidden folders, virtualenvs and installed packages (their code isn't the project's). */
export function isProjectFile(root: string, file: string): boolean {
  const rel = relativePath(root, file);
  return Boolean(rel && isSourceFile(rel) &&
    !rel.split("/").slice(0, -1).some(part => part.startsWith(".") || ["venv", "env", "node_modules", "site-packages", "__pycache__"].includes(part)));
}

/** Re-traces the tests that run changed code, then brings the graph up to date. Rejects with what repomap said. */
export async function runRefresh(command: string, cwd: string, exec: Exec = execFile as unknown as Exec): Promise<void> {
  for (const args of [["refresh"], ["graph", "update"]]) await runStep(command, cwd, args, exec);
}

function runStep(command: string, cwd: string, rest: string[], exec: Exec): Promise<void> {
  const [program, ...first] = splitCommand(command);
  return new Promise((resolve, reject) => {
    exec(program, [...first, ...rest], { cwd, maxBuffer: 64 * 1024 * 1024 }, (error, _stdout, stderr) => {
      if (!error) resolve();
      else if ((error as NodeJS.ErrnoException).code === "ENOENT") reject(new Error(`Couldn't find '${program}'. Set 'repomap.command'.`));
      else reject(new Error((stderr || error.message).trim()));
    });
  });
}

export interface Timers { set(action: () => void, ms: number): unknown; clear(timer: unknown): void; now(): number }
const realTimers: Timers = { set: (action, ms) => setTimeout(action, ms), clear: timer => clearTimeout(timer as NodeJS.Timeout), now: Date.now };

/** Turns saves into refresh runs, never two at once. */
export class Refresher {
  status: RefreshStatus = { state: "off", message: "" };
  private timer: unknown;
  private running = false;
  private again = false;
  private on = false;

  constructor(private readonly run: () => Promise<void>, private readonly changed: (status: RefreshStatus) => void,
              private readonly timers: Timers = realTimers) {}

  /** Switch refreshing on or off. Switching it off drops a waiting run; one already running finishes. */
  setOn(on: boolean): void {
    if (this.on === on) return;
    this.on = on;
    this.again = false;
    this.cancel();
    if (!this.running) this.report(on ? "idle" : "off");
  }

  /** A project file was saved. */
  saved(): void {
    if (!this.on) return;
    if (this.running) { this.again = true; return; }
    this.cancel();
    this.timer = this.timers.set(() => { this.timer = undefined; void this.start(); }, WAIT_MS);
    this.report("waiting");
  }

  dispose(): void {
    this.on = this.again = false;
    this.cancel();
  }

  private cancel(): void {
    if (this.timer !== undefined) this.timers.clear(this.timer);
    this.timer = undefined;
  }

  private async start(): Promise<void> {
    this.running = true;
    this.report("running");
    let problem = "";
    try {
      await this.run();
    } catch (error) {
      problem = (error as Error).message || "The refresh failed.";
    }
    this.running = false;
    if (!this.on) { this.report("off"); return; }
    this.report(problem ? "failed" : "idle", problem, this.timers.now());
    if (this.again) { this.again = false; this.saved(); }
  }

  private report(state: RefreshStatus["state"], message = "", at?: number): void {
    this.status = { state, message, at };
    this.changed(this.status);
  }
}
