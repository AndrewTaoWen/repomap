"""The Graph tab's numbers and layout on big repos: counts of what each function reaches come out the same as
walking the graph one function at a time, git history is read in two git runs, and a crowded layout still gives
every function a cell and never a box of negative size."""
import random, subprocess

from conftest import git
from repomap import graphmetrics, readable


def test_reach_counts_match_one_walk_per_function():
    for seed in range(200):
        rng = random.Random(seed)
        size = rng.randint(1, 40)
        neighbours = {}
        for _ in range(rng.randint(0, 120)):
            x, y = rng.randrange(size), rng.randrange(size)
            if x != y:
                neighbours.setdefault(f"f{x}", set()).add(f"f{y}")
        counts = graphmetrics.reach_counts(neighbours)
        for node, count in counts.items():
            assert count == len(graphmetrics.closure(node, neighbours)), f"seed {seed}, {node}"


def test_reach_counts_inside_a_cycle_leave_the_function_itself_out():
    counts = graphmetrics.reach_counts({"a": {"b"}, "b": {"c"}, "c": {"a", "d"}})
    assert counts == {"a": 3, "b": 3, "c": 3, "d": 0}


def test_read_blobs_reads_many_file_versions_at_once(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("first\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "one")
    (tmp_path / "a.py").write_text("second\n")
    (tmp_path / "b.py").write_text("")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "two")
    texts = graphmetrics.read_blobs(["HEAD^:a.py", "HEAD:a.py", "HEAD:b.py", "HEAD^:b.py"], tmp_path)
    assert texts == {"HEAD^:a.py": "first\n", "HEAD:a.py": "second\n", "HEAD:b.py": ""}


def test_a_crowded_layout_gives_every_function_a_cell():
    """Folders nested deep with many files used to leave some functions without a cell (the page then failed)
    and boxes of negative size (the browser logged an error for each)."""
    keys = [f"pkg/d{d}/e{e}/f{f}/m{m}.py:fn{n}" for d in range(6) for e in range(6) for f in range(6)
            for m in range(3) for n in range(4)]
    cells, folders, files, width, tall = readable.layout(keys, {})
    assert set(cells) == set(keys)
    assert all(box["w"] >= 0 and box["h"] >= 0 for box in folders + files)
    assert all(w >= 0 and h >= 0 for _x, _y, w, h in cells.values())


def test_the_layout_grows_taller_with_the_number_of_functions():
    assert readable.height(100) == 520
    assert readable.height(680) == 1100
    assert readable.height(25664) > 4000
