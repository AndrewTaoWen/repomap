"""FastAPI runs a plain 'def' endpoint in a worker thread (Starlette's run_in_threadpool), and asyncio code starts
work in tasks. The function that starts in the thread or task has only the thread pool or the event loop under it,
so the recording showed no caller for it, and the Flow view hung it straight off the test. The tracer now notes
which package function is running in each context; tasks and to_thread copy that context, so the function that
handed the work over is the caller."""
import json, subprocess, sys, textwrap

from conftest import git, repomap

PKG = {
    "src/shop/__init__.py": "",
    "src/shop/app.py": """
        import asyncio
        import functools


        def price(item):
            return len(item) * 10


        def logged(function):
            @functools.wraps(function)
            def wrapper(*args):
                return function(*args)
            return wrapper


        async def handle(item):
            return await asyncio.to_thread(price, item)


        async def checkout(items):
            tasks = [asyncio.create_task(total_for(item)) for item in items]
            return sum(await asyncio.gather(*tasks))


        async def total_for(item):
            return price(item) + 1
        """,
    "tests/test_shop.py": """
        import asyncio
        import functools

        from shop.app import checkout, handle, price


        def test_thread():
            assert asyncio.run(handle("tea")) == 30


        def test_tasks():
            assert asyncio.run(checkout(["a", "bb"])) == 32


        def test_through_a_library():
            assert functools.reduce(lambda total, item: total + price(item), ["a"], 0) == 10
        """,
}


def record(tmp_path):
    project = tmp_path / "shop"
    for rel, src in PKG.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(src))
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record", "--package", "src/shop", "--python", sys.executable)
    memory = json.loads((project / ".repomap/memory.json").read_text())
    calls = json.loads((project / ".repomap/calls.json").read_text())
    edges = {(caller.split(":")[-1], callee.split(":")[-1]) for caller, callee in memory["edges"]}
    return edges, calls


def rows_of(calls, test):
    """(depth, name of the parent row's function, function) for each call-order row."""
    rows = calls[f"tests/test_shop.py::{test}"]["rows"]
    return [(row[1], rows[row[2]][3].split(":")[-1] if row[2] is not None else None, row[3].split(":")[-1])
            for row in rows]


def test_a_function_run_in_a_worker_thread_is_called_by_the_function_that_handed_it_over(tmp_path):
    """handle awaits asyncio.to_thread(price): price runs in a worker thread, and its caller is handle, both in the
    edges and in the call order."""
    edges, calls = record(tmp_path)
    assert ("handle", "price") in edges
    assert (2, "handle", "price") in rows_of(calls, "test_thread")


def test_a_function_run_in_a_task_is_called_by_the_function_that_made_the_task(tmp_path):
    """checkout makes a task for each item: total_for runs in those tasks, and checkout is its caller. The
    function total_for calls in the task still hangs off total_for."""
    edges, calls = record(tmp_path)
    assert ("checkout", "total_for") in edges and ("total_for", "price") in edges
    rows = rows_of(calls, "test_tasks")
    assert rows.count((2, "checkout", "total_for")) == 2
    assert rows.count((3, "total_for", "price")) == 2


def test_a_test_that_calls_through_library_code_is_still_the_caller(tmp_path):
    """The test passes price to functools.reduce through a lambda in the test file, so the test is the caller,
    and no hand-off left over from an earlier test is used."""
    edges, calls = record(tmp_path)
    assert ("<test>", "price") in edges
    assert rows_of(calls, "test_through_a_library") == [(1, None, "price")]
