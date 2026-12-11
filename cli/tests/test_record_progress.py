"""Recording SQLAlchemy's tests took over ten minutes with no output at all, so there was no way to tell a slow
recording from a stuck one. 'repomap record' now says how many tests have finished, how long it has taken and
about how long is left: on one line that updates in place on a terminal, and every 30 seconds in a log."""
import subprocess, sys
from textwrap import dedent

from conftest import CLI, git

sys.path.insert(0, str(CLI / "src"))
from repomap import cli  # noqa: E402


def test_progress_line_says_how_far_and_how_long_is_left():
    """A third of the way in after a minute, about two more minutes are left."""
    line = cli.progress_line("Recording", 1234, 3702, 60)
    assert line == "Recording: 1,234 of 3,702 tests (33%), 1m 00s so far, about 2m 00s left"


def test_finished_or_not_started_runs_have_no_time_left():
    """Nothing is left to estimate once every test ran, nor before the first one finishes."""
    assert cli.progress_line("Recording", 5, 5, 7) == "Recording: 5 of 5 tests (100%), 7s so far"
    assert cli.progress_line("Recording", 0, 5, 3) == "Recording: 0 of 5 tests (0%), 3s so far"


def test_long_durations_are_shown_in_hours():
    """Over an hour reads as hours and minutes."""
    assert cli.duration(3 * 3600 + 5 * 60 + 9) == "3h 05m"


def test_record_writes_how_many_tests_ran_to_stderr(tmp_path):
    """A recording run from a script or CI (stderr is not a terminal) ends with a line that says how many of the
    tests ran, and the normal output is unchanged."""
    (tmp_path / "calc").mkdir()
    (tmp_path / "calc" / "__init__.py").write_text("def add(a, b):\n    return a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(dedent('''\
        from calc import add


        def test_one():
            assert add(1, 1) == 2


        def test_two():
            assert add(1, 2) == 3


        def test_three():
            assert add(1, 3) == 4
        '''))
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "init")
    result = subprocess.run([sys.executable, "-m", "repomap", "record", "--package", "calc", "--python",
                             sys.executable], cwd=tmp_path, capture_output=True, text=True, check=True,
                            env={"PYTHONPATH": str(CLI / "src"), "PATH": "/usr/bin:/bin"})
    assert "Recording: 3 of 3 tests (100%)" in result.stderr
    assert "Recording:" not in result.stdout


def test_a_keyword_counts_only_the_tests_it_picks(tmp_path):
    """With -k, the total is the tests that will run, not every test in the files."""
    progress = tmp_path / "progress"
    (tmp_path / "test_some.py").write_text("def test_apple():\n    pass\n\n\ndef test_banana():\n    pass\n")
    plugin = CLI / "src" / "repomap" / "_plugin"
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "repomap_trace", "-k", "apple", "test_some.py"],
                   cwd=tmp_path, capture_output=True, text=True,
                   env={"PYTHONPATH": str(plugin), "PATH": "/usr/bin:/bin", "REPOMAP_PROGRESS": str(progress),
                        "REPOMAP_ROOT": str(tmp_path / "nothing"), "REPOMAP_OUT": str(tmp_path / "map.json")})
    assert progress.read_text() == "1 1"
