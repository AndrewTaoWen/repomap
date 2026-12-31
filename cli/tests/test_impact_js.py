"""'repomap impact' and 'repomap refresh' on a TypeScript project (examples/shopkit-ts): a changed .ts line is
turned into the function around it, the tests that run it are found, and refresh re-runs only those under Vitest."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI, git

EXAMPLE = CLI / "examples" / "shopkit-ts"

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-ts")

# the tests that call roundCents, directly or through total, taxFor and receipt (see expected.json). The format tests
# import money.ts too but never run roundCents: declaring it when the module loads runs none of its lines.
RUN_ROUND_CENTS = {"tests/money.test.ts::round half up", "tests/money.test.ts::round already exact",
                   "tests/checkout.test.ts::total no tax region", "tests/checkout.test.ts::total with tax",
                   "tests/checkout.test.ts::total with coupon", "tests/checkout.test.ts::receipt"}


def repomap(cwd, *args, check=True):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=check)


@pytest.fixture
def recorded(tmp_path):
    """shopkit-ts in a fresh git repo, recorded. Each test gets its own copy, because some edit it."""
    project = tmp_path / "shopkit-ts"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record")
    return project


def impact_tests(project, *targets):
    """The test ids 'repomap impact --json' selects."""
    found = json.loads(repomap(project, "impact", *targets, "--json").stdout)
    return set(found["tests"])


def edit_round_cents(project):
    """A change inside roundCents that keeps its behaviour, so the tests still pass."""
    money = project / "src" / "shopkit" / "money.ts"
    text = money.read_text()
    assert "Math.round(Number(" in text
    money.write_text(text.replace("Math.round(Number(", "Math.round(1 * Number("))


def test_impact_by_name_finds_the_tests_that_run_a_ts_function(recorded):
    """Naming a function finds every test that ran it, directly or through its callers."""
    assert impact_tests(recorded, "roundCents") == RUN_ROUND_CENTS


def test_impact_by_line_finds_the_function_around_it(recorded):
    """'shopkit/money.ts:LINE' is turned into the function on that line by the TypeScript reader."""
    line = next(number for number, text in enumerate((recorded / "src/shopkit/money.ts").read_text().splitlines(), 1)
                if "Math.round" in text)
    assert impact_tests(recorded, f"shopkit/money.ts:{line}") == RUN_ROUND_CENTS


def test_impact_of_an_uncommitted_edit(recorded):
    """With no target, impact reads the diff since recording: an edit inside roundCents selects its tests."""
    edit_round_cents(recorded)
    assert impact_tests(recorded) == RUN_ROUND_CENTS


def test_the_printed_vitest_command_runs_exactly_the_selected_tests(recorded):
    """The 'Run them' line is a Vitest command a person can paste; it must run those 6 tests and no others."""
    printed = repomap(recorded, "impact", "roundCents").stdout.strip().splitlines()[-1].strip()
    assert printed.startswith("npx vitest run ")

    command = printed.replace("npx vitest", f"node {recorded / 'node_modules/vitest/vitest.mjs'}", 1)
    run = subprocess.run(command, shell=True, cwd=recorded, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "6 passed" in run.stdout
    assert "failed" not in run.stdout


def test_refresh_re_runs_only_the_tests_of_the_changed_function(recorded):
    """After an edit inside roundCents, refresh re-traces its 6 tests (of 18) and keeps the other 12 recorded."""
    edit_round_cents(recorded)

    refreshed = json.loads(repomap(recorded, "refresh", "--json").stdout)

    assert refreshed["retraced"] == 6
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    assert len(memory["tests_map"]) == 18
    # the recording now matches the edited code, so nothing is left to re-run
    assert impact_tests(recorded) == set()


def test_refresh_stops_on_a_ts_file_that_does_not_parse(recorded):
    """A syntax error would make every test of that file fail and wipe what they recorded; refresh refuses and
    names the file, line and reason instead."""
    tax = recorded / "src" / "shopkit" / "tax.ts"
    tax.write_text(tax.read_text() + "export const broken = ;\n")

    refused = repomap(recorded, "refresh", check=False)

    assert refused.returncode != 0
    assert "src/shopkit/tax.ts:" in refused.stderr
    assert "is not valid TypeScript or JavaScript" in refused.stderr


def test_impact_works_for_a_project_in_a_subfolder_of_its_repository(tmp_path):
    """bulletproof-react's app lives in apps/react-vite of its repository. git spelled changed files from the top
    ('apps/react-vite/src/...') and the memory from the project ('src/...'), so impact found no change at all."""
    repository = tmp_path / "monorepo"
    project = repository / "apps" / "shop"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(repository, "init", "-q")
    git(repository, "add", "-A")
    git(repository, "commit", "-qm", "init")
    repomap(project, "record")

    edit_round_cents(project)

    assert impact_tests(project) == RUN_ROUND_CENTS


def test_a_project_setup_file_that_loads_package_code_is_recorded(tmp_path):
    """bulletproof-react's own setup file imports its code. It ran before repomap's setup file, so that code loaded
    before the recorder was in place, and every test file failed. repomap's setup file now goes first."""
    project = tmp_path / "shopkit-ts"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    (project / "tests" / "setup.ts").write_text(
        'import { roundCents } from "../src/shopkit/money";\n'
        "// a setup file that runs package code as it loads, the way an app's setup starts its mock server\n"
        "[[\"a\", 1.005]].reduce((all, pair) => { const [name, amount] = pair; all[name] = roundCents(amount as number);"
        " return all; }, {} as Record<string, number>);\n")
    (project / "vitest.config.ts").write_text(
        'import { defineConfig } from "vitest/config";\n'
        'export default defineConfig({ test: { setupFiles: ["./tests/setup.ts"] } });\n')
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")

    repomap(project, "record")

    memory = json.loads((project / ".repomap" / "memory.json").read_text())
    assert len(memory["tests_map"]) == 18
    assert impact_tests(project, "roundCents") >= RUN_ROUND_CENTS
