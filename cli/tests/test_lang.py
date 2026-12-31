"""The language seam: the parts of repomap that depend on the project's language go through an adapter, and a
recording that doesn't name its language is read as Python, so every existing recording keeps working."""
import json, sys

import pytest

from repomap import cli, lang
from repomap.lang import python


def test_a_recording_without_a_language_uses_the_python_adapter():
    """Recordings made before languages were told apart say nothing about language; they must still be Python."""
    assert lang.for_recording({}) is python
    assert lang.for_recording({"language": "python"}) is python


def test_an_unknown_language_stops_with_a_clear_message():
    """A recording from a newer repomap (say, a language this version lacks) must stop and say why, not crash."""
    with pytest.raises(SystemExit, match="'cobol'"):
        lang.for_recording({"language": "cobol"})


def test_the_pytest_command_is_built_by_the_adapter(tmp_path):
    """The CLI's traced_pytest gives exactly what the Python adapter builds: pytest with the tracer plugin, the
    recording's own pytest arguments, then the tests to run."""
    memory = {"package": str(tmp_path / "src" / "pkg"), "python": sys.executable, "pytest_args": ["-x"]}
    command, env = cli.traced_pytest(memory, ["tests/test_a.py"], tmp_path / "map.json", plugin="repomap_replay")

    assert command == python.traced_test_command(memory, ["tests/test_a.py"], tmp_path / "map.json",
                                                 plugin="repomap_replay")[0]
    assert command[:3] == [sys.executable, "-m", "pytest"]
    assert command[command.index("repomap_trace") + 1:] == ["-p", "repomap_replay", "-x", "tests/test_a.py"]
    assert env["REPOMAP_OUT"] == str(tmp_path / "map.json")
    assert str(python.PLUGIN) in env["PYTHONPATH"]


def test_source_files_are_the_package_python_files_sorted(tmp_path):
    """Only .py files inside the package count as its source, in a stable order."""
    package = tmp_path / "pkg"
    (package / "sub").mkdir(parents=True)
    for name in ("b.py", "a.py", "sub/c.py", "notes.txt"):
        (package / name).write_text("")

    assert [path.removeprefix(str(package) + "/") for path in python.source_files(package)] == \
        ["a.py", "b.py", "sub/c.py"]


def test_parse_error_gives_the_line_and_reason(tmp_path):
    """A file that doesn't parse reports its line, so refresh can say where it broke; a good file reports nothing."""
    good, bad = tmp_path / "good.py", tmp_path / "bad.py"
    good.write_text("x = 1\n")
    bad.write_text("x = 1\ndef broken(:\n")

    assert python.parse_error(good) is None
    line, message = python.parse_error(bad)
    assert line == 2 and message


def test_could_not_run_tells_failing_tests_apart_from_a_broken_run():
    """Failing tests still ran, so they are fine; a collection error (pytest exit 2) is not, and its error lines are
    what the user needs to see."""
    assert python.could_not_run(0, "") is None
    assert python.could_not_run(1, "1 failed") is None
    assert python.could_not_run(5, "no tests ran") is None
    assert python.could_not_run(2, "collecting...\nERROR tests/test_a.py\nE   ImportError: no x\n") == \
        ["ERROR tests/test_a.py", "E   ImportError: no x"]


def test_check_source_names_the_broken_file_and_line(tmp_path, monkeypatch):
    """refresh stops before tracing when a changed file doesn't parse, and the message keeps its old shape
    ('path:LINE is not valid Python (reason)'), which users and tests already rely on."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("def broken(:\n")
    memory = {"package": "pkg", "hashes": {}}

    with pytest.raises(SystemExit, match=r"pkg/mod.py:1 is not valid Python \("):
        cli.check_source(memory)


def test_guess_package_and_interpreter(tmp_path, monkeypatch):
    """With one package under src/ and a .venv, both are found; with none, guess_package says so instead of guessing."""
    monkeypatch.chdir(tmp_path)
    assert python.guess_package() is None
    assert python.guess_interpreter() == sys.executable

    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "__init__.py").write_text("")
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python").write_text("")

    assert python.guess_package() == "src/pkg"
    assert python.guess_interpreter() == str(tmp_path / ".venv" / "bin" / "python")


def test_a_vitest_project_is_detected_as_javascript(tmp_path):
    """With no --language, a folder whose package.json lists vitest (and has no Python project files) is recorded as
    JavaScript; adding a pyproject.toml makes it Python, because mixed folders default to the existing behaviour."""
    import json

    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "5.1.2"}}))
    assert lang.detect(tmp_path) == "javascript"

    (tmp_path / "pyproject.toml").write_text("")
    assert lang.detect(tmp_path) == "python"


def test_javascript_source_files_leave_out_tests_types_and_installed_packages(tmp_path):
    """Only the project's own code counts: not *.test.ts, *.d.ts, or anything under node_modules."""
    from repomap.lang import javascript

    package = tmp_path / "src" / "lib"
    for name in ("a.ts", "b.tsx", "c.js", "a.test.ts", "types.d.ts", "notes.md", "node_modules/x/index.js"):
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text("")

    found = [path.removeprefix(str(package) + "/") for path in javascript.source_files(package)]
    assert found == ["a.ts", "b.tsx", "c.js"]


