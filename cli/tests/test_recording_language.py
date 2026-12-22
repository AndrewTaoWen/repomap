"""A recording, and the code graph built from it, say which language the tests are written in. Recordings made
before this change don't say, and are read as Python."""
import json
import sqlite3

from conftest import repomap


def test_a_new_recording_and_its_graph_say_they_are_python(shop):
    """A recording names its language, and so does graph.db, so editors and later commands can tell a Python
    recording from a TypeScript one without guessing from file names."""
    memory = json.loads((shop / ".repomap/memory.json").read_text())
    assert memory["language"] == "python"
    assert json.loads(repomap(shop, "status", "--json"))["language"] == "python"

    repomap(shop, "graph", "update")
    meta = dict(sqlite3.connect(shop / ".repomap/graph.db").execute("SELECT key, value FROM meta"))
    assert meta["language"] == "python"
    assert json.loads(repomap(shop, "graph", "show", "--json"))["language"] == "python"


def test_an_older_recording_without_a_language_reports_python(shop):
    """Recordings saved before this change have no 'language'; status must still answer Python for them."""
    path = shop / ".repomap/memory.json"
    memory = json.loads(path.read_text())
    del memory["language"]
    path.write_text(json.dumps(memory))

    assert json.loads(repomap(shop, "status", "--json"))["language"] == "python"
