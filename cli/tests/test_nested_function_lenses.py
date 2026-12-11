"""The editor puts a lens over each function some test calls ('repomap flow functions'). FastAPI's request handler
is 'get_request_handler.<locals>.app', so leaving nested functions out left the busiest function in the package
with no lens. And the count came from call orders, which keep only each test's first calls: a function every test
reaches late showed fewer tests than impact. Nested defs are now listed, and ran_by counts every test that ran
the function's lines."""
import json, subprocess, sys
from textwrap import dedent

import pytest

from conftest import CLI, git


def run_repomap(repo, *args):
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=repo, capture_output=True, text=True,
                          check=True, env={"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"}).stdout


@pytest.fixture(scope="module")
def listed(tmp_path_factory):
    """A package with a handler made inside a factory, recorded with call orders cut at 4 calls."""
    repo = tmp_path_factory.mktemp("nested")
    (repo / "web").mkdir()
    (repo / "web" / "__init__.py").write_text(dedent('''\
        def make_handler(prefix):
            def handle(path):
                return prefix + clean(path)
            return handle


        def clean(path):
            return path.strip("/")


        def warm_up():
            return [clean(" ") for _ in range(5)]
        '''))
    (repo / "tests").mkdir()
    (repo / "tests" / "test_web.py").write_text(dedent('''\
        from web import make_handler, warm_up


        def test_short():
            assert make_handler("/")("a/") == "/a"


        def test_long():
            warm_up()
            assert make_handler("/")("b") == "/b"
        '''))
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    run_repomap(repo, "record", "--package", "web", "--python", sys.executable, "--steps", "4")
    run_repomap(repo, "graph", "update")
    return {entry["key"].split(":")[1]: entry for entry in json.loads(run_repomap(repo, "flow", "functions", "--json"))}


def test_a_nested_function_gets_listed_with_its_own_lines(listed):
    """'make_handler.<locals>.handle' is listed with the lines of the inner def, inside make_handler's."""
    inner, outer = listed["make_handler.<locals>.handle"], listed["make_handler"]
    assert outer["start"] < inner["start"] <= inner["end"] < outer["end"] + 1
    assert inner["tests"] == ["tests/test_web.py::test_short"]


def test_the_count_includes_tests_whose_call_order_was_cut_before_the_call(listed):
    """test_long calls clean 5 times in warm_up before the handler runs, so its call order (4 calls) never reaches
    the handler. Both tests still count: ran_by is 2 while the pick list has the one test that kept the call."""
    inner = listed["make_handler.<locals>.handle"]
    assert inner["ran_by"] == 2 and len(inner["tests"]) == 1


def test_lambdas_and_comprehensions_get_no_lens(listed):
    """The list comprehension in warm_up runs in its own code object on some Pythons; it is not listed."""
    assert not [name for name in listed if name.rsplit(".", 1)[-1].startswith("<")]