def test_javascript_package_guess(tmp_path, monkeypatch):
    """One folder of code under src/ is the package; code directly in src/ makes src/ the package."""
    from repomap.lang import javascript

    monkeypatch.chdir(tmp_path)
    assert javascript.guess_package() is None

    (tmp_path / "src" / "shop").mkdir(parents=True)
    (tmp_path / "src" / "shop" / "cart.ts").write_text("")
    assert javascript.guess_package() == "src/shop"

    (tmp_path / "src" / "index.ts").write_text("")
    assert javascript.guess_package() == "src"


def test_files_are_read_by_the_adapter_for_their_extension():
    """impact and refresh read each changed file to find the function around a line; a .ts file must go to the
    TypeScript reader and a .py file to Python's, whatever the recording's language."""
    assert lang.for_file("shopkit/cart.ts") is lang.javascript
    assert lang.for_file("app/view.tsx") is lang.javascript
    assert lang.for_file("pkg/mod.py") is python


def test_a_file_and_line_target_can_name_a_typescript_file():
    """'repomap impact shopkit/cart.ts:12' names a line, the same as 'pkg/mod.py:12' always could."""
    assert cli.FILE_AND_LINE.match("shopkit/cart.ts:12").groups() == ("shopkit/cart.ts", "12")
    assert cli.FILE_AND_LINE.match("pkg/mod.py:7").groups() == ("pkg/mod.py", "7")
    assert cli.FILE_AND_LINE.match("Cart.add") is None


def test_js_modules_are_shown_by_their_path():
    """Callers are grouped by module; 'shopkit/checkout' reads better for a TS file than 'shopkit.checkout.ts'."""
    assert cli.module("shopkit/checkout.ts:total") == "shopkit/checkout"
    assert cli.module("pkg/sub/__init__.py:f") == "pkg.sub"


def install_vitest(folder, version):
    """A stand-in for an installed Vitest of the given version: just its package.json."""
    (folder / "node_modules" / "vitest").mkdir(parents=True)
    (folder / "node_modules" / "vitest" / "package.json").write_text(json.dumps({"version": version}))


def test_the_vitest_command_runs_exactly_the_named_tests(tmp_path, monkeypatch):
    """The 'Run them' line for a JS recording passes Vitest the test files and a name pattern built from the
    'file::describe::name' ids, joined with ' > ' as Vitest 5 names tests, with regex characters escaped."""
    monkeypatch.chdir(tmp_path)
    install_vitest(tmp_path, "5.1.2")
    tests = ["tests/cart.test.ts::Cart::item count", "tests/money.test.ts::round (half up)"]
    command = lang.javascript.run_command({}, tests)
    assert command == ("npx vitest run tests/cart.test.ts tests/money.test.ts "
                       "-t '^(Cart > item count|round \\(half up\\))$'")


def test_the_vitest_name_pattern_follows_the_installed_version(tmp_path):
    """Vitest spells full names differently by version: superstruct's Vitest 1.6 skipped every test when given the
    ' > ' names Vitest 5 uses, so refresh and 'call --from' ran nothing there."""
    tests = ["tests/cart.test.ts::Cart::adds"]
    expected = {"1.6.1": "^ ?(Cart adds)$", "3.2.7": "^(Cart adds)$", "5.1.2": "^(Cart > adds)$",
                "4.1.12": "^ ?(Cart(?: > | )adds)$"}

    for version, pattern in expected.items():
        folder = tmp_path / version
        install_vitest(folder, version)
        assert lang.vitest.name_pattern(tests, folder) == pattern

    # no Vitest found: a pattern that takes either spelling
    assert lang.vitest.name_pattern(tests, tmp_path / "nowhere") == "^ ?(Cart(?: > | )adds)$"


