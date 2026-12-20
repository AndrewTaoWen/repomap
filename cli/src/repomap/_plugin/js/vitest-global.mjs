// Vitest global setup added by 'repomap record': runs once, in Vitest's main process. When every test file is done,
// it merges what each one recorded into the single file repomap reads (REPOMAP_OUT).
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { mergeOutputs } from "./repomap-js.mjs";

export default function setup() {
  const pieces = process.env.REPOMAP_PIECES;
  rmSync(pieces, { recursive: true, force: true });
  mkdirSync(pieces, { recursive: true });

  return () => {
    const outputs = readdirSync(pieces).filter(name => name.endsWith(".json"))
      .map(name => JSON.parse(readFileSync(path.join(pieces, name), "utf8")));
    writeFileSync(process.env.REPOMAP_OUT, JSON.stringify(mergeOutputs(outputs)));
  };
}
