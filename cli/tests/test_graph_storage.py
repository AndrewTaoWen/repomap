"""Each test's calls in order are stored in graph.db with every distinct test name, function and value kept once
(table strings), so a recording whose tests pass the same values again and again stays small. On pyarrow the graph
went from 466 MB to 134 MB. Readers still see one test_calls row per call."""
import json, sqlite3

from repomap import graph

RUN = {"steps": 3, "truncated": False, "call_seq": 0, "teardown_seq": None, "rows": [
    [0, 1, None, "pkg/a.py:f", {"x": {"type": "int", "repr": "1"}}, {"type": "int", "repr": "2"}, None],
    [1, 2, 0, "pkg/a.py:g", {"x": {"type": "int", "repr": "1"}}, None, "ValueError"],
    [2, 1, None, "pkg/a.py:f", {"x": {"type": "int", "repr": "1"}}, {"type": "int", "repr": "2"}, None]]}
MEMORY = {"functions": {"pkg/a.py:f": {"first": 1}, "pkg/a.py:g": {"first": 5}}, "edges": [], "tests_map": {}}


def rows_of(db, test):
    return [[row["seq"], row["depth"], row["parent_seq"], row["function"], row["args"], row["ret"], row["raised"]]
            for row in graph.test_calls(db, test)]


def test_calls_read_back_the_same_as_they_were_stored(tmp_path):
    db = graph.connect(tmp_path / "graph.db")
    with db:
        graph.put_runtime(db, MEMORY, {"t::a": RUN, "t::b": RUN})
    assert rows_of(db, "t::a") == RUN["rows"] == rows_of(db, "t::b")


def test_a_value_used_many_times_is_stored_once(tmp_path):
    db = graph.connect(tmp_path / "graph.db")
    with db:
        graph.put_runtime(db, MEMORY, {f"t::{n}": RUN for n in range(50)})
    texts = [text for (text,) in db.execute("SELECT text FROM strings")]
    assert len(texts) == len(set(texts))
    assert texts.count(json.dumps({"x": {"type": "int", "repr": "1"}})) == 1
    assert db.execute("SELECT COUNT(*) FROM test_calls").fetchone()[0] == 150


def test_storing_one_test_again_replaces_only_its_calls(tmp_path):
    db = graph.connect(tmp_path / "graph.db")
    with db:
        graph.put_runtime(db, MEMORY, {"t::a": RUN, "t::b": RUN})
        graph.put_test_run(db, "t::a", dict(RUN, steps=1, rows=RUN["rows"][:1]))
    assert rows_of(db, "t::a") == RUN["rows"][:1]
    assert rows_of(db, "t::b") == RUN["rows"]


def test_a_graph_from_before_is_moved_over_when_opened(tmp_path):
    path = tmp_path / "graph.db"
    old = sqlite3.connect(path)
    old.executescript("""CREATE TABLE test_calls(test TEXT NOT NULL, seq INT NOT NULL, depth INT NOT NULL,
        parent_seq INT, function TEXT NOT NULL, args TEXT, ret TEXT, raised TEXT, PRIMARY KEY(test, seq));
        CREATE INDEX test_calls_function ON test_calls(function);""")
    old.executemany("INSERT INTO test_calls VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    [("t::a", seq, depth, parent, function, json.dumps(args) if args else None,
                      json.dumps(ret) if ret else None, raised) for seq, depth, parent, function, args, ret, raised
                     in RUN["rows"]])
    old.commit()
    old.close()
    db = graph.connect(path)
    assert rows_of(db, "t::a") == RUN["rows"]
    kinds = dict(db.execute("SELECT name, type FROM sqlite_master WHERE name IN ('test_calls', 'old_test_calls')"))
    assert kinds == {"test_calls": "view"}
    assert rows_of(graph.connect(path), "t::a") == RUN["rows"], "opening it again changes nothing"