def test_every_test_of_a_file_is_run_by_naming_the_file(tmp_path, monkeypatch):
    """When the tests are all the recorded tests of their files, the command names just the files (Mocha aside). On
    superstruct a change reached 219 of 225 tests, and a pattern of 219 names is a wall of text nobody can check."""
    monkeypatch.chdir(tmp_path)
    install_vitest(tmp_path, "5.1.2")
    recorded = {"tests/cart.test.ts::Cart::adds": [], "tests/cart.test.ts::Cart::removes": [],
                "tests/money.test.ts::rounds": []}
    memory = {"tests_map": recorded}

    every_cart_test = ["tests/cart.test.ts::Cart::adds", "tests/cart.test.ts::Cart::removes"]
    assert lang.javascript.run_command(memory, every_cart_test) == "npx vitest run tests/cart.test.ts"

    assert lang.javascript.run_command({**memory, "runner": "jest"}, every_cart_test) == "npx jest tests/cart.test.ts"

    # Mocha keeps its pattern, since a .mocharc 'spec' would add the project's other test files back
    mocha = lang.javascript.run_command({**memory, "runner": "mocha"}, every_cart_test)
    assert mocha.endswith("--grep '^(Cart adds|Cart removes)$'")

    one_cart_test = ["tests/cart.test.ts::Cart::adds"]
    assert lang.javascript.run_command(memory, one_cart_test).endswith("-t '^(Cart > adds)$'")


def test_a_python_command_names_test_files_past_40_tests():
    """Past 40 tests, pytest is given their test files; up to 40, each test once, without its '[case]'."""
    memory = {"python": "python3"}
    many = [f"tests/test_a.py::test_{number}" for number in range(30)] + [
        f"tests/test_b.py::test_{number}" for number in range(15)]
    assert lang.python.run_command(memory, many) == "python3 -m pytest -q tests/test_a.py tests/test_b.py"

    few = ["tests/test_a.py::test_x[1]", "tests/test_a.py::test_x[2]"]
    assert lang.python.run_command(memory, few) == "python3 -m pytest -q tests/test_a.py::test_x"


def test_refresh_runs_single_vitest_tests_by_name_but_whole_files_as_files(tmp_path, monkeypatch):
    """Refresh passes test ids; Vitest gets their files plus a name pattern. A bare file keeps all its tests, so
    then no pattern is added."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    install_vitest(tmp_path, "5.1.2")
    (tmp_path / "node_modules" / "vitest" / "vitest.mjs").write_text("")
    memory = {"package": "src", "python": "node"}

    by_id, _ = lang.javascript.traced_test_command(memory, ["tests/a.test.ts::adds"], tmp_path / "out.json")
    assert by_id[-3:] == ["-t", "^(adds)$", "tests/a.test.ts"]

    by_file, _ = lang.javascript.traced_test_command(memory, ["tests/a.test.ts"], tmp_path / "out.json")
    assert "-t" not in by_file


def test_a_js_recording_without_a_runner_is_a_vitest_recording():
    """JS recordings made before runners were told apart were all made with Vitest, so they must keep working."""
    assert lang.javascript.runner_for({}) is lang.vitest
    assert lang.javascript.runner_for({"runner": "vitest"}) is lang.vitest


def test_an_unknown_runner_stops_with_the_ones_repomap_knows():
    """A recording made with a runner this version can't drive stops with a message, not a KeyError."""
    with pytest.raises(SystemExit, match="'karma'.*vitest"):
        lang.javascript.runner_for({"runner": "karma"})


def test_the_runner_is_read_from_package_json(tmp_path):
    """record picks the runner the project lists in package.json; a project with none isn't a JS project to it."""
    (tmp_path / "package.json").write_text('{"devDependencies": {"vitest": "5.1.2"}}')
    assert lang.javascript.detect_runner(tmp_path) == "vitest"

    (tmp_path / "package.json").write_text('{"devDependencies": {"left-pad": "1.0.0"}}')
    assert lang.javascript.detect_runner(tmp_path) is None
    assert not lang.javascript.is_project(tmp_path)


def test_a_jest_project_is_recorded_with_jest(tmp_path):
    """package.json listing jest (or with a 'jest' section) means the Jest runner, and a JavaScript project."""
    (tmp_path / "package.json").write_text('{"devDependencies": {"jest": "30.5.2"}}')
    assert lang.javascript.detect_runner(tmp_path) == "jest"
    assert lang.detect(tmp_path) == "javascript"

    (tmp_path / "package.json").write_text('{"jest": {"testEnvironment": "node"}}')
    assert lang.javascript.detect_runner(tmp_path) == "jest"


