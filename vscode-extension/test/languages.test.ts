import * as assert from "assert";
import { codeLanguageOf, definitionFromSpans, isJavaScriptFile, isSourceFile, isTestFile } from "../src/languages";

describe("which files are source, and in which language", () => {
  it("takes TypeScript and JavaScript files, but not type declarations", () => {
    assert.ok(isJavaScriptFile("src/shop/cart.ts") && isJavaScriptFile("src/app.jsx") && isJavaScriptFile("x.mjs"));
    assert.ok(!isJavaScriptFile("src/types.d.ts") && !isJavaScriptFile("src/cart.py"));
  });
  it("counts Python and TypeScript/JavaScript files as source, and nothing else", () => {
    assert.ok(isSourceFile("a.py") && isSourceFile("a.ts") && !isSourceFile("README.md") && !isSourceFile("a.json"));
  });
  it("knows test files in both languages", () => {
    for (const file of ["tests/test_a.py", "src/x_test.py", "conftest.py", "src/cart.test.ts", "src/cart.spec.js", "src/__tests__/a.ts"]) {
      assert.ok(isTestFile(file), file);
    }
    assert.ok(!isTestFile("src/shop/cart.ts") && !isTestFile("src/shop/testing.py"));
  });
  it("shows a TypeScript file's values as TypeScript in a hover, and anything else as Python", () => {
    assert.deepStrictEqual([codeLanguageOf("a.ts"), codeLanguageOf("a.py")], ["typescript", "python"]);
  });
});

describe("definitionFromSpans", () => {
  const spans: Array<[number, number, string]> = [[3, 9, "Cart.add"], [5, 6, "Cart.add.<anonymous:5>"], [20, 22, "Cart.add"]];
  it("finds a function from the lines the CLI gives, counting from 0, its end just past its last line", () => {
    assert.deepStrictEqual(definitionFromSpans(spans, "Cart.add.<anonymous:5>"), { start: 4, def: 4, end: 6 });
  });
  it("takes the one nearest the recorded line when a name is used twice", () => {
    assert.deepStrictEqual(definitionFromSpans(spans, "Cart.add", 18), { start: 19, def: 19, end: 22 });
  });
  it("finds nothing for a name that isn't there", () => {
    assert.strictEqual(definitionFromSpans(spans, "Cart.remove"), undefined);
  });
});
