"""Recording SQLAlchemy's 29,000 tests ran out of memory: the tracer made a fresh string for every line of every
test and kept every test's call rows until the end. Line keys are now made once and shared, a finished test keeps
its lines as a sorted tuple, and call rows go to a side file as each test ends."""
import importlib.util, json, os

from conftest import CLI


def private_tracer_module():
    """A copy of the tracer module of its own. When repomap records its own suite, 'import repomap_trace' would hand
    back the live tracer that is recording this very run, and these tests patch and dump it."""
    tracer_file = CLI / "src" / "repomap" / "_plugin" / "repomap_trace.py"

    # Load the file under another module name, so it never shares state with a tracer that is already running.
    spec = importlib.util.spec_from_file_location("repomap_trace_under_test", tracer_file)
    tracer_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracer_module)

    return tracer_module


# The tests below use and patch this copy, never the live tracer.
repomap_trace = private_tracer_module()


def run_lines(recorder, nodeid, code, lines):
    """Pretend the test ran these lines of 'code'."""
    recorder.lines = set()
    for line in lines:
        recorder.on_line(code, line)
    recorder.end_test(nodeid, "pass")
    recorder.finish_test(nodeid)


def test_two_tests_share_one_key_per_line(monkeypatch):
    """Two tests that run the same line hold the very same key string, not two copies of it."""
    recorder = repomap_trace.Recorder()
    monkeypatch.setattr(recorder, "is_mine", lambda code: True)
    code = run_lines.__code__
    run_lines(recorder, "t1", code, [10, 11])
    run_lines(recorder, "t2", code, [11, 12])
    first, second = recorder.tests["t1"]["lines"], recorder.tests["t2"]["lines"]
    assert isinstance(first, tuple) and list(first) == sorted(first)
    shared_key = next(key for key in first if key.endswith(":11"))
    assert any(key is shared_key for key in second)


def test_call_rows_go_to_a_side_file_and_the_last_one_wins(tmp_path, monkeypatch):
    """A test's call order is written when the test ends. If it ends twice (a failed call, then teardown), the
    output keeps the second, longer list. The side file is removed once the output is written."""
    out = tmp_path / "map.json"
    monkeypatch.setattr(repomap_trace, "OUT", str(out))
    monkeypatch.setattr(repomap_trace, "mon", type("NoMonitoring", (), {"set_events": staticmethod(lambda *a: None),
                                                                          "free_tool_id": staticmethod(lambda *a: None)}))
    recorder = repomap_trace.Recorder()
    for nodeid, rows in (("t1", [[0, 1, None, "pkg/a.py:f", None, None, None]]), ("t2", []),
                         ("t1", [[0, 1, None, "pkg/a.py:f", None, None, None], [1, 1, None, "pkg/a.py:g", None, None, None]])):
        recorder.rows, recorder.steps, recorder.cap = rows, len(rows), 500
        recorder.lines = set()
        recorder.end_test(nodeid, "pass")
    recorder.dump()
    written = json.loads(out.read_text())
    assert [len(written["calls"][nodeid]["rows"]) for nodeid in ("t1", "t2")] == [2, 0]
    assert set(written["tests"]) == {"t1", "t2"}
    assert not os.path.exists(str(out) + ".calls.jsonl")
