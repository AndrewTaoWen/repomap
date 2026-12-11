"""Small things from the round-2 stress test (FastAPI and SQLAlchemy): tests kept in test/ were never seen as
callers, there was no way to pass pytest options, a wrong --package or an old Python failed with no useful
message, record left the code graph for a separate command, and mutbench.py broke on several test paths."""
import json, subprocess, sys
from textwrap import dedent

import pytest

from conftest import CLI, git

ENV = {"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"}


def run_repomap(repo, *args, check=True):
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=repo, capture_output=True, text=True,
                          check=check, env=ENV)


@pytest.fixture(scope="module")
def tests_in_test_folder(tmp_path_factory):
    """A package whose tests live in test/ (SQLAlchemy's layout), recorded with an extra pytest option that a
    conftest needs: without --fast the tests fail."""
    repo = tmp_path_factory.mktemp("singular")
    (repo / "calc").mkdir()
    (repo / "calc" / "__init__.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "test").mkdir()
    (repo / "test" / "conftest.py").write_text(dedent('''\
        import pytest


        def pytest_addoption(parser):
            parser.addoption("--fast", action="store_true")


        @pytest.fixture(autouse=True)
        def needs_fast(request):
            assert request.config.getoption("--fast"), "run with --fast"
        '''))
    (repo / "test" / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n"
                                                "    assert add(1, 2) == 3\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    output = run_repomap(repo, "record", "--package", "calc", "--tests", "test", "--python", sys.executable,
                         "--pytest-args=--fast").stdout
    return repo, output


def test_a_test_in_a_test_folder_is_recorded_as_the_caller(tests_in_test_folder):
    """add is called from test/test_calc.py, so the recording has the arrow '<test>' -> add."""
    repo, _ = tests_in_test_folder
    memory = json.loads((repo / ".repomap" / "memory.json").read_text())
    assert ["<test>", "calc/__init__.py:add"] in memory["edges"]


def test_pytest_args_reach_the_test_run_and_are_kept(tests_in_test_folder):
    """--pytest-args=--fast reaches pytest (the test passes) and is saved for refresh and graph update."""
    repo, _ = tests_in_test_folder
    memory = json.loads((repo / ".repomap" / "memory.json").read_text())
    assert memory["tests_map"]["test/test_calc.py::test_add"]["outcome"] == "pass"
    assert memory["pytest_args"] == ["--fast"]


def test_record_builds_the_code_graph(tests_in_test_folder):
    """After record, graph.db is there, so flow and the editor work without 'repomap graph update'."""
    repo, output = tests_in_test_folder
    assert (repo / ".repomap" / "graph.db").exists() and "graph.db" in output


def test_a_missing_package_folder_stops_with_a_message(tmp_path):
    """A --package that doesn't exist used to record 0 tests silently."""
    result = run_repomap(tmp_path, "record", "--package", "nope", "--python", sys.executable, check=False)
    assert result.returncode != 0 and "No package folder at nope" in result.stderr


def test_an_old_python_stops_with_a_message(tmp_path):
    """An interpreter older than 3.12 gets a plain message, not a traceback about sys.monitoring."""
    (tmp_path / "pkg").mkdir()
    old_python = tmp_path / "python3.11"
    old_python.write_text("#!/bin/sh\necho 3.11\n")
    old_python.chmod(0o755)
    result = run_repomap(tmp_path, "record", "--package", "pkg", "--python", str(old_python), check=False)
    assert result.returncode != 0 and "needs Python 3.12 or newer" in result.stderr and "is 3.11" in result.stderr


def test_mutbench_passes_every_test_path_to_pytest(monkeypatch, tmp_path):
    """A recording of several test paths runs all of them, each as its own argument, plus the saved pytest
    options."""
    sys.path.insert(0, str(CLI))
    import mutbench
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        raise subprocess.TimeoutExpired(command, 1)
    monkeypatch.setattr(mutbench.subprocess, "run", fake_run)
    with pytest.raises(subprocess.TimeoutExpired):
        mutbench.failing({"python": "python", "package": "src/pkg", "tests": ["test/a", "test/b"],
                          "pytest_args": ["--fast"]}, tmp_path / "junit.xml")
    assert seen["command"][-3:] == ["--fast", "test/a", "test/b"]
