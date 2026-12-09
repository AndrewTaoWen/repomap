"""Spark runs a function given to udf() or rdd.map() in its own worker processes, which the tracer never sees, so
impact on that function missed the tests that use it through Spark (in the stress test's Spark app, 4 of the 27 tests
a bug broke). impact now reads the source for those hand-offs and adds the tests of the code that uses them. Child processes are
traced too now (test_worker_tracing.py); this reading of the source covers workers that can't be, so it is tested here
with that tracing off.

The project here fakes Spark: its udf() runs the function in a child process, as Spark's workers do."""
import json, sys, textwrap

import pytest

from conftest import git, repomap
from repomap import workers

FILES = {
    "pkg/__init__.py": "",
    "pkg/engine.py": '''
        import json, subprocess, sys

        def udf(f, return_type=None):
            """Like Spark: the function runs in another process."""
            def run(*args):
                code = (f"import json, sys; from {f.__module__} import {f.__name__} as g; "
                        "print(json.dumps(g(*json.loads(sys.argv[1]))))")
                done = subprocess.run([sys.executable, "-c", code, json.dumps(args)], capture_output=True, text=True,
                                      check=True)
                return json.loads(done.stdout)
            return run

        class Rows:
            def __init__(self, items):
                self.items = items

            def map(self, f):
                return Rows([udf(f)(item) for item in self.items])
    ''',
    "pkg/parsing.py": '''
        def normalize(name):
            return name.strip().title()

        def loud(name):
            return name.upper()
    ''',
    "pkg/transform.py": '''
        from pkg import parsing
        from pkg.engine import Rows, udf
        from pkg.parsing import normalize

        normalize_udf = udf(normalize, "string")

        def clean(names):
            return [normalize_udf(name) for name in names]

        def shout(names):
            return Rows(names).map(parsing.loud).items
    ''',
    "tests/test_transform.py": '''
        from pkg.transform import clean, shout

        def test_clean():
            assert clean([" ada lovelace "]) == ["Ada Lovelace"]

        def test_shout():
            assert shout(["hi"]) == ["HI"]

        def test_nothing_spark():
            assert 1 + 1 == 2
    ''',
}


@pytest.fixture(scope="module")
def fake_spark(tmp_path_factory):
    d = tmp_path_factory.mktemp("fakespark") / "app"
    for name, text in FILES.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(textwrap.dedent(text).lstrip())
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    # without tracing the child processes, as when Spark's workers run another Python (repomap_worker traces them)
    repomap(d, "record", "--package", "pkg", "--python", sys.executable, "--no-subprocesses")
    return d


def test_a_function_given_to_udf_gets_the_tests_that_call_the_udf(fake_spark):
    result = json.loads(repomap(fake_spark, "impact", "normalize", "--json"))
    assert result["tests"] == ["tests/test_transform.py::test_clean"]
    assert result["in_spark_workers"] == {"pkg/parsing.py:normalize": ["pkg/transform.py:clean"]}
    assert "pkg/parsing.py:normalize" not in result["untested"]


def test_a_function_given_to_map_gets_the_tests_of_the_function_that_maps(fake_spark):
    result = json.loads(repomap(fake_spark, "impact", "loud", "--json"))
    assert result["tests"] == ["tests/test_transform.py::test_shout"]
    assert result["in_spark_workers"] == {"pkg/parsing.py:loud": ["pkg/transform.py:shout"]}


def test_graph_impact_adds_them_too(fake_spark):
    repomap(fake_spark, "graph", "update")
    result = json.loads(repomap(fake_spark, "impact", "normalize", "--graph", "--json"))
    assert {test["test"]: test["reason"] for test in result["tests"]} == \
        {"tests/test_transform.py::test_clean": "uses it through Spark"}


def test_the_text_output_says_where_the_function_runs(fake_spark):
    out = repomap(fake_spark, "impact", "normalize")
    assert "Runs in Spark's worker processes" in out and "normalize  <- clean" in out


def test_a_udf_decorator_counts_the_functions_that_call_it(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "jobs.py").write_text(textwrap.dedent('''
        from pyspark.sql.functions import pandas_udf

        @pandas_udf("double")
        def score(values):
            return values * 2

        def scored(df):
            return df.select(score(df.x))

        def unrelated(df):
            return df.count()
    '''))
    memory = dict(package=str(tmp_path / "pkg"), prefix=str(tmp_path) + "/")
    assert workers.worker_functions(memory, {"pkg/jobs.py:score"}) == {"pkg/jobs.py:score": {"pkg/jobs.py:scored"}}


def test_ordinary_calls_are_not_hand_offs(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "plain.py").write_text(textwrap.dedent('''
        def double(x):
            return 2 * x

        def run(xs):
            return list(map(double, xs)) + [double(1)]
    '''))
    memory = dict(package=str(tmp_path / "pkg"), prefix=str(tmp_path) + "/")
    assert workers.worker_functions(memory, {"pkg/plain.py:double"}) == {}
