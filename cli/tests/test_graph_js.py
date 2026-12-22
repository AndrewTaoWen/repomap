"""The code graph of a TypeScript project (examples/shopkit-ts): the source layer comes from the TypeScript reader
(decision D9), its keys line up with the recorded ones, and 'repomap graph update' re-reads an edited .ts file."""
import json, os, shutil, sqlite3, subprocess, sys

import pytest

from conftest import CLI, git

EXAMPLE = CLI / "examples" / "shopkit-ts"

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-ts")


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=True).stdout


@pytest.fixture
def recorded(tmp_path):
    """shopkit-ts in a fresh git repo, recorded. Each test gets its own copy, because some edit it."""
    project = tmp_path / "shopkit-ts"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record")
    return project


def graph_of(project):
    return sqlite3.connect(project / ".repomap" / "graph.db")


def test_the_source_layer_has_every_recorded_function(recorded):
    """Each function the tests were seen calling is also a dot read from the source, under the same key. If the
    reader and the rewriter named functions differently, the graph would show each function twice."""
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    graph = graph_of(recorded)
    read_from_source = {key for (key,) in graph.execute("SELECT key FROM dots WHERE kind = 'function'")}
    assert set(memory["functions"]) <= read_from_source


def test_code_no_test_runs_is_in_the_graph(recorded):
    """toCsv is never called by a test; the source reader still puts it in the graph, with the call it makes."""
    graph = graph_of(recorded)
    traced = graph.execute("SELECT traced FROM dots WHERE key = 'shopkit/export.ts:toCsv'").fetchone()
    assert traced == (0,)
    static_calls = graph.execute("SELECT COUNT(*) FROM arrows WHERE source = 'static' AND kind = 'calls'").fetchone()
    assert static_calls[0] > 0


def test_the_graph_tracks_the_ts_files(recorded):
    """graph.db remembers a hash of each .ts source file (not .py files), so it can tell which ones changed."""
    files = [file for (file,) in graph_of(recorded).execute("SELECT file FROM files ORDER BY file")]
    assert files == ["shopkit/cart.ts", "shopkit/catalog.ts", "shopkit/checkout.ts", "shopkit/discounts.ts",
                     "shopkit/export.ts", "shopkit/index.ts", "shopkit/money.ts", "shopkit/tax.ts"]


def test_graph_update_reads_a_new_function_from_an_edited_file(recorded):
    """After a function is added to tax.ts, 'repomap graph update' re-reads that file and the new function
    appears in the graph, not yet run by any test."""
    tax = recorded / "src" / "shopkit" / "tax.ts"
    tax.write_text(tax.read_text() + "\nexport function taxFree(amount: number): number {\n  return amount;\n}\n")

    repomap(recorded, "graph", "update")

    row = graph_of(recorded).execute("SELECT traced FROM dots WHERE key = 'shopkit/tax.ts:taxFree'").fetchone()
    assert row == (0,)
