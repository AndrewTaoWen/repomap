import * as assert from "assert";
import { Callable, answerProblem, callFromAnswers, callOutcome, callSpec, callTemplate, callablesIn, changedAnswers, questionsFor, valueAsCode } from "../src/calls";

// shaped like the taskboard example: top-level functions, a class with methods, a nested helper
const SOURCE = `"""Tasks."""
from datetime import date


def parse_due(text, today):
    def helper(x):
        return x
    return helper(text)


async def fetch(url: str, *, timeout: float = 2.0, retries=3, **extra):
    pass


class TaskStore:
    def __init__(self):
        self.tasks = []

    def add(self, title, due=None, priority="normal"):
        return title

    @staticmethod
    def make(
        rows: dict[str, int],
        sort=lambda r: (r, 0),
    ):
        pass

    class Inner:
        def hidden(self):
            pass


def test_add():
    pass
`;

describe("callablesIn", () => {
  const found = callablesIn(SOURCE);

  it("finds top-level functions and methods of top-level classes, at their 'def' line", () => {
    assert.deepStrictEqual(found.map(f => [f.className ?? "", f.name, f.line]),
      [["", "parse_due", 4], ["", "fetch", 10], ["TaskStore", "__init__", 15], ["TaskStore", "add", 18],
       ["TaskStore", "make", 22], ["", "test_add", 33]]);
  });
  it("leaves out nested functions and nested classes' methods", () => {
    assert.ok(!found.some(f => f.name === "helper" || f.name === "hidden"));
  });
  it("lists what a caller passes, keeping defaults, even when the signature spans lines", () => {
    assert.deepStrictEqual(found.find(f => f.name === "fetch")!.params, ["url", "timeout=2.0", "retries=3"]);
    assert.deepStrictEqual(found.find(f => f.name === "make")!.params, ["rows", "sort=lambda r: (r, 0)"]);
    assert.deepStrictEqual(found.find(f => f.name === "__init__")!.params, []);
  });
});

describe("callTemplate", () => {
  const found = callablesIn(SOURCE), named = (name: string) => found.find(f => f.name === name)!;

  it("offers a call with the parameter names to fill in", () => {
    assert.strictEqual(callTemplate(named("parse_due")), "parse_due(text, today)");
  });
  it("makes the object first for a method, and calls the class for its constructor", () => {
    assert.strictEqual(callTemplate(named("add")), "TaskStore().add(title, due=None, priority=\"normal\")");
    assert.strictEqual(callTemplate(named("__init__")), "TaskStore()");
  });
  it("passes parameters after '*' by name", () => {
    const keywordOnly = callablesIn("def f(a, *, b, c=1):\n    pass\n")[0];
    assert.strictEqual(callTemplate(keywordOnly), "f(a, b=b, c=1)");
  });
});

describe("callSpec and callOutcome", () => {
  it("puts the file before the expression, as 'repomap call' takes it", () => {
    assert.strictEqual(callSpec("src/taskboard/forms.py", " parse_due('x', date.today()) "),
      "src/taskboard/forms.py:parse_due('x', date.today())");
  });
  it("says what came back or what was raised", () => {
    assert.strictEqual(callOutcome({ returned: { type: "int", repr: "400" } }), "returned 400");
    assert.strictEqual(callOutcome({ raised: "FormError: 'x' is not a date" }), "raised FormError: 'x' is not a date");
  });
});

describe("valueAsCode", () => {
  const code = (repr: string | null, reprLen?: number) => valueAsCode({ type: "x", repr }, reprLen);

  it("keeps literals as they are, whatever is inside their strings", () => {
    for (const text of ["'......'", "[1, -2.5, None]", "{'a': (True,), 'b': {1, 2}}", "b'x'", "'<b> = it\\'s ... fine'", "1e+20", "set()"]) {
      assert.strictEqual(code(text), text);
    }
  });
  it("writes dates with the names that are in scope", () => {
    assert.strictEqual(code("[datetime.date(2026, 11, 25), datetime.timedelta(days=1)]"), "[date(2026, 11, 25), timedelta(days=1)]");
    assert.strictEqual(code("'datetime.date(1, 1, 1)'"), "'datetime.date(1, 1, 1)'");
  });
  it("has nothing for objects, unknown names, or numbers Python can't read back", () => {
    for (const text of ["<taskboard.store.TaskStore object at 0x10>", "Task(id=1)", "....../XO....", "nan", "[inf]", null]) {
      assert.strictEqual(code(text), undefined);
    }
    assert.strictEqual(valueAsCode(undefined), undefined);
  });
  it("has nothing for a value cut short when it was recorded", () => {
    assert.strictEqual(code("[1, 2, ...]"), undefined);
    assert.strictEqual(code("[1, 2…"), undefined);
    assert.strictEqual(code("'abc...xyz'", 11), undefined);
    assert.strictEqual(code("'abc...xyz'", 12), "'abc...xyz'");
  });
});

