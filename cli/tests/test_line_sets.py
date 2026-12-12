"""SQLAlchemy's 29,000 tests each run about 6,000 package lines; kept as 'file.py:LINE' strings that is a 6 GB
memory.json no command can load. The memory now keeps each distinct set of lines a test ran in one file once, as
ranges ('12-14,20'), and each test points at its sets. These tests check the format, that commands answer the same
from it, and that a memory saved the old way still loads."""
import json, sys

from conftest import CLI, repomap, with_lines

sys.path.insert(0, str(CLI / "src"))
from repomap import lines  # noqa: E402


def test_line_numbers_become_ranges_and_back():
    """Runs of consecutive lines are one range; single lines stay single; order and repeats don't matter."""
    assert lines.to_ranges([20, 12, 13, 14, 14, 31]) == "12-14,20,31"
    assert lines.numbers_of("12-14,20,31") == [12, 13, 14, 20, 31]
    assert lines.to_ranges([]) == "" and lines.numbers_of("") == []


def test_tests_that_ran_the_same_lines_share_one_set():
    """Two tests with the same lines in a file point at the same set; a different file is a set of its own."""
    table = lines.SetTable()
    tests = lines.compact_tests({"a": {"outcome": "pass", "lines": ["p/x.py:1", "p/x.py:2", "p/y.py:9"]},
                                 "b": {"outcome": "fail", "lines": ["p/x.py:2", "p/x.py:1"]}}, table)
    assert table.line_sets == [["p/x.py", "1-2"], ["p/y.py", "9"]]
    assert tests == {"a": {"outcome": "pass", "sets": [0, 1]}, "b": {"outcome": "fail", "sets": [0]}}


def test_an_old_memory_is_converted_when_loaded():
    """A memory saved with a "lines" list per test loads into sets, and spelling them out gives the same lines."""
    old = {"tests_map": {"t": {"outcome": "pass", "lines": ["p/x.py:3", "p/x.py:4", "p/y.py:1"]}}}
    memory = lines.make_compact(json.loads(json.dumps(old)))
    assert "lines" not in memory["tests_map"]["t"]
    assert lines.lines_of(memory, "t") == ["p/x.py:3", "p/x.py:4", "p/y.py:1"]


def test_the_index_finds_tests_by_file_and_by_line_span():
    """Which tests ran a file, and which ran a line inside a function's span, without spelling every line out."""
    table = lines.SetTable()
    memory = {"tests_map": lines.compact_tests({"a": {"lines": ["p/x.py:10", "p/x.py:11"]},
                                                "b": {"lines": ["p/x.py:30"]},
                                                "c": {"lines": ["p/y.py:10"]}}, table),
              "line_sets": table.line_sets}
    index = lines.LineIndex(memory)
    assert index.tests_in_file("p/x.py") == {"a", "b"}
    assert index.tests_running("p/x.py", [(11, 20)]) == {"a"}
    assert index.tests_running("p/x.py", [(1, 9), (25, 40)]) == {"b"}
    assert index.tests_running("p/z.py", [(1, 100)]) == set()
    assert sorted(index.get("p/x.py")) == [("a", 10), ("a", 11), ("b", 30)]


def test_unused_sets_are_dropped_on_save():
    """After a refresh replaces tests, sets no test points at any more are removed and the rest renumbered."""
    memory = {"line_sets": [["p/x.py", "1"], ["p/x.py", "2"], ["p/y.py", "3"]],
              "tests_map": {"t": {"outcome": "pass", "sets": [0, 2]}}}
    lines.drop_unused_sets(memory)
    assert memory["line_sets"] == [["p/x.py", "1"], ["p/y.py", "3"]]
    assert memory["tests_map"]["t"]["sets"] == [0, 1]


def test_a_recording_saves_sets_not_line_strings(recorded):
    """memory.json holds line_sets and per-test set numbers, and spelled out they name real package lines."""
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    assert memory["line_sets"]
    assert all("lines" not in info and info["sets"] for info in memory["tests_map"].values())
    spelled = with_lines(memory)["tests_map"]
    assert any(line.startswith("shopkit/money.py:") for info in spelled.values() for line in info["lines"])


def test_impact_reads_a_memory_saved_the_old_way(shop):
    """A memory written before line sets (a "lines" list per test) still answers impact the same way."""
    before = json.loads(repomap(shop, "impact", "round_cents", "--json"))
    assert before["tests"], "round_cents is run by some tests"
    path = shop / ".repomap" / "memory.json"
    old = with_lines(json.loads(path.read_text()))
    for info in old["tests_map"].values():
        del info["sets"]
    del old["line_sets"]
    path.write_text(json.dumps(old))
    assert json.loads(repomap(shop, "impact", "round_cents", "--json"))["tests"] == before["tests"]
