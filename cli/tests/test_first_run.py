"""What 'repomap record' says when the setup isn't right yet. Before tracing anything it asks pytest which tests it
finds ('pytest --collect-only', which runs none of them), so a missing pytest, a broken import or an empty test
folder stops it in seconds, with pytest's own words, instead of after a whole traced run."""
import shutil, subprocess, sys

import pytest

from conftest import CLI, SHOPKIT, git


def run_repomap(cwd, *args):
    """Run the CLI as a user would and keep what it printed, whether or not it stopped with an error."""
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env={"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"})


@pytest.fixture
def shop(tmp_path):
    """A fresh copy of the shopkit example (src/shopkit plus tests/), in its own git repo, not recorded yet."""
    d = tmp_path / "shopkit"
    shutil.copytree(SHOPKIT, d, ignore=shutil.ignore_patterns("__pycache__", ".repomap", ".pytest_cache"))
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    return d


def record(cwd, *args):
    """Record shopkit's package with this interpreter, without building the graph (faster)."""
    return run_repomap(cwd, "record", "--package", "src/shopkit", "--python", sys.executable, "--no-graph", *args)


def test_an_interpreter_without_pytest_stops_before_tracing_with_the_install_command(shop, tmp_path):
    """Andrew's first try printed 'No module named pytest' only after tracing had started."""
    bare = tmp_path / "bare-venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(bare)], check=True)
    python = bare / "bin" / "python"
    result = run_repomap(shop, "record", "--package", "src/shopkit", "--python", str(python))
    assert result.returncode != 0
    assert "pytest isn't installed" in result.stderr
    assert f"{python} -m pip install pytest" in result.stderr
    assert not (shop / ".repomap").exists()


def test_a_test_that_cant_be_imported_stops_with_pytests_error(shop):
    """A test file that fails to import stops record before tracing, and shows pytest's own error line."""
    (shop / "tests" / "test_broken.py").write_text("import not_a_real_module\n\ndef test_x():\n    pass\n")
    result = record(shop)
    assert result.returncode != 0
    assert "pytest couldn't collect the tests" in result.stderr
    assert "not_a_real_module" in result.stderr
    assert not (shop / ".repomap").exists()


def test_a_folder_with_no_tests_stops_and_says_so(shop):
    """An empty tests folder used to give an empty recording; now record stops and says pytest found nothing."""
    shutil.rmtree(shop / "tests")
    (shop / "tests").mkdir()
    result = record(shop)
    assert result.returncode != 0
    assert "pytest found no tests" in result.stderr


def test_a_tests_path_that_doesnt_exist_stops_with_pytests_error(shop):
    """A --tests path that isn't there stops record with pytest's 'file or directory not found'."""
    result = record(shop, "--tests", "nope")
    assert result.returncode != 0
    assert "nope" in result.stderr and "couldn't collect" in result.stderr


def test_tests_folder_is_the_default_even_when_other_folders_have_tests(shop):
    """Like the repomap repo's cli/: examples/ hold their own test suites, which a bare 'pytest' would collect too."""
    (shop / "examples").mkdir()
    (shop / "examples" / "test_other.py").write_text("import not_a_real_module\n")
    result = record(shop)
    assert result.returncode == 0, result.stderr


def test_without_tests_it_records_what_pytest_finds_and_remembers_the_folder(shop):
    """With no tests/ folder and no --tests, record takes what pytest finds and keeps that folder for refresh."""
    (shop / "tests").rename(shop / "checks")

    result = record(shop)

    assert result.returncode == 0, result.stderr
    assert "Recorded" in result.stdout
    import json
    assert json.loads((shop / ".repomap" / "memory.json").read_text())["tests"] == "checks"


def test_a_test_node_id_is_collected_and_recorded(shop):
    """A single test id (file::test) passes the check and is the only test recorded."""
    result = record(shop, "--tests", "tests/test_money.py::test_round_half_up")
    assert result.returncode == 0, result.stderr
    assert "Recorded 1 tests" in result.stdout
