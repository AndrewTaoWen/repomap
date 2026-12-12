"""SQLAlchemy's pytest plugin sets up each test class from its own 'pytest_runtest_setup' hook, not from a fixture:
when the first test of a class starts, it builds that class's tables and mapped classes. That work ran inside the
first test only, so the recording credited it to that test alone, and a bug in it picked one test of eight. What
another plugin's setup hook runs now counts for every test in the class."""
import json, sys
from textwrap import dedent

import pytest

from conftest import with_lines, git, repomap


@pytest.fixture(scope="module")
def class_set_up_by_a_hook(tmp_path_factory):
    """A package whose 'prepare' runs only from a conftest.py setup hook, once per test class."""
    repo = tmp_path_factory.mktemp("setuphook")
    (repo / "tables").mkdir()
    (repo / "tables" / "__init__.py").write_text(dedent('''\
        CREATED = []


        def prepare(class_name):
            CREATED.append(class_name)


        def created():
            return list(CREATED)
        '''))
    (repo / "tests").mkdir()
    (repo / "tests" / "conftest.py").write_text(dedent('''\
        from tables import prepare

        current_class = None


        def pytest_runtest_setup(item):
            global current_class
            if item.cls is not None and item.cls is not current_class:
                current_class = item.cls
                prepare(item.cls.__name__)
        '''))
    (repo / "tests" / "test_tables.py").write_text(dedent('''\
        from tables import created


        class TestUsers:
            def test_users_table_exists(self):
                assert "TestUsers" in created()

            def test_only_one_class_so_far(self):
                assert created() == ["TestUsers"]


        class TestOrders:
            def test_orders_table_exists(self):
                assert "TestOrders" in created()


        def test_outside_any_class():
            assert created()
        '''))
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    repomap(repo, "record", "--package", "tables", "--python", sys.executable)
    return repo


def test_what_a_setup_hook_runs_counts_for_every_test_in_the_class(class_set_up_by_a_hook):
    """'prepare' runs only from the conftest hook, at the start of each class. A change to it has to pick all three
    tests in the two classes, not just the first test of each."""
    result = json.loads(repomap(class_set_up_by_a_hook, "impact", "prepare", "--json"))
    assert sorted(result["tests"]) == ["tests/test_tables.py::TestOrders::test_orders_table_exists",
                                       "tests/test_tables.py::TestUsers::test_only_one_class_so_far",
                                       "tests/test_tables.py::TestUsers::test_users_table_exists"]


def test_a_test_outside_the_classes_does_not_get_their_setup(class_set_up_by_a_hook):
    """The hook prepared nothing for the test outside any class, so it must not be picked for 'prepare'."""
    memory = with_lines(json.loads((class_set_up_by_a_hook / ".repomap" / "memory.json").read_text()))
    lines = memory["tests_map"]["tests/test_tables.py::test_outside_any_class"]["lines"]
    assert "tables/__init__.py:5" not in lines, lines
