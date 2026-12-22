"""The TypeScript example (examples/shopkit-ts) and its hand-written answers stay in step. Later PRs check recordings
against 'expected.json', so a test it names that no longer exists, or a function that was renamed, would make those
checks wrong without anyone noticing."""
import json, re, shutil, subprocess
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "shopkit-ts"
EXPECTED = json.loads((EXAMPLE / "expected.json").read_text())


def declared_tests(file):
    """The 'describe::test' names a test file declares, in the order they appear."""
    names, block = [], None
    for line in (EXAMPLE / file).read_text().splitlines():
        describe = re.match(r'describe\("([^"]+)"', line)
        test = re.match(r'\s*test\("([^"]+)"', line)
        if describe:
            block = describe.group(1)
        elif test:
            names.append(f"{block}::{test.group(1)}" if line.startswith("  ") and block else test.group(1))
    return names


def defined_names(file):
    """Every function, method and arrow-function constant a source file defines, as 'Class.method' or 'name'."""
    names, owner = set(), None
    for line in (EXAMPLE / "src" / file).read_text().splitlines():
        cls = re.match(r"export class (\w+)", line)
        method = re.match(r"  (?:private |static )*(\w+)\(", line)
        function = re.match(r"export (?:async )?function (\w+)|export const (\w+) = \(", line)
        if cls:
            owner = cls.group(1)
        elif method and owner:
            names.add(f"{owner}.{method.group(1)}")
        elif function:
            names.add(function.group(1) or function.group(2))
    return names


def test_every_expected_test_exists_and_every_test_is_expected():
    """The 18 tests in expected.json are exactly the 18 tests in the example's test files."""
    declared = {f"tests/{path.name}::{name}" for path in (EXAMPLE / "tests").glob("*.test.ts")
                for name in declared_tests(f"tests/{path.name}")}
    assert set(EXPECTED["tests"]) == declared
    assert len(declared) == 18


def test_every_expected_function_is_defined_in_the_source():
    """Each function key ('shopkit/cart.ts:Cart.add') names a file and a function that file really defines."""
    keys = {key for functions in EXPECTED["tests"].values() for key in functions} | set(EXPECTED["never_run"])
    for key in keys:
        path, name = key.split(":")
        assert name in defined_names(path), key


def test_the_untested_function_is_in_no_test():
    """toCsv is the example's code that no test runs, like to_csv in the Python shopkit."""
    assert all("shopkit/export.ts:toCsv" not in functions for functions in EXPECTED["tests"].values())


@pytest.mark.skipif(not shutil.which("npx") or not (EXAMPLE / "node_modules").exists(),
                    reason="needs Node and 'npm ci' in examples/shopkit-ts")
def test_the_example_passes_under_vitest():
    """The example's own tests pass, so a recording of it starts from a green suite."""
    run = subprocess.run(["npx", "vitest", "run"], cwd=EXAMPLE, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-2000:]
    assert "18 passed" in run.stdout