describe("questionsFor", () => {
  const found = callablesIn(SOURCE), named = (name: string) => found.find(f => f.name === name)!;

  it("asks for each parameter, with its default and a recorded value when one can be typed", () => {
    assert.deepStrictEqual(questionsFor(named("parse_due"), { text: { type: "str", repr: "'next week'" }, today: { type: "X", repr: "<X>" } }),
      [{ name: "text", value: "'next week'", hint: "a recorded value" }, { name: "today", value: "", hint: "recorded as <X>, which can't be typed" }]);
    assert.deepStrictEqual(questionsFor(named("fetch")).map(q => [q.name, q.default]), [["url", undefined], ["timeout", "2.0"], ["retries", "3"]]);
  });
  it("asks what to call a method on, but not for a constructor or a static method", () => {
    assert.deepStrictEqual(questionsFor(named("add")).map(q => [q.name, q.value]), [["self", "TaskStore()"], ["title", ""], ["due", ""], ["priority", ""]]);
    assert.deepStrictEqual(questionsFor(named("__init__")), []);
    assert.deepStrictEqual(questionsFor(named("make")).map(q => q.name), ["rows", "sort"]);
  });
  it("needs an answer only where there is no default", () => {
    const [url, timeout] = questionsFor(named("fetch"));
    assert.strictEqual(answerProblem(url, " "), "url needs a value");
    assert.strictEqual(answerProblem(url, "'x'"), undefined);
    assert.strictEqual(answerProblem(timeout, ""), undefined);
  });
});

describe("callFromAnswers", () => {
  const found = callablesIn(SOURCE), named = (name: string) => found.find(f => f.name === name)!;
  const only = (source: string) => callablesIn(source)[0];

  it("leaves out defaults, and names what follows one", () => {
    assert.strictEqual(callFromAnswers(named("add"), { self: "TaskStore()", title: "'x'", due: "", priority: "'low'" }), "TaskStore().add('x', priority='low')");
    assert.strictEqual(callFromAnswers(named("fetch"), { url: "'u'", timeout: "", retries: "5" }), "fetch('u', retries=5)");
  });
  it("fills in positional-only defaults that can't be skipped", () => {
    assert.strictEqual(callFromAnswers(only("def f(a, b=1, c=2, /, d=3):\n    pass\n"), { a: "0", c: "9", d: "" }), "f(0, 1, 9)");
  });
  it("calls constructors, class methods and static methods on the class", () => {
    assert.strictEqual(callFromAnswers(named("make"), { rows: "{}" }), "TaskStore.make({})");
    assert.strictEqual(callFromAnswers(named("__init__"), {}), "TaskStore()");
    assert.strictEqual(callFromAnswers(callablesIn("class A:\n    @classmethod\n    def new(cls, n):\n        pass\n")[0], { n: "1" }), "A.new(1)");
  });
  it("brackets an answer that would read as two arguments, and an object that isn't a plain call", () => {
    assert.strictEqual(callFromAnswers(only("def f(a):\n    pass\n"), { a: "1, 2" }), "f((1, 2))");
    assert.strictEqual(callFromAnswers(only("def f(a):\n    pass\n"), { a: "('a, b', [1, 2])" }), "f(('a, b', [1, 2]))");
    assert.strictEqual(callFromAnswers(named("add"), { self: "a or TaskStore()", title: "1" }), "(a or TaskStore()).add(1)");
    assert.strictEqual(callFromAnswers(named("add"), { self: "0", title: "1" }), "(0).add(1)");
  });
});

describe("changedAnswers", () => {
  it("sends only what was changed: an answer left alone or emptied stays the test's own", () => {
    const questions = [{ name: "store", value: "", hint: "" }, { name: "title", value: "'a'", hint: "" }, { name: "due", value: "'b'", hint: "" }, { name: "n", value: "1", hint: "" }];
    assert.deepStrictEqual(changedAnswers(questions, { store: "", title: "'a' ", due: "'c'", n: "" }), ["due='c'"]);
  });
});

