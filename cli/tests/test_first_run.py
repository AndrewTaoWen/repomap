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


# ---------- which package: the one the tests import ----------

def make_project(root, packages, test_imports):
    """A small project: an empty package in each folder of packages, and one passing test that imports test_imports."""
    for folder in packages:
        (root / folder).mkdir(parents=True)
        (root / folder / "__init__.py").write_text("def answer():\n    return 42\n")
    (root / "tests").mkdir()
    imports = "".join(f"import {name}\n" for name in test_imports)
    (root / "tests" / "test_it.py").write_text(imports + "\ndef test_it():\n    assert True\n")
    return root


def test_the_package_the_tests_import_is_used_and_named(shop):
    """shopkit's tests import src/shopkit, so record uses it with no --package, and says which it used."""
    result = run_repomap(shop, "record", "--python", sys.executable, "--no-graph")
    assert result.returncode == 0, result.stderr
    assert "Using --package src/shopkit (the package your tests import)" in result.stderr


def test_a_flat_package_is_found_and_other_folders_with_init_are_not_picked(tmp_path):
    """scripts/ has an __init__.py too, but the tests never import it, so it isn't a candidate."""
    make_project(tmp_path, ["mypkg", "scripts"], ["mypkg"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable, "--no-graph")
    assert result.returncode == 0, result.stderr
    assert "Using --package mypkg" in result.stderr


def test_a_subpackage_import_counts_for_its_top_package(tmp_path):
    """A test that imports mypkg.inner points at the top package folder, src/mypkg."""
    make_project(tmp_path, ["src/mypkg", "src/mypkg/inner"], ["mypkg.inner"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable, "--no-graph")
    assert "Using --package src/mypkg " in result.stderr


def test_tests_that_import_two_packages_stop_and_list_both(tmp_path):
    """Tests that import two of the project's packages: record doesn't pick, it lists both as commands."""
    make_project(tmp_path, ["alpha", "beta"], ["alpha", "beta"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable)
    assert result.returncode != 0
    assert "more than one package" in result.stderr
    assert "repomap record --package alpha" in result.stderr and "repomap record --package beta" in result.stderr


def test_tests_that_import_no_package_from_here_say_so(tmp_path):
    """Tests that import only the standard library: record stops and lists the package folders it sees."""
    make_project(tmp_path, ["mypkg"], ["json"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable)
    assert result.returncode != 0
    assert "don't import a package from this folder" in result.stderr
    assert "repomap record --package mypkg" in result.stderr


def test_a_package_further_down_says_where_to_cd(tmp_path):
    """Andrew's case: the repomap repo keeps its Python project in cli/, so the root's tests import nothing there."""
    make_project(tmp_path, ["cli/src/repomap"], ["json"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable)
    assert result.returncode != 0
    assert "cd cli && repomap record --package src/repomap" in result.stderr


def test_a_missing_package_folder_lists_the_package_folders(shop):
    """A --package that doesn't exist lists the real package folders as commands to copy."""
    result = run_repomap(shop, "record", "--package", "src/mypkg", "--python", sys.executable)
    assert result.returncode != 0
    assert "No folder at src/mypkg" in result.stderr
    assert "repomap record --package src/shopkit" in result.stderr


def test_the_project_folder_itself_is_refused(shop):
    """--package . would trace the virtualenv and the tests as the project's code, so it is refused."""
    result = run_repomap(shop, "record", "--package", ".", "--python", sys.executable)
    assert result.returncode != 0
    assert "can't be the project folder itself" in result.stderr
    assert not (shop / ".repomap").exists()


def test_split_project_folder_gives_the_cd_and_the_package():
    """The 'cd X && repomap record --package Y' hint splits a nested package path into X and Y."""
    from repomap import cli
    assert cli.split_project_folder("cli/src/repomap") == ("cli", "src/repomap")
    assert cli.split_project_folder("lib/mypkg") == ("lib", "mypkg")


def test_a_failed_collection_at_a_repo_root_points_to_the_python_project(tmp_path):
    """Andrew's 'repomap record --package .' at the repomap root: the root's tests can't be imported there."""
    make_project(tmp_path, ["cli/src/repomap"], ["not_a_real_module"])
    result = run_repomap(tmp_path, "record", "--python", sys.executable)
    assert result.returncode != 0
    assert "not_a_real_module" in result.stderr
    assert "cd cli && repomap record --package src/repomap" in result.stderr


# ---------- a recording with nothing in it ----------

def test_tests_that_never_run_the_given_package_warn(tmp_path):
    """--package other, while the tests only use mypkg: the recording is empty, and record says why."""
    make_project(tmp_path, ["mypkg", "other"], ["mypkg"])
    result = run_repomap(tmp_path, "record", "--package", "other", "--python", sys.executable, "--no-graph")
    assert "WARNING: 1 tests ran, but none of them ran code in other" in result.stderr


def test_a_working_recording_has_no_warning(shop):
    """A normal recording prints no warning."""
    result = run_repomap(shop, "record", "--python", sys.executable, "--no-graph")
    assert result.returncode == 0 and "WARNING" not in result.stderr
