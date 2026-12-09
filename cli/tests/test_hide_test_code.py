"""Projects like PySpark keep their tests inside the package (pyspark/sql/tests/), so test functions get recorded
like any other code and crowd the callers of the code they test. 'record --hide-tests' (or 'impact --hide-tests',
or the page's checkbox) leaves that test code out of callers; the tests to run stay the same."""
import json, os, shutil, sys

import pytest

from conftest import SHOPKIT, git, repomap
from repomap import cli, graph


@pytest.fixture(scope="module")
def shop_with_tests_inside(tmp_path_factory):
    """shopkit at the top of the repo with its tests moved into shopkit/tests/, recorded without --hide-tests."""
    d = tmp_path_factory.mktemp("inside") / "shopkit"
    shutil.copytree(SHOPKIT / "src" / "shopkit", d / "shopkit", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SHOPKIT / "tests", d / "shopkit" / "tests",
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    (d / "shopkit" / "tests" / "__init__.py").touch()
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    repomap(d, "record", "--package", "shopkit", "--tests", "shopkit/tests", "--python", sys.executable)
    return d


def in_repo(repo, work):
    previous_dir = os.getcwd()
    os.chdir(repo)
    try:
        return work()
    finally:
        os.chdir(previous_dir)


def test_test_code_is_told_apart_by_folder_or_file_name():
    assert graph.is_test_code("pyspark/sql/tests/test_dataframe.py:DataFrameTests.test_filter")
    assert graph.is_test_code("pkg/testing/helpers.py:make_frame")
    assert graph.is_test_code("pkg/test_utils.py:check")
    assert graph.is_test_code("pkg/io_test.py:check")
    assert graph.is_test_code("pkg/conftest.py:spark")
    assert not graph.is_test_code("pyspark/sql/dataframe.py:DataFrame.filter")
    assert not graph.is_test_code("pkg/testable.py:run")
    assert not graph.is_test_code("pkg/latest/attest.py:run")


def test_test_functions_inside_the_package_show_up_as_callers(shop_with_tests_inside):
    result = json.loads(repomap(shop_with_tests_inside, "impact", "round_cents", "--json"))
    callers = [key for layer in result["callers"] for key in layer]
    assert any(graph.is_test_code(key) for key in callers), callers


def test_impact_hide_tests_leaves_them_out_and_keeps_the_tests_to_run(shop_with_tests_inside):
    shown = json.loads(repomap(shop_with_tests_inside, "impact", "round_cents", "--json"))
    hidden = json.loads(repomap(shop_with_tests_inside, "impact", "round_cents", "--hide-tests", "--json"))
    callers = [key for layer in hidden["callers"] for key in layer]
    assert callers, "package code that calls round_cents should stay"
    assert not any(graph.is_test_code(key) for key in callers), callers
    assert set(callers) < {key for layer in shown["callers"] for key in layer}
    assert hidden["tests"] == shown["tests"]


def test_record_hide_tests_makes_it_the_default_for_impact_and_the_page(shop_with_tests_inside, tmp_path):
    copy = tmp_path / "shopkit"
    shutil.copytree(shop_with_tests_inside, copy, symlinks=True)
    repomap(copy, "record", "--package", "shopkit", "--tests", "shopkit/tests", "--python", sys.executable,
            "--hide-tests")
    result = json.loads(repomap(copy, "impact", "round_cents", "--json"))
    assert not any(graph.is_test_code(key) for layer in result["callers"] for key in layer)
    shown = json.loads(repomap(copy, "impact", "round_cents", "--no-hide-tests", "--json"))
    assert any(graph.is_test_code(key) for layer in shown["callers"] for key in layer)
    data = in_repo(copy, lambda: cli.ui_data(cli.load()))
    assert data["hide_tests"] is True


def test_the_page_is_told_which_functions_are_test_code(shop_with_tests_inside):
    data = in_repo(shop_with_tests_inside, lambda: cli.ui_data(cli.load()))
    marked = {data["fns"][i][0] for i in data["test_code"]}
    assert marked and all(key.startswith("shopkit/tests/") for key in marked)
    assert data["hide_tests"] is False


def test_graph_impact_hide_tests_leaves_test_code_out_of_downstream_code(shop_with_tests_inside, tmp_path):
    copy = tmp_path / "shopkit"
    shutil.copytree(shop_with_tests_inside, copy, symlinks=True)
    repomap(copy, "graph", "update")
    shown = json.loads(repomap(copy, "impact", "round_cents", "--graph", "--json"))
    hidden = json.loads(repomap(copy, "impact", "round_cents", "--graph", "--hide-tests", "--json"))
    assert any(graph.is_test_code(dot["key"]) for dot in shown["downstream"])
    assert hidden["downstream"] and not any(graph.is_test_code(dot["key"]) for dot in hidden["downstream"])
    assert not any(graph.is_test_code(key) for key in hidden["public"])
    assert hidden["tests"] == shown["tests"]