// what 'repomap callables' gives for src/shopkit/cart.ts
const CART_ADD: Callable = { name: "add", className: "Cart", line: 11, start: 12, end: 17, receiver: "this", language: "javascript",
  args: [{ name: "sku", kind: "any" }, { name: "qty", default: "1", kind: "any" }], params: ["sku", "qty"],
  template: "new Cart(catalog).add(sku, qty)" };

describe("TypeScript and JavaScript calls", () => {
  it("offers the CLI's call as it is", () => {
    assert.strictEqual(callTemplate(CART_ADD), "new Cart(catalog).add(sku, qty)");
  });
  it("asks for the instance a method is called on, starting from the constructor call", () => {
    assert.deepStrictEqual(questionsFor(CART_ADD, { sku: { type: "string", repr: '"book"' } }).map(q => [q.name, q.value]),
      [["this", "new Cart(catalog)"], ["sku", '"book"'], ["qty", ""]]);
  });
  it("passes arguments by place: an empty one before a given one is undefined, so it takes its default", () => {
    const f: Callable = { ...CART_ADD, name: "price", receiver: "", args: [{ name: "a", default: "1", kind: "any" }, { name: "b", kind: "any" }],
      params: ["a", "b"], template: "Cart.price(a, b)" };
    assert.strictEqual(callFromAnswers(f, { b: "2" }), "Cart.price(undefined, 2)");
  });
  it("calls a method on the instance given, a constructor with 'new', and spreads a rest parameter", () => {
    assert.strictEqual(callFromAnswers(CART_ADD, { this: "cart", sku: '"pen"' }), 'cart.add("pen")');
    assert.strictEqual(callFromAnswers(CART_ADD, { sku: '"pen"', qty: "3" }), '(new Cart(catalog)).add("pen", 3)');
    const make: Callable = { ...CART_ADD, name: "constructor", receiver: "", args: [{ name: "catalog", kind: "any" }], params: ["catalog"] };
    assert.strictEqual(callFromAnswers(make, { catalog: "new Catalog()" }), "new Cart(new Catalog())");
    const sum: Callable = { name: "sum", line: 0, receiver: "", language: "javascript", args: [{ name: "values", kind: "rest" }], params: ["...values"] };
    assert.strictEqual(callFromAnswers(sum, { values: "[1, 2]" }), "sum(...[1, 2])");
  });
  it("types recorded values back in: numbers, strings, booleans and plain objects, but not class instances or cut values", () => {
    const code = (repr: string) => valueAsCode({ type: "x", repr }, 300, "javascript");
    assert.deepStrictEqual([code("2.5"), code('"book"'), code("true"), code("{ sku: 'A', price: 2.5 }"), code("[ 1, 2 ]")],
      ["2.5", '"book"', "true", "{ sku: 'A', price: 2.5 }", "[ 1, 2 ]"]);
    assert.deepStrictEqual([code("Cart { lines: Map(0) {} }"), code("[Function: f]"), code("[ 1, 2, ... 18 more items ]")],
      [undefined, undefined, undefined]);
  });
  it("renders a React component with the props answered, leaving out empty ones so their defaults apply", () => {
    // 'repomap callables' marks components; their args are the props and their template is JSX
    const row: Callable = { name: "LineItem", line: 4, receiver: "", language: "javascript", component: true,
      args: [{ name: "item", kind: "prop" }, { name: "onRemove", kind: "prop" }, { name: "compact", default: "false", kind: "prop" }],
      params: ["item", "onRemove", "compact"], template: "<LineItem item={item} onRemove={onRemove} compact={compact} />" };
    assert.strictEqual(callTemplate(row), "<LineItem item={item} onRemove={onRemove} compact={compact} />");
    assert.strictEqual(callFromAnswers(row, { item: "{ sku: 'C3', qty: 1 }", onRemove: "() => {}" }),
      "<LineItem item={{ sku: 'C3', qty: 1 }} onRemove={() => {}} />");
    assert.deepStrictEqual(questionsFor(row, { item: { type: "Object", repr: "{ sku: 'A1', qty: 2 }" }, onRemove: { type: "function", repr: "ƒ" } })
      .map(q => [q.name, q.value]), [["item", "{ sku: 'A1', qty: 2 }"], ["onRemove", ""], ["compact", ""]]);
  });
});
