"""FastAPI's tests build their app at the top of the test file (app = FastAPI(), @app.get(...)), so that code runs
while pytest imports the file, before any test starts. Every test in the file depends on it, so the recording
credits it to each of them, the way it credits a module-scoped fixture."""
import json, sys
from textwrap import dedent

import pytest

from conftest import with_lines, git, repomap


@pytest.fixture(scope="module")
def built_at_import(tmp_path_factory):
    """A package whose routes are registered at the top of one test file and inside a test in another."""
    repo = tmp_path_factory.mktemp("importtime")
    (repo / "routes").mkdir()
    (repo / "routes" / "__init__.py").write_text(dedent('''\
        TABLE = {}


        def register(path, answer):
            TABLE[path] = answer
            return path


        def handle(path):
            return TABLE.get(path, "not found")


        def unused():
            return "no test calls this"
        '''))
    (repo / "tests").mkdir()
    (repo / "tests" / "test_built_at_import.py").write_text(dedent('''\
        from routes import handle, register

        register("/hello", "hi")


        def test_hello():
            assert handle("/hello") == "hi"


        def test_missing():
            assert handle("/nope") == "not found"
        '''))
    (repo / "tests" / "test_built_in_test.py").write_text(dedent('''\
        from routes import handle


        def test_nothing_registered_here():
            assert handle("/other") == "not found"
        '''))
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    repomap(repo, "record", "--package", "routes", "--python", sys.executable)
    return repo


def test_code_run_while_importing_a_test_file_counts_for_its_tests(built_at_import):
    """'register' only runs while pytest imports test_built_at_import.py. Both tests in that file depend on it, so
    a change to 'register' has to pick both of them."""
    result = json.loads(repomap(built_at_import, "impact", "register", "--json"))
    assert sorted(result["tests"]) == ["tests/test_built_at_import.py::test_hello",
                                       "tests/test_built_at_import.py::test_missing"]


def test_another_file_does_not_get_that_import_credit(built_at_import):
    """The test file that registers nothing at import time must not be picked for a change to 'register'."""
    memory = with_lines(json.loads((built_at_import / ".repomap" / "memory.json").read_text()))
    lines = memory["tests_map"]["tests/test_built_in_test.py::test_nothing_registered_here"]["lines"]
    assert not any(line.startswith("routes/__init__.py:5") for line in lines), lines


def test_importing_the_package_does_not_count_its_def_lines(built_at_import):
    """Importing a test file also imports the package, which runs every 'def' line in it. Those lines must not
    count, or every function would look run by every test file that imports the package."""
    result = json.loads(repomap(built_at_import, "impact", "unused", "--json"))
    assert result["tests"] == []
