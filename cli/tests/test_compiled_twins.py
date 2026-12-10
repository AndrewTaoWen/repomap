"""SQLAlchemy builds some of its .py files with Cython ('engine/_row_cy.py' -> '_row_cy.cpython-313-...so') and
Python imports the compiled copy, so the tests never run the .py file's lines. Its functions looked untested, and
an edit to the file changes nothing until it is rebuilt. record, impact and the web page now say so.

The compiled file in these tests is a placeholder with another Python's tag, so this Python ignores it and still
imports the .py file."""
import json, os, subprocess, sys
from textwrap import dedent

import pytest

from conftest import CLI, git
from repomap import cli

TWIN = "fast.cpython-39-x86_64-linux-gnu.so"


def run_repomap(repo, *args):
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=repo, capture_output=True, text=True,
                          check=True, env={"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"}).stdout


@pytest.fixture(scope="module")
def with_twin(tmp_path_factory):
    """A package whose 'fast.py' has a compiled twin beside it, and a plain 'slow.py'."""
    repo = tmp_path_factory.mktemp("twin")
    (repo / "rows").mkdir()
    (repo / "rows" / "__init__.py").write_text("")
    (repo / "rows" / "fast.py").write_text(dedent('''\
        def width(row):
            return len(row)


        def never_called():
            return 0
        '''))
    (repo / "rows" / TWIN).write_bytes(b"")
    (repo / "rows" / "slow.py").write_text("def unused():\n    return 1\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_rows.py").write_text("from rows.fast import width\n\n\ndef test_width():\n"
                                                 "    assert width([1, 2]) == 2\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    record_output = run_repomap(repo, "record", "--package", "rows", "--python", sys.executable)
    return repo, record_output


def test_a_py_file_with_a_compiled_extension_beside_it_has_a_twin(tmp_path):
    """'fast.py' next to 'fast.cpython-313-x86_64-linux-gnu.so' has a twin; 'faster.py' and a file with no
    extension beside it don't."""
    for name in ("fast.py", "fast.cpython-313-x86_64-linux-gnu.so", "faster.py", "plain.py"):
        (tmp_path / name).write_text("")
    assert cli.compiled_twin(tmp_path / "fast.py") == "fast.cpython-313-x86_64-linux-gnu.so"
    assert cli.compiled_twin(tmp_path / "faster.py") is None
    assert cli.compiled_twin(tmp_path / "plain.py") is None


def test_record_names_the_compiled_files(with_twin):
    """After recording, a note says the tests run the compiled copy of fast.py."""
    _, record_output = with_twin
    assert "Compiled:" in record_output and f"rows/fast.py  (runs as {TWIN})" in record_output
    assert "slow.py" not in record_output


def test_impact_on_a_compiled_file_says_so_instead_of_untested(with_twin):
    """A function in fast.py that no test runs is listed as compiled, not as code no test runs. A plain file's
    untested function is still listed as untested."""
    repo, _ = with_twin
    compiled = json.loads(run_repomap(repo, "impact", "never_called", "--json"))
    assert compiled["compiled"] == {"rows/fast.py": TWIN} and compiled["untested"] == []
    plain = json.loads(run_repomap(repo, "impact", "unused", "--json"))
    assert plain["compiled"] == {} and plain["untested"] == ["rows/slow.py:unused"]
    assert "An edit to one changes nothing until you rebuild it." in run_repomap(repo, "impact", "never_called")


def test_the_web_page_gets_the_compiled_files(with_twin):
    """The page's data lists fast.py with its twin, so the map and the function panel can mark it."""
    repo, _ = with_twin
    previous = os.getcwd()
    os.chdir(repo)
    try:
        assert cli.ui_data(cli.load())["compiled"] == {"rows/fast.py": TWIN}
    finally:
        os.chdir(previous)
