"""'repomap callables FILE': the functions in a file that 'repomap call' can call on their own, and the call to
offer for each. The VS Code extension asks this instead of reading the language itself, so each language's rules
live in one place (docs/typescript-design.md, D11). Python is read with 'ast', TypeScript/JavaScript with the bundled
TypeScript reader."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI
from repomap.lang import javascript, python

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")

PYTHON = '''import datetime

def parse_due(text, today=None, *, strict=False, **options):
    def helper():
        pass
    return text

class TaskStore:
    def __init__(self, path):
        self.path = path

    def add(self, title, due=None):
        pass

    @staticmethod
    def make(name, /, size):
        pass

    @classmethod
    def load(cls, path):
        pass
'''

TYPESCRIPT = '''export class Cart {
  constructor(catalog: Catalog) {}
  add(sku: string, qty = 1): void {}
  static empty(): Cart { return new Cart(new Catalog()); }
  private secret() {}
  #hidden() {}
  get size() { return 0; }
}

export function roundCents(amount: number): number {
  return Math.round(amount * 100) / 100;
}

export const total = async ({ lines }: Order, rate?: number, ...extras: number[]) => 0;
'''


def by_name(found):
    """The callables by the name the recording uses: 'Class.name', or 'name' for a function."""
    return {(f"{entry['className']}." if entry.get("className") else "") + entry["name"]: entry for entry in found}


def test_python_functions_and_methods_with_the_call_to_offer():
    """Top-level functions and the methods of top-level classes are listed; nested functions are not. Each gets the
    call the editor offers, with defaults filled in and keyword-only parameters passed by name."""
    found = by_name(python.callables(PYTHON))

    assert list(found) == ["parse_due", "TaskStore.__init__", "TaskStore.add", "TaskStore.make", "TaskStore.load"]
    assert found["parse_due"]["template"] == "parse_due(text, today=None, strict=False)"
    assert found["TaskStore.__init__"]["template"] == "TaskStore(path)"
    assert found["TaskStore.add"]["template"] == "TaskStore().add(title, due=None)"
    assert (found["parse_due"]["line"], found["parse_due"]["start"], found["parse_due"]["end"]) == (2, 3, 6)


def test_python_receivers_and_kinds_of_parameters():
    """'self' and 'cls' are what a method is called on, not values to ask for; a static method has neither.
    Parameters before '/' can only be passed by place, those after '*' only by name."""
    found = by_name(python.callables(PYTHON))

    assert [found[name]["receiver"] for name in ("TaskStore.add", "TaskStore.make", "TaskStore.load")] == ["self", "", "cls"]
    assert found["TaskStore.make"]["args"] == [{"name": "name", "kind": "positional"}, {"name": "size", "kind": "any"}]
    assert found["parse_due"]["args"][-1] == {"name": "strict", "default": "False", "kind": "keyword"}


def test_python_that_doesnt_parse_has_no_callables():
    """Half-typed code lists nothing rather than failing."""
    assert python.callables("def broken(:\n") == []


@needs_node
def test_typescript_classes_functions_and_stored_arrows():
    """A class gives its constructor ('new Cart(catalog)'), its methods (called on a new instance) and its static
    methods (called on the class). Private members, '#' members and getters are left out. A function stored in a
    variable is listed under the variable's name, as the recording keys it."""
    found = by_name(javascript.callables(TYPESCRIPT, "cart.ts"))

    assert list(found) == ["Cart.constructor", "Cart.add", "Cart.empty", "roundCents", "total"]
    assert found["Cart.constructor"]["template"] == "new Cart(catalog)"
    assert found["Cart.add"]["template"] == "new Cart(catalog).add(sku, qty)"
    assert found["Cart.add"]["receiver"] == "this"
    assert found["Cart.empty"]["template"] == "Cart.empty()"
    assert found["roundCents"]["template"] == "roundCents(amount)"


@needs_node
def test_typescript_parameters():
    """A destructured parameter gets a placeholder name, an optional one defaults to undefined, and a rest
    parameter is marked so the call spreads it."""
    found = by_name(javascript.callables(TYPESCRIPT, "cart.ts"))

    assert found["total"]["args"] == [{"name": "arg1", "kind": "any"}, {"name": "rate", "default": "undefined", "kind": "any"},
                                      {"name": "extras", "kind": "rest"}]
    assert found["total"]["template"] == "total(arg1, rate, ...extras)"
    assert found["Cart.add"]["args"][1] == {"name": "qty", "default": "1", "kind": "any"}


def repomap(cwd, *args, stdin=None):
    """Run the CLI the way the extension does, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True, env=env,
                          input=stdin)


@needs_node
def test_the_command_says_the_language_and_reads_unsaved_text(tmp_path):
    """The editor passes the file's name and, with --stdin, the text it has open, saved or not; the answer names the
    language, picked from the file's extension."""
    done = repomap(tmp_path, "callables", "src/money.ts", "--stdin", "--json", stdin=TYPESCRIPT)

    assert done.returncode == 0, done.stderr
    answer = json.loads(done.stdout)
    assert answer["language"] == "javascript"
    assert [entry["name"] for entry in answer["callables"]][:2] == ["constructor", "add"]
    assert answer["functions"][0] == [2, 2, "Cart.constructor"]

    (tmp_path / "forms.py").write_text(PYTHON)
    answer = json.loads(repomap(tmp_path, "callables", "forms.py", "--json").stdout)
    assert answer["language"] == "python" and answer["callables"][0]["name"] == "parse_due"


def test_a_missing_file_stops_with_a_message(tmp_path):
    """A wrong path says so, instead of a Python traceback."""
    done = repomap(tmp_path, "callables", "nope.py")

    assert done.returncode != 0
    assert "no file nope.py" in done.stderr
