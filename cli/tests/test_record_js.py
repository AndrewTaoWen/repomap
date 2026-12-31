"""'repomap record' on a TypeScript project tested with Vitest (examples/shopkit-ts): the recording must match the
example's hand-written answers in expected.json, the same way the Python examples are checked."""
import json, os, shutil, subprocess, sys
from pathlib import Path

import pytest

from conftest import CLI, git

EXAMPLE = CLI / "examples" / "shopkit-ts"
EXPECTED = json.loads((EXAMPLE / "expected.json").read_text())["tests"]

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-ts")


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=True).stdout


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """shopkit-ts in a fresh git repo, recorded with no options: the language and package are found on their own."""
    project = tmp_path_factory.mktemp("ts") / "shopkit-ts"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record")
    return project


def memory_of(project):
    return json.loads((project / ".repomap" / "memory.json").read_text())


def calls_of(project):
    return json.loads((project / ".repomap" / "calls.json").read_text())


def test_the_language_and_package_are_found_without_options(recorded):
    """A Vitest project is recorded as JavaScript with the Vitest runner, with src/shopkit as its package, without
    any flags."""
    memory = memory_of(recorded)
    assert memory["language"] == "javascript"
    assert memory["package"] == "src/shopkit"
    assert memory["runner"] == "vitest"  # so refresh runs the tests with the same runner


def test_every_test_is_recorded_under_its_d4_name(recorded):
    """All 18 tests are in the recording, named 'file::describe::name' like pytest node ids."""
    assert set(memory_of(recorded)["tests_map"]) == set(EXPECTED)


def test_each_test_calls_the_functions_written_down_by_hand(recorded):
    """Each test's recorded calls are the functions expected.json lists. Two known differences: calls made in a
    beforeAll hook belong to no single test (their lines are credited instead, checked below), and expected.json
    leaves out nameless callbacks."""
    calls = calls_of(recorded)
    for test, expected in EXPECTED.items():
        called = {row[3] for row in calls[test]["rows"] if "<anonymous" not in row[3]}
        from_before_all = {"shopkit/catalog.ts:Catalog.add"} if test.startswith("tests/cart.test.ts") else set()
        assert called == set(expected) - from_before_all, test


def test_lines_run_by_a_beforeall_hook_are_credited_to_the_tests_in_its_file(recorded):
    """The Cart tests depend on Catalog.add through beforeAll, so a change to it must pick them, as setup_class
    does in Python."""
    memory = memory_of(recorded)
    from repomap import lines
    for test in [name for name in EXPECTED if name.startswith("tests/cart.test.ts")]:
        assert "shopkit/catalog.ts:8" in lines.lines_of(memory, test), test


def test_an_async_test_keeps_its_calls(recorded):
    """'total with coupon' awaits before it calls total(); its calls still belong to it, under the test."""
    rows = calls_of(recorded)["tests/checkout.test.ts::total with coupon"]["rows"]
    total = next(row for row in rows if row[3] == "shopkit/checkout.ts:total")
    assert total[1] == 1 and total[4]["coupon"]["repr"] == '"HALF"'
    assert total[5] == {"type": "number", "repr": "12"}


def test_the_untested_function_is_never_recorded(recorded):
    """toCsv runs in no test, so the recording must not claim it did."""
    assert "shopkit/export.ts:toCsv" not in memory_of(recorded)["functions"]


def test_the_flow_view_reads_a_js_test(recorded):
    """'repomap flow run' (what the VS Code panel calls) shows a JS test's calls with their values."""
    run = json.loads(repomap(recorded, "flow", "run", "tests/checkout.test.ts::receipt", "--json"))
    receipt = next(row for row in run["rows"] if row["function"] == "shopkit/checkout.ts:receipt")
    assert receipt["args"]["region"]["repr"] == '"NY"'
    assert receipt["ret"]["repr"] == '"book x2\\nTotal: $24.96"'


def test_options_only_pytest_has_stop_with_a_message(recorded):
    """-k is a pytest expression; on a Vitest project it must stop and say so rather than be ignored."""
    run = subprocess.run([sys.executable, "-m", "repomap", "record", "-k", "cart"], cwd=recorded,
                         capture_output=True, text=True, env={"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]})
    assert run.returncode != 0 and "-k only works with Python projects" in run.stderr
