"""Python processes the tests start are traced too: Spark's workers (which run UDFs and rdd.map functions), and any
subprocess or multiprocessing child. What they run counts for the test that was running, so impact picks the tests
that reach a function only through Spark. The project here fakes Spark: its udf() runs the function in a child
process, as Spark's workers do (test_spark_workers.py has it)."""
import json, os, shutil, subprocess, sys, textwrap

import pytest

from conftest import with_lines, git, repomap
from test_spark_workers import FILES

EXITS_AT_ONCE = '''
    import os, subprocess, sys

    def by_exit(name):
        """A child that leaves with os._exit, as Spark's forked workers do, which skips atexit."""
        code = f"import os; from pkg.parsing import loud; loud({name!r}); os._exit(0)"
        subprocess.run([sys.executable, "-c", code], check=True)
'''


def make(tmp_path, *record_args, extra=None):
    d = tmp_path / "app"
    for name, text in {**FILES, **(extra or {})}.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(textwrap.dedent(text).lstrip())
    git(d, "init", "-q")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    repomap(d, "record", "--package", "pkg", "--python", sys.executable, *record_args)
    return d, with_lines(json.loads((d / ".repomap" / "memory.json").read_text()))


def lines_in(memory, test, path="pkg/parsing.py"):
    return sorted(int(line.rsplit(":", 1)[1]) for line in memory["tests_map"][test]["lines"] if line.startswith(path))


@pytest.fixture(scope="module")
def traced(tmp_path_factory):
    return make(tmp_path_factory.mktemp("traced"))


def test_what_a_child_process_runs_counts_for_the_test_that_started_it(traced):
    _, memory = traced
    # parsing.py: normalize is lines 1-2, loud 4-5; only the function bodies count, not the child's own imports
    assert lines_in(memory, "tests/test_transform.py::test_clean") == [2]
    assert lines_in(memory, "tests/test_transform.py::test_shout") == [5]
    assert lines_in(memory, "tests/test_transform.py::test_nothing_spark") == []


def test_impact_picks_the_tests_from_the_trace(traced):
    repo, _ = traced
    result = json.loads(repomap(repo, "impact", "normalize", "--json"))
    assert result["tests"] == ["tests/test_transform.py::test_clean"]
    assert result["changed_tests"] == {"pkg/parsing.py:normalize": 1}


def test_a_child_s_calls_and_values_are_added_to_the_function(traced):
    _, memory = traced
    normalize = memory["functions"]["pkg/parsing.py:normalize"]
    assert normalize["calls"] == 1
    assert normalize["args"]["name"]["types"] == {"str": 1}
    assert normalize["returns"]["types"] == {"str": 1}


def test_a_child_that_leaves_with_os_exit_is_still_counted(tmp_path):
    extra = {"pkg/exits.py": EXITS_AT_ONCE, "tests/test_exits.py": '''
        from pkg.exits import by_exit

        def test_by_exit():
            by_exit("hi")
    '''}
    _, memory = make(tmp_path, extra=extra)
    assert lines_in(memory, "tests/test_exits.py::test_by_exit") == [5]


def test_no_subprocesses_traces_only_the_test_process(tmp_path):
    _, memory = make(tmp_path, "--no-subprocesses")
    assert lines_in(memory, "tests/test_transform.py::test_clean") == []
    assert memory["trace_opts"]["subprocesses"] is False


def test_the_project_s_own_sitecustomize_still_runs(tmp_path):
    extra = {"sitecustomize.py": '''
        import os
        os.environ["PROJECT_SITE"] = "ran"
    ''', "tests/test_site.py": '''
        import subprocess, sys

        def test_site():
            code = "import os; print(os.environ.get('PROJECT_SITE'))"
            assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "ran"
    '''}
    d, memory = make(tmp_path, extra=extra)
    assert memory["tests_map"]["tests/test_site.py::test_site"]["outcome"] == "pass"


@pytest.mark.skipif(shutil.which("java") is None, reason="Spark needs Java")
def test_a_real_spark_udf_counts_for_its_test(tmp_path):
    pytest.importorskip("pyspark")
    extra = {"pkg/job.py": '''
        from pyspark.sql import SparkSession, functions as F

        from pkg.parsing import normalize

        def tidy(names):
            spark = (SparkSession.builder.master("local[1]").config("spark.ui.enabled", "false")
                     .config("spark.sql.execution.pythonUDF.arrow.enabled", "false").getOrCreate())
            frame = spark.createDataFrame([(name,) for name in names], ["name"])
            return [row.name for row in frame.select(F.udf(normalize)("name").alias("name")).collect()]
    ''', "tests/test_job.py": '''
        from pkg.job import tidy

        def test_tidy():
            assert tidy([" ada "]) == ["Ada"]
    '''}
    _, memory = make(tmp_path, "--tests", "tests/test_job.py", extra=extra)
    assert memory["tests_map"]["tests/test_job.py::test_tidy"]["outcome"] == "pass"
    assert lines_in(memory, "tests/test_job.py::test_tidy") == [2]
