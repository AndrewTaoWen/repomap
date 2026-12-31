"""'repomap record', 'impact' and 'refresh' on a TypeScript project tested with Mocha (examples/shopkit-mocha): the
same code and tests as the Vitest example, so the recording must match the same hand-written expected.json."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI, git

EXAMPLE = CLI / "examples" / "shopkit-mocha"
EXPECTED = json.loads((EXAMPLE / "expected.json").read_text())["tests"]

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-mocha")


def repomap(cwd, *args, check=True):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=check)


def copy_of_example(folder):
    """shopkit-mocha in a fresh git repo under 'folder', sharing the example's installed packages."""
    project = folder / "shopkit-mocha"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    return project


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """shopkit-mocha recorded with no options: the language, runner and package are found on their own."""
    project = copy_of_example(tmp_path_factory.mktemp("mocha"))
    repomap(project, "record")
    return project


def memory_of(project):
    return json.loads((project / ".repomap" / "memory.json").read_text())


def test_the_runner_is_found_from_package_json(recorded):
    """A project that lists mocha in package.json is recorded as JavaScript with the Mocha runner."""
    memory = memory_of(recorded)
    assert (memory["language"], memory["runner"], memory["package"]) == ("javascript", "mocha", "src/shopkit")


def test_each_test_calls_the_functions_written_down_by_hand(recorded):
    """The same check as for Vitest, against the same expected.json: the load hook (on require, where Mocha loads tsx's
    CommonJS output), tsx's source maps and Mocha's root hooks give the same calls. Catalog.add runs in a beforeAll, so it is in no test's calls."""
    calls = json.loads((recorded / ".repomap" / "calls.json").read_text())
    assert set(calls) == set(EXPECTED)
    for test, expected in EXPECTED.items():
        called = {row[3] for row in calls[test]["rows"] if "<anonymous" not in row[3]}
        from_before_all = {"shopkit/catalog.ts:Catalog.add"} if test.startswith("tests/cart.test.ts") else set()
        assert called == set(expected) - from_before_all, test


def test_lines_run_by_a_beforeall_hook_are_credited_to_the_tests_in_its_file(recorded):
    """The Cart tests depend on Catalog.add through beforeAll, so a change to it must pick them."""
    from repomap import lines
    memory = memory_of(recorded)
    for test in [name for name in EXPECTED if name.startswith("tests/cart.test.ts")]:
        assert "shopkit/catalog.ts:8" in lines.lines_of(memory, test), test


def test_the_printed_mocha_command_runs_exactly_the_selected_tests(recorded):
    """impact's 'Run them' line is a Mocha command; pasted, it runs the 7 tests that call Cart.add and no others."""
    printed = repomap(recorded, "impact", "Cart.add").stdout.strip().splitlines()[-1].strip()
    assert printed.startswith("npx mocha ")

    command = printed.replace("npx mocha", f"node {recorded / 'node_modules/mocha/bin/mocha.js'}", 1)
    run = subprocess.run(command, shell=True, cwd=recorded, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-2000:]
    assert "7 passing" in run.stdout and "failing" not in run.stdout


def test_refresh_re_runs_only_the_tests_of_the_changed_function(tmp_path):
    """After an edit inside roundCents, refresh re-traces its 6 tests (of 18) with Mocha."""
    project = copy_of_example(tmp_path)
    repomap(project, "record")
    money = project / "src" / "shopkit" / "money.ts"
    money.write_text(money.read_text().replace("Math.round(Number(", "Math.round(1 * Number("))

    refreshed = json.loads(repomap(project, "refresh", "--json").stdout)

    assert refreshed["retraced"] == 6
    assert len(memory_of(project)["tests_map"]) == 18


def test_a_failing_test_is_recorded_as_failing(tmp_path):
    """Mocha exits with the number of failed tests; a failing test must still be recorded, with its outcome."""
    project = copy_of_example(tmp_path)
    test_file = project / "tests" / "money.test.ts"
    test_file.write_text(test_file.read_text().replace('"$1,234.50"', '"$9.99"', 1))

    repomap(project, "record")

    outcomes = {test: entry.get("outcome") for test, entry in memory_of(project)["tests_map"].items()}
    assert outcomes["tests/money.test.ts::format usd"] == "fail"
    assert outcomes["tests/money.test.ts::format eur"] == "pass"
