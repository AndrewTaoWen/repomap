"""SQLAlchemy's full suite (29,000 tests) takes well over an hour to record, and the recording never finished: the
machine restarted twice and each restart lost everything. 'record --part-size N' records the tests a few files at a
time, saves each part as it ends, and picks up from the saved parts when it is run again."""
import gzip, json, shutil, subprocess, sys

import pytest

from conftest import CLI, SHOPKIT, git, repomap

sys.path.insert(0, str(CLI / "src"))
from repomap import parts  # noqa: E402


@pytest.fixture
def shop(tmp_path):
    """A fresh, unrecorded copy of the shopkit example in its own git repo."""
    repo = tmp_path / "shopkit"
    shutil.copytree(SHOPKIT, repo, ignore=shutil.ignore_patterns("__pycache__", ".repomap", ".pytest_cache"))
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    return repo


def record(repo, *extra):
    return json.loads(repomap(repo, "record", "--package", "src/shopkit", "--python", sys.executable, "--no-graph",
                              "--json", *extra))


def recorded(repo):
    memory = json.loads((repo / ".repomap" / "memory.json").read_text())
    calls = json.loads((repo / ".repomap" / "calls.json").read_text())
    return memory, calls


def without_addresses(calls):
    """Call order with object addresses blanked: two runs put the same objects at different addresses."""
    import re
    return json.loads(re.sub(r" at 0x[0-9a-f]+", " at 0x", json.dumps(calls)))


def test_split_keeps_test_files_whole_and_in_order():
    """Parts are whole files in pytest's order, closed once the next file would take them past the size; a file
    bigger than the size is a part by itself."""
    node_ids = ["a.py::x", "a.py::y", "b.py::x", "c.py::1", "c.py::2", "c.py::3", "c.py::4", "d.py::x"]
    assert parts.split(node_ids, 3) == [{"args": ["a.py", "b.py"], "tests": 3},
                                        {"args": ["c.py"], "tests": 4},
                                        {"args": ["d.py"], "tests": 1}]


def test_split_by_node_id_passes_the_tests_themselves():
    """When the recording picked single tests, a part lists them, so it doesn't run the rest of their file."""
    assert parts.split(["a.py::x", "a.py::y", "b.py::z"], 2, by_node_id=True) == \
        [{"args": ["a.py::x", "a.py::y"], "tests": 2}, {"args": ["b.py::z"], "tests": 1}]


def test_value_summaries_from_two_parts_add_up():
    """A function run in two parts has the calls, value types, flags and exceptions of both."""
    first = {"first": 3, "calls": 2, "args": {"x": {"types": {"int": 2}, "flags": {"zero": 1}}},
             "returns": {"types": {"str": 2}, "flags": {}}, "raises": {"ValueError": 1}}
    second = {"first": 3, "calls": 1, "args": {"x": {"types": {"int": 1}, "flags": {"negative": 1}}},
              "returns": {"types": {"NoneType": 1}, "flags": {"none": 1}}, "raises": {}}
    parts.merge_function(first, second)
    assert first == {"first": 3, "calls": 3, "args": {"x": {"types": {"int": 3}, "flags": {"zero": 1, "negative": 1}}},
                     "returns": {"types": {"str": 2, "NoneType": 1}, "flags": {"none": 1}},
                     "raises": {"ValueError": 1}}


def test_recording_in_parts_gives_the_same_memory_as_one_run(shop):
    """Every test's lines, the call graph and each test's call order come out the same as from a single run. Only
    code that runs once per process (importing the package) is counted once per part."""
    record(shop)
    whole_memory, whole_calls = recorded(shop)
    result = record(shop, "--part-size", "5", "--jobs", "2")
    memory, calls = recorded(shop)
    assert result["parts"] == 5
    assert memory["tests_map"] == whole_memory["tests_map"]
    assert memory["edges"] == whole_memory["edges"]
    assert without_addresses(calls) == without_addresses(whole_calls)
    for key, info in whole_memory["functions"].items():
        if not key.endswith(":<module>") and info["calls"] > 0 and ":" in key and "." in key.split(":", 1)[1]:
            assert memory["functions"][key] == info, key
    assert memory["parts"] == {"size": 5, "jobs": 2}
    assert not (shop / ".repomap" / "parts").exists(), "the saved parts are removed once merged"


def test_a_stopped_recording_resumes_from_the_saved_parts(shop, tmp_path, monkeypatch):
    """Parts saved before a stop are not run again: the next record runs only the missing parts, and the memory
    still has every test."""
    from repomap import cli
    folder = tmp_path / "saved-parts"
    monkeypatch.chdir(shop)
    memory = dict(package="src/shopkit", tests="tests", python=sys.executable, commit=cli.worktree_snapshot(),
                  trace_opts=dict(steps=500, values=True, subprocesses=True, repr_len=300, trust_repr=[]))
    planned = parts.plan_parts(cli, memory, cli.selection(memory), 8, folder)  # what a stopped run left behind
    assert [part["args"] for part in planned] == [["tests/test_cart.py", "tests/test_catalog.py"],
                                                  ["tests/test_checkout.py", "tests/test_discounts.py"],
                                                  ["tests/test_money.py"]]
    # pretend the first part finished before the stop: save it with a made-up test, to see it is used as saved
    with gzip.open(folder / "part-0000.json.gz", "wt") as packed:
        json.dump({"tests": {"tests/test_cart.py::made_up": {"outcome": "pass", "lines": []}}, "functions": {},
                   "edges": [], "calls": {}}, packed)
    result = subprocess.run([sys.executable, "-m", "repomap", "record", "--package", "src/shopkit", "--python",
                             sys.executable, "--no-graph", "--part-size", "8", "--parts-dir", str(folder)],
                            cwd=shop, capture_output=True, text=True, check=True,
                            env={"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"})
    assert "Resuming: 1 of 3 parts (6 tests) were already recorded." in result.stderr
    tests = recorded(shop)[0]["tests_map"]
    assert "tests/test_cart.py::made_up" in tests, "the saved part was used, not run again"
    assert not any(test.startswith("tests/test_cart.py::Test") for test in tests)
    assert any(test.startswith("tests/test_money.py") for test in tests), "the missing parts were run"


def test_a_changed_tree_starts_the_parts_over(shop, tmp_path):
    """Saved parts from other code would mix two versions: after an edit, the plan no longer matches and the
    recording starts from scratch."""
    folder = tmp_path / "saved-parts"
    folder.mkdir()
    (folder / "plan.json").write_text(json.dumps({"fingerprint": {"tree": "old"}, "parts": []}))
    (folder / "part-0000.json.gz").write_bytes(b"stale")
    result = record(shop, "--part-size", "8", "--parts-dir", str(folder))
    assert result["tests"] == 18


def test_a_cut_short_output_is_not_saved_as_a_part(tmp_path):
    """A network folder cut a 524 MB part off at 500 MB and the half-written file was saved as finished. A part only
    counts once the tracer's output ends the JSON object it began."""
    whole, cut = tmp_path / "whole.json", tmp_path / "cut.json"
    whole.write_text('{"tests": {}, "calls": {}}')
    cut.write_text('{"tests": {}, "calls": {"t": {"rows": [["la')
    assert parts.complete(whole) and not parts.complete(cut) and not parts.complete(tmp_path / "missing.json")