def test_the_jest_command_names_tests_with_spaces():
    """Jest's '-t' matches a test's describe blocks and name joined by single spaces, not Vitest's ' > '."""
    command = lang.javascript.run_command({"runner": "jest"}, ["tests/cart.test.ts::Cart::item count"])
    assert command == "npx jest tests/cart.test.ts -t '^(Cart item count)$'"


def test_jest_failing_tests_are_not_a_broken_run():
    """Jest exits with 1 both when tests fail and when it can't start; only a run prints the 'Tests:' summary."""
    assert lang.jest.could_not_run(1, "FAIL tests/a.test.ts\nTests:       1 failed, 3 passed, 4 total\n") is None
    assert lang.jest.could_not_run(1, "● Validation Error:\n  Module ts-jest in the transform option was not found.") \
        == ["● Validation Error:"]


def test_a_node_test_project_is_found_from_its_test_script(tmp_path):
    """node:test needs no package, so its 'test' script is the sign: 'node ... --test'. The flags before '--test' are
    the project's loader, kept so repomap runs the tests the same way."""
    (tmp_path / "package.json").write_text('{"scripts": {"test": "node --import tsx --test tests/*.test.ts"}}')
    assert lang.javascript.detect_runner(tmp_path) == "node-test"
    assert lang.node_test.script_parts(tmp_path) == (["--import", "tsx"], ["tests/*.test.ts"])

    (tmp_path / "package.json").write_text('{"scripts": {"test": "mocha"}}')
    assert lang.javascript.detect_runner(tmp_path) is None


def test_the_node_test_command_names_tests_with_spaces(tmp_path, monkeypatch):
    """'--test-name-pattern' matches a test's describe blocks and name joined by spaces; the printed command keeps
    the project's loader flags so it runs as 'npm test' would."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "package.json").write_text('{"scripts": {"test": "node --import tsx --test"}}')
    command = lang.javascript.run_command({"runner": "node-test"}, ["tests/cart.test.ts::Cart::item count"])
    assert command == "node --import tsx --test --test-name-pattern '^(Cart item count)$' tests/cart.test.ts"


def test_a_mocha_project_is_recorded_with_mocha(tmp_path):
    """package.json listing mocha means the Mocha runner."""
    (tmp_path / "package.json").write_text('{"devDependencies": {"mocha": "11.8.2"}}')
    assert lang.javascript.detect_runner(tmp_path) == "mocha"


def test_the_mocha_command_greps_full_titles():
    """Mocha's '--grep' matches a test's describe blocks and title joined by spaces."""
    command = lang.javascript.run_command({"runner": "mocha"}, ["tests/cart.test.ts::Cart::item count"])
    assert command == "npx mocha tests/cart.test.ts --grep '^(Cart item count)$'"


def test_mocha_failing_tests_are_not_a_broken_run():
    """Mocha exits with the number of failures; a run that printed its summary ran, whatever the exit code."""
    assert lang.mocha.could_not_run(2, "  16 passing (20ms)\n  2 failing\n") is None
    assert lang.mocha.could_not_run(1, "Error: Cannot find module 'tsx'") == ["Error: Cannot find module 'tsx'"]


def test_trace_puts_repomaps_import_after_nodes_own_flags(tmp_path, monkeypatch):
    """'repomap trace -- node --import tsx --env-file .env app.ts a' keeps Node's flags first, so the project's
    loader is registered before repomap's, which then sees compiled code; 'npx tsx app.ts' becomes Node with tsx."""
    from repomap.lang import javascript
    monkeypatch.chdir(tmp_path)
    memory = {"package": "src", "python": "node"}

    command, env = javascript.trace_command(["node", "--import", "tsx", "--env-file", ".env", "app.ts", "a"], memory,
                                            tmp_path / "out.json", tmp_path / "result.json")
    register = str((tmp_path / ".repomap" / "trace" / "register.mjs").resolve())
    assert command == ["node", "--import", "tsx", "--env-file", ".env", "--import", register, "app.ts", "a"]
    assert env["REPOMAP_RESULT"] == str(tmp_path / "result.json")

    command, _ = javascript.trace_command(["npx", "tsx", "app.ts"], memory, tmp_path / "o", tmp_path / "r")
    assert command == ["node", "--import", "tsx", "--import", register, "app.ts"]
