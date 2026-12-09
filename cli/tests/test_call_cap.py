"""Each test's call order is kept up to a cap (500 calls by default). Over half of PySpark's tests went past it, and
Flow only said so in small print. Now the page says how many calls the test made and how to keep them all, and
'repomap flow run TEST --steps N' re-runs one test with a higher cap, which is kept for that test from then on."""
import json, shutil, subprocess, sys

import pytest

from conftest import CLI, SHOPKIT, git, repomap

TEST = "tests/test_checkout.py::test_receipt"


@pytest.fixture
def capped(tmp_path):
    """shopkit recorded with a cap of 3 calls per test, with the code graph built."""
    d = tmp_path / "shopkit"
    shutil.copytree(SHOPKIT, d, ignore=shutil.ignore_patterns("__pycache__", ".repomap", ".pytest_cache"))
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    repomap(d, "record", "--package", "src/shopkit", "--python", sys.executable, "--steps", "3")
    repomap(d, "graph", "update")
    return d


def run_of(repo, *extra):
    return json.loads(repomap(repo, "flow", "run", TEST, *extra, "--json"))


def test_a_capped_test_says_how_many_calls_it_made(capped):
    run = run_of(capped)
    assert run["truncated"] and len(run["rows"]) == 3 and run["steps"] > 3


def test_flow_run_steps_keeps_every_call_of_that_test(capped):
    before = run_of(capped)
    after = run_of(capped, "--steps", "1000")
    assert not after["truncated"] and len(after["rows"]) == before["steps"] == after["steps"]
    assert after["rows"][:3] == before["rows"], "the first calls are the same ones"
    calls = json.loads((capped / ".repomap" / "calls.json").read_text())
    assert len(calls[TEST]["rows"]) == after["steps"]
    other = "tests/test_checkout.py::test_total_with_tax"
    assert run_of(capped)["steps"] == after["steps"] and json.loads(
        repomap(capped, "flow", "run", other, "--json"))["truncated"], "other tests keep the recording's cap"


def test_the_raised_cap_is_kept_when_the_test_is_traced_again(capped):
    run_of(capped, "--steps", "1000")
    money = capped / "src" / "shopkit" / "money.py"
    money.write_text(money.read_text() + "\n\ndef unused():\n    return 1\n")
    out = json.loads(repomap(capped, "graph", "update", "--max-share", "0", "--json"))
    assert out["retrace"].startswith("full re-trace")
    run = run_of(capped)
    assert not run["truncated"]
    memory = json.loads((capped / ".repomap" / "memory.json").read_text())
    assert memory["trace_opts"]["steps_for"] == {TEST: 1000}


def test_the_text_output_says_how_to_keep_every_call(capped):
    out = repomap(capped, "flow", "run", TEST)
    assert f"To keep them all: repomap flow run {TEST} --steps 1000" in out


def test_steps_on_a_test_that_is_not_recorded_says_so(capped):
    result = subprocess.run([sys.executable, "-m", "repomap", "flow", "run", "tests/test_nope.py::test_x", "--steps",
                             "10"], cwd=capped, capture_output=True, text=True, env={"PYTHONPATH": str(CLI / "src"),
                                                                                    "PATH": "/usr/bin:/bin"})
    assert result.returncode != 0 and "not in the recording" in result.stderr
