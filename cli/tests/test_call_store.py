"""calls.json holds every test's calls with their values: 4.5 GB for SQLAlchemy's full suite. Loading it whole to
change one test, or to fill graph.db, would take tens of GB of memory, so it is written one test per line and read a
test at a time, while staying one JSON object."""
import json, sys

from conftest import CLI, repomap

sys.path.insert(0, str(CLI / "src"))
from repomap import callstore  # noqa: E402

RUNS = {"tests/test_a.py::test_one": {"steps": 1, "rows": [[0, 1, None, "p/x.py:f", {}, None, None]]},
        "tests/test_a.py::test_two[a:b, c]": {"steps": 0, "rows": []}}


def test_the_file_is_still_one_json_object(tmp_path):
    """Anything that reads calls.json whole gets the same dict as before."""
    callstore.save(tmp_path / "calls.json", RUNS)
    assert json.loads((tmp_path / "calls.json").read_text()) == RUNS


def test_one_test_is_read_without_the_others(tmp_path):
    """get, 'in' and items find tests by their line, names with colons, commas and spaces included."""
    callstore.save(tmp_path / "calls.json", RUNS)
    stored = callstore.StoredCalls(tmp_path / "calls.json")
    assert stored.get("tests/test_a.py::test_two[a:b, c]") == {"steps": 0, "rows": []}
    assert stored.get("missing") is None and "missing" not in stored
    assert dict(stored.items()) == RUNS and len(stored) == 2


def test_a_file_written_whole_on_one_line_still_reads(tmp_path):
    """calls.json files saved before this change (one line) are read whole."""
    (tmp_path / "calls.json").write_text(json.dumps(RUNS, separators=(",", ":")))
    stored = callstore.StoredCalls(tmp_path / "calls.json")
    assert stored.get("tests/test_a.py::test_one") == RUNS["tests/test_a.py::test_one"]
    assert dict(stored.items()) == RUNS


def test_saving_from_the_file_being_replaced_keeps_the_first_run_of_a_test(tmp_path):
    """refresh writes the re-traced runs first, then streams the old file into its own replacement."""
    path = tmp_path / "calls.json"
    callstore.save(path, RUNS)
    newer = {"steps": 5, "rows": []}
    callstore.save(path, [("tests/test_a.py::test_one", newer), *callstore.StoredCalls(path).items()])
    assert json.loads(path.read_text()) == {**RUNS, "tests/test_a.py::test_one": newer}


def test_a_recording_writes_one_test_per_line(recorded):
    """After record, calls.json starts with a line holding only '{' and has a line per test."""
    text = (recorded / ".repomap" / "calls.json").read_text()
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    assert text.startswith("{\n") and len(text.splitlines()) == len(memory["tests_map"]) + 2


def test_refresh_keeps_the_other_tests_calls(shop):
    """After an edit, refresh replaces only the re-traced tests' runs; everyone else's stay as recorded."""
    before = json.loads((shop / ".repomap" / "calls.json").read_text())
    path = shop / "src/shopkit/money.py"
    path.write_text(path.read_text().replace("def round_cents(amount):", "def round_cents(amount):\n    amount = amount", 1))
    retraced = json.loads(repomap(shop, "refresh", "--json"))["retraced"]
    after = json.loads((shop / ".repomap" / "calls.json").read_text())
    assert 0 < retraced < len(before) and set(after) == set(before)
