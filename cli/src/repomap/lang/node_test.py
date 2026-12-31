"""The node:test runner for JavaScript/TypeScript projects: Node's own test runner (docs/typescript-design.md, D3).
It has no plugin hook or test environment, so 'repomap record' writes two small files into .repomap/node/:

  register.mjs   loaded with '--import' after the project's own loader (tsx...): it adds a module load hook that
                 rewrites package files as Node loads them, and in each test file's process, root beforeEach and
                 afterEach hooks that tell the recorder when each test starts and ends
  reporter.mjs   a test reporter in the main process: it notes which tests failed and merges what each test file
                 recorded into one file

How the project runs its tests (the flags before '--test', like '--import tsx', and the test files after it) comes
from the 'test' script in package.json, so repomap runs them the same way. The load hook needs Node 22.15 or later.
"""
import json, re, shlex, subprocess
from pathlib import Path

from . import javascript

NAME = "node-test"

# how the one-test file 'repomap call' writes gets its test function
CALL_IMPORT = 'import { test } from "node:test";\n'
CALL_FUNCTION = "test"

# Node exits with 1 when tests fail, so 0 and 1 both mean the tests ran
RAN_EXIT_CODES = (0, 1)


def test_script(folder=Path(".")):
    """The 'test' script of the project's package.json, split into words, or [] when there is none."""
    manifest = Path(folder) / "package.json"
    if not manifest.exists():
        return []
    try:
        script = json.loads(manifest.read_text()).get("scripts", {}).get("test", "")
    except ValueError:
        return []
    return shlex.split(script) if isinstance(script, str) else []


def is_used(folder=Path(".")):
    """Whether a project tests with node:test: its 'test' script runs 'node ... --test'."""
    words = test_script(folder)
    return "node" in words and "--test" in words[words.index("node"):]


def script_parts(folder=Path(".")):
    """The 'test' script's Node flags before '--test' (the project's loader, like '--import tsx') and the test files
    after it. Reporter flags are left out: repomap sets its own."""
    words = test_script(folder)
    if not is_used(folder):
        return [], []
    start = words.index("node")
    test_flag = words.index("--test", start)
    flags = words[start + 1:test_flag]
    after = [word for word in words[test_flag + 1:] if not word.startswith("--test-reporter")]
    return flags, [word for word in after if not word.startswith("-")]


def entry(project):
    """Node itself, which must be new enough for in-thread module hooks. Stops with what to do if it isn't."""
    node = javascript.guess_interpreter()
    check = subprocess.run([node, "-e", "process.exit(typeof require('node:module').registerHooks === 'function' ? 0 : 1)"],
                           capture_output=True, text=True)
    if check.returncode != 0:
        raise SystemExit("Recording node:test tests needs Node 22.15 or later (for module.registerHooks). "
                         "Upgrade Node, then record again.")
    return Path(node)


def write_files(project, package):
    """Write .repomap/node/register.mjs and reporter.mjs, which load repomap's bundle by its absolute path. Returns
    the folder."""
    folder = project / ".repomap" / "node"
    folder.mkdir(parents=True, exist_ok=True)
    bundle = json.dumps(javascript.BUNDLE.as_uri())

    (folder / "register.mjs").write_text(
        "// Written by 'repomap record'. Rewrites package files as they load; in test processes, records each test.\n"
        f"import {{ recordNodeTests, registerLoadHook }} from {bundle};\n"
        "// only the processes that run test files (Node marks them) load package code and run tests\n"
        "if (process.env.NODE_TEST_CONTEXT) {\n"
        f"  registerLoadHook({json.dumps(str(package.resolve()))});\n"
        "  recordNodeTests(await import(\"node:test\"));\n"
        "}\n")
    (folder / "reporter.mjs").write_text(
        "// Written by 'repomap record'. Notes failed tests and merges what each test file recorded.\n"
        f"export {{ nodeTestReporter as default }} from {bundle};\n")
    return folder


def traced_test_command(memory, test_args, out, extra_env=None):
    """The node --test command and environment that run 'test_args' under the recorder, which writes what it saw
    to 'out'. 'test_args' are test files, or single tests ('file::describe::name'); with none, the files the
    project's 'test' script names."""
    project = Path(".").resolve()
    folder = write_files(project, Path(memory["package"]))
    env = javascript.recorder_env(memory, out, extra_env)
    flags, script_files = script_parts(project)

    # files to run, and when every argument names one test (as refresh passes them), a pattern for just those
    files = sorted({arg.split("::", 1)[0] for arg in test_args}) or script_files
    only = ["--test-name-pattern", name_pattern(test_args)] if test_args and all("::" in arg for arg in test_args) else []
    command = [memory.get("python") or "node", *flags, "--import", str(folder / "register.mjs"), "--test",
               "--test-reporter=dot", "--test-reporter-destination=stdout",
               f"--test-reporter={folder / 'reporter.mjs'}", f"--test-reporter-destination={folder / 'reporter.out'}",
               *memory.get("runner_args", []), *only, *files]
    return command, env


def could_not_run(exit_code, output):
    """When Node could not run the tests at all, the lines of its output that say why. None when they ran, even if
    some failed."""
    if exit_code in RAN_EXIT_CODES:
        return None
    reasons = [line for line in output.splitlines() if "Error" in line]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests, whole_files=False):
    """The command a person runs to run these tests themselves: the project's Node flags, the test files, and a
    pattern that matches the tests' full names (their describe blocks and name, joined by spaces)."""
    flags, _ = script_parts(Path("."))
    files = sorted({test.split("::", 1)[0] for test in tests})
    pattern = [] if whole_files else ["--test-name-pattern", name_pattern(tests)]
    return shlex.join(["node", *flags, "--test", *pattern, *files])


def name_pattern(tests):
    """A regular expression for '--test-name-pattern' that matches exactly these tests ('file::describe::name' ids)
    by their full names, the describe blocks and name joined by spaces."""
    names = sorted({" ".join(test.split("::")[1:]) for test in tests})
    return "^(" + "|".join(re.sub(r"[.*+?^${}()|[\]\\/]", r"\\\g<0>", name) for name in names) + ")$"
