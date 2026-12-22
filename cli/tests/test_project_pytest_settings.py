"""repomap runs pytest with '-o addopts=' so that a project's '-n 4' (xdist) can't split the traced run into worker
processes. That also dropped every other setting there: SymPy's '-m "not slow and not tooslow"' went, so recording
ran SymPy's slow tests and the first one took over 4 minutes traced. The project's addopts now come back, without
the options that would break or cut short a traced run."""
import json, shlex, shutil, sys

import pytest

from conftest import SHOPKIT, git, repomap
from repomap.lang import python as python_adapter


@pytest.mark.parametrize("addopts, kept", [
    ('-m "not slow and not tooslow"', ["-m", "not slow and not tooslow"]),
    ("-n 4 -q --cov=src --cov-report term -x -W error", ["-q", "-W", "error"]),
    ("-nauto --maxfail=2 --cov src -k fast", ["-k", "fast"]),
    ("--dist loadfile -p xdist.plugin -p no:randomly -ra --strict-markers", ["-ra", "--strict-markers"]),
])
def test_options_that_break_a_traced_run_are_left_out(addopts, kept):
    """Worker processes, stopping early, last-failed picks and coverage go; markers, -k, warnings and output stay."""
    assert python_adapter.without_dropped_options(shlex.split(addopts)) == kept


def test_settings_come_from_the_file_pytest_would_read(tmp_path):
    """pytest.ini wins over pyproject.toml; a pyproject.toml without a pytest section is passed over for setup.cfg;
    a parent folder's file counts when the folder has none."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    (tmp_path / "setup.cfg").write_text("[tool:pytest]\naddopts = -m 'not slow'\n")
    assert python_adapter.project_addopts(tmp_path) == ["-m", "not slow"]

    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -k quick -n 2\n")
    assert python_adapter.project_addopts(tmp_path) == ["-k", "quick"]

    inner = tmp_path / "inner"
    inner.mkdir()
    assert python_adapter.project_addopts(inner) == ["-k", "quick"]

    other = tmp_path / "other"
    other.mkdir()
    (other / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = ['-m', 'not slow', '-x']\n")
    assert python_adapter.project_addopts(other) == ["-m", "not slow"]


@pytest.fixture
def shop_with_slow_test(tmp_path):
    """shopkit with a slow test and the project's settings in pyproject.toml: skip slow tests, run on 2 workers
    (xdist isn't installed here, so pytest would refuse '-n' if repomap passed it on)."""
    d = tmp_path / "shopkit"
    shutil.copytree(SHOPKIT, d, ignore=shutil.ignore_patterns("__pycache__", ".repomap", ".pytest_cache"))
    (d / "pyproject.toml").write_text('[tool.pytest.ini_options]\naddopts = "-m \'not slow\' -n 2"\n'
                                      'markers = ["slow: takes a while"]\n')
    money_tests = d / "tests" / "test_money.py"
    money_tests.write_text("import pytest\n" + money_tests.read_text() +
                           "\n\n@pytest.mark.slow\ndef test_many_prices():\n    assert round_cents(0.125) == 0.13\n")
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    return d


def test_record_skips_the_tests_the_project_marks_to_skip(shop_with_slow_test):
    """The slow test isn't recorded, the others are, and '-n 2' didn't stop the run."""
    repomap(shop_with_slow_test, "record", "--package", "src/shopkit", "--python", sys.executable, "--no-graph")

    recorded = json.loads((shop_with_slow_test / ".repomap" / "memory.json").read_text())["tests_map"]
    assert "tests/test_money.py::test_round_half_up" in recorded
    assert "tests/test_money.py::test_many_prices" not in recorded
