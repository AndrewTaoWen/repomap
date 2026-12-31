"""On SymPy (25,000 recorded functions, 14,687 tests) 'repomap flow functions' took 89 s and printed 67 MB, over the
VS Code extension's buffer, so the extension showed no lenses or hovers. The test lists are now cut to the first
TESTS_LISTED_PER_FUNCTION per function (called_in keeps the full count), and which tests ran each function's lines
is worked out a file at a time."""
import random, sys

from conftest import CLI
from test_flow_cli import flow_json

sys.path.insert(0, str(CLI / "src"))
from repomap import cli, lines  # noqa: E402


def index_of(tests_and_lines):
    table = lines.SetTable()
    memory = {"tests_map": lines.compact_tests({test: {"lines": found} for test, found in tests_and_lines.items()},
                                               table), "line_sets": table.line_sets}
    return lines.LineIndex(memory)


def test_one_pass_per_file_finds_the_same_tests_as_one_question_per_function():
    """Nested functions, functions no test ran, and spans that touch a function's first or last line all give the
    same answer as asking tests_running for each function."""
    index = index_of({"a": ["p/x.py:3", "p/x.py:12"], "b": ["p/x.py:20"], "c": ["p/x.py:5", "p/x.py:30"],
                      "d": ["p/y.py:1"]})
    functions = [("outer", 1, 25), ("outer.<locals>.inner", 10, 15), ("last", 26, 40), ("never", 41, 50),
                 ("touches_end", 20, 20)]
    each = index.tests_running_each("p/x.py", functions)
    for name, start, end in functions:
        assert each[name] == index.tests_running("p/x.py", [(start, end)]), name
    assert each["outer.<locals>.inner"] == {"a"} and each["never"] == set()


def test_one_pass_per_file_matches_on_random_recordings():
    """Random functions (some nested inside others) and random test lines: both ways agree everywhere."""
    chance = random.Random(4)
    for _ in range(50):
        tests = {f"t{n}": [f"p/x.py:{chance.randint(1, 200)}" for _ in range(chance.randint(1, 15))] for n in range(20)}
        index = index_of(tests)
        functions = []
        for n in range(15):
            start = chance.randint(1, 190)
            functions.append((f"f{n}", start, start + chance.randint(0, 60)))
        each = index.tests_running_each("p/x.py", functions)
        assert all(each[name] == index.tests_running("p/x.py", [(start, end)]) for name, start, end in functions)


def test_a_functions_test_list_is_cut_but_its_count_is_not(taskboard, monkeypatch):
    """With room for one test per function, each function lists its shortest test, and called_in still counts
    every test whose call order includes it."""
    full = {f["key"]: f for f in flow_json(taskboard, "functions")}
    monkeypatch.chdir(taskboard)  # the recording is read from .repomap/ in the current folder
    monkeypatch.setattr(cli, "TESTS_LISTED_PER_FUNCTION", 1)

    cut = {f["key"]: f for f in cli.flow_functions()}

    assert cut.keys() == full.keys()
    for key, function in cut.items():
        assert function["tests"] == full[key]["tests"][:1]
        assert function["called_in"] == len(full[key]["tests"])
        assert function["ran_by"] == full[key]["ran_by"]
    assert any(function["called_in"] > 1 for function in cut.values())
