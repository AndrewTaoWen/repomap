"""SymPy keeps its tests inside the package (sympy/*/tests/) and has no tests/ folder, so a recording's test path
is the package folder itself. Every package file used to count as a test file: an edit to a function picked only the
edited file's own tests, and 'refresh' re-traced none and then called the recording current. Inside the package,
only test code (tests/ folders, test_*.py, conftest.py) now counts as a test file."""
import json, shutil, sys

import pytest

from conftest import SHOPKIT, git, repomap
from repomap import cli

MONEY = "shopkit/money.py"


@pytest.fixture(scope="module")
def recorded_with_tests_inside(tmp_path_factory):
    """shopkit at the top of the repo with its tests in shopkit/tests/, recorded the SymPy way: the test path is
    the package."""
    d = tmp_path_factory.mktemp("inside") / "shopkit"
    shutil.copytree(SHOPKIT / "src" / "shopkit", d / "shopkit", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SHOPKIT / "tests", d / "shopkit" / "tests",
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    (d / "shopkit" / "tests" / "__init__.py").touch()
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    repomap(d, "record", "--package", "shopkit", "--tests", "shopkit", "--python", sys.executable, "--no-graph")
    return d


@pytest.fixture
def shop(recorded_with_tests_inside, tmp_path):
    """A private copy to edit."""
    d = tmp_path / "shopkit"
    shutil.copytree(recorded_with_tests_inside, d, symlinks=True)
    return d


def edit_round_cents(repo):
    path = repo / MONEY
    path.write_text(path.read_text().replace('"""Round a dollar amount to whole cents, halves up."""',
                                             '"""Round a dollar amount to whole cents, halves up (edited)."""'))


def test_an_edit_to_package_code_picks_the_tests_that_run_it(shop):
    """Editing round_cents picks the same tests as asking for round_cents by name, and no test file."""
    by_name = json.loads(repomap(shop, "impact", "round_cents", "--json"))
    edit_round_cents(shop)

    by_edit = json.loads(repomap(shop, "impact", "--json"))

    assert by_edit["test_files"] == []
    assert any(key.endswith(":round_cents") for key in by_edit["changed"])
    assert set(by_edit["tests"]) == set(by_name["tests"]) and len(by_name["tests"]) > 3


def test_an_edit_to_a_test_inside_the_package_is_still_a_test_file(shop):
    """A test file under shopkit/tests/ counts as a test file, and its own tests are picked."""
    test_file = shop / "shopkit" / "tests" / "test_money.py"
    test_file.write_text(test_file.read_text() + "\n\ndef test_added_later():\n    assert True\n")

    result = json.loads(repomap(shop, "impact", "--json"))

    assert result["test_files"] == ["shopkit/tests/test_money.py"]
    assert result["tests"] and all(test.startswith("shopkit/tests/test_money.py") for test in result["tests"])


def test_refresh_re_traces_the_tests_that_run_an_edited_function(shop):
    """refresh after an edit re-runs round_cents's tests, instead of none."""
    tests_of_round_cents = json.loads(repomap(shop, "impact", "round_cents", "--json"))["tests"]
    edit_round_cents(shop)

    said = repomap(shop, "refresh")

    assert f"Re-traced {len(tests_of_round_cents)} tests" in said, said


def test_which_changed_files_count_as_test_files():
    """Under a test path outside the package anything counts; inside the package only test code does."""
    in_package = {"package": "sympy", "tests": "sympy"}
    assert not cli.is_changed_test_file(in_package, "sympy/ntheory/primetest.py")
    assert cli.is_changed_test_file(in_package, "sympy/ntheory/tests/test_primetest.py")
    assert cli.is_changed_test_file(in_package, "sympy/conftest.py")
    assert not cli.is_changed_test_file(in_package, "sympy/testable.py")

    tests_outside = {"package": "src/shop", "tests": ["tests", "extra/checks.py"]}
    assert cli.is_changed_test_file(tests_outside, "tests/helpers.py")
    assert cli.is_changed_test_file(tests_outside, "extra/checks.py")
    assert not cli.is_changed_test_file(tests_outside, "src/shop/money.py")

    js_inside = {"package": "src", "tests": "src"}
    assert cli.is_changed_test_file(js_inside, "src/cart.test.ts")
    assert not cli.is_changed_test_file(js_inside, "src/cart.ts")
