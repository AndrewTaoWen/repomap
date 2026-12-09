"""'record --tests' takes several paths, and '-k' picks tests by name, as pytest does. Big suites like PySpark's are
recorded a few folders at a time; the choice is saved so refresh and full re-traces run the same tests."""
import json, sys

from conftest import repomap


def memory(repo):
    return json.loads((repo / ".repomap" / "memory.json").read_text())


def files_of(tests):
    return {test.split("::", 1)[0] for test in tests}


def test_record_runs_every_path_given(shop):
    repomap(shop, "record", "--package", "src/shopkit", "--python", sys.executable,
            "--tests", "tests/test_money.py", "tests/test_discounts.py")
    recorded = memory(shop)
    assert files_of(recorded["tests_map"]) == {"tests/test_money.py", "tests/test_discounts.py"}
    assert recorded["tests"] == ["tests/test_money.py", "tests/test_discounts.py"]


def test_one_path_is_still_stored_as_a_string(shop):
    repomap(shop, "record", "--package", "src/shopkit", "--python", sys.executable, "--tests", "tests/test_money.py")
    assert memory(shop)["tests"] == "tests/test_money.py"


def test_k_records_only_the_matching_tests(shop):
    repomap(shop, "record", "--package", "src/shopkit", "--python", sys.executable, "-k", "coupon")
    recorded = memory(shop)
    assert sorted(test.rsplit("::", 1)[1] for test in recorded["tests_map"]) == \
        ["test_bad_coupon", "test_coupon", "test_no_coupon", "test_total_with_coupon"]
    assert recorded["keyword"] == "coupon"


def test_refresh_after_editing_a_test_file_keeps_to_the_k_choice(shop):
    repomap(shop, "record", "--package", "src/shopkit", "--python", sys.executable, "-k", "coupon")
    test_file = shop / "tests" / "test_discounts.py"
    test_file.write_text(test_file.read_text() + "\n\ndef test_coupon_again():\n    test_coupon()\n")
    repomap(shop, "refresh")
    names = sorted(test.rsplit("::", 1)[1] for test in memory(shop)["tests_map"])
    assert names == ["test_bad_coupon", "test_coupon", "test_coupon_again", "test_no_coupon",
                     "test_total_with_coupon"], "test_bulk_threshold doesn't match -k and must stay out"


def test_impact_sees_an_edit_in_any_of_the_test_paths(shop):
    repomap(shop, "record", "--package", "src/shopkit", "--python", sys.executable,
            "--tests", "tests/test_money.py", "tests/test_discounts.py")
    test_file = shop / "tests" / "test_discounts.py"
    test_file.write_text(test_file.read_text() + "\n# a note\n")
    result = json.loads(repomap(shop, "impact", "--json"))
    assert result["test_files"] == ["tests/test_discounts.py"]
