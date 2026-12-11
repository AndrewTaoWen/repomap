import * as assert from "assert";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { compiledLensTitle, compiledTwin } from "../src/compiled";

describe("compiled twins", () => {
  let folder: string;
  beforeEach(() => {
    folder = fs.mkdtempSync(path.join(os.tmpdir(), "compiled-"));
    for (const name of ["_row_cy.py", "_row_cy.cpython-313-x86_64-linux-gnu.so", "row.py", "_row_cy_helpers.py"]) {
      fs.writeFileSync(path.join(folder, name), "");
    }
  });

  it("finds the compiled extension built from a .py file", () => {
    assert.strictEqual(compiledTwin(path.join(folder, "_row_cy.py")), "_row_cy.cpython-313-x86_64-linux-gnu.so");
  });

  it("finds nothing for a plain file or one whose name only starts the same", () => {
    assert.strictEqual(compiledTwin(path.join(folder, "row.py")), undefined);
    assert.strictEqual(compiledTwin(path.join(folder, "_row_cy_helpers.py")), undefined);
  });

  it("says in the lens which file the tests run and that edits need a rebuild", () => {
    assert.strictEqual(compiledLensTitle("_row_cy.so"), "compiled: tests run _row_cy.so, not this file · rebuild after editing");
  });
});
