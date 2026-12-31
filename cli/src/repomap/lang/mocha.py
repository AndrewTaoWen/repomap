"""The Mocha runner for JavaScript/TypeScript projects (docs/typescript-design.md, D3). Mocha runs every test file
in one process and takes "root hook plugins" with '--require', so 'repomap record' writes one file into
.repomap/mocha/:

  hooks.mjs   adds the module load hook that rewrites package files as they load (shared with node:test, after the
              project's loader such as tsx), and root beforeEach/afterEach/afterAll hooks that begin and end each
              test and write the recording when the run ends

Everything else (which files, the project's loader, its reporter) comes from the project's own Mocha config, which
Mocha reads as usual. The load hook needs Node 22.15 or later.
"""
import json, re, shlex
from pathlib import Path

from . import javascript, node_test

NAME = "mocha"

# how the one-test file 'repomap call' writes gets its test function
CALL_IMPORT = ""
CALL_FUNCTION = "it"


def is_used(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project tested with Mocha: a package.json that lists mocha."""
    manifest = Path(folder) / "package.json"
    if not manifest.exists():
        return False
    try:
        data = json.loads(manifest.read_text())
    except ValueError:
        return False
    return any("mocha" in (data.get(section) or {}) for section in ("dependencies", "devDependencies"))


def entry(project):
    """The project's own Mocha command (node_modules/mocha/bin/mocha.js). Stops with what to do if it is missing,
    or if Node is too old for the load hook."""
    found = project / "node_modules" / "mocha" / "bin" / "mocha.js"
    if not found.exists():
        raise SystemExit("Mocha isn't installed in this project: run 'npm install' (or your package manager's "
                         "install) first, then record again.")
    node_test.entry(project)
    return found


def write_files(project, package):
    """Write .repomap/mocha/hooks.mjs, which loads repomap's bundle by its absolute path. Returns its path."""
    folder = project / ".repomap" / "mocha"
    folder.mkdir(parents=True, exist_ok=True)
    hooks = folder / "hooks.mjs"
    hooks.write_text(
        "// Written by 'repomap record'. Rewrites package files as they load and records each test.\n"
        f"import {{ mochaRecordingHooks, registerLoadHook }} from {json.dumps(javascript.BUNDLE.as_uri())};\n"
        f"registerLoadHook({json.dumps(str(package.resolve()))});\n"
        "export const mochaHooks = mochaRecordingHooks();\n")
    return hooks


def traced_test_command(memory, test_args, out, extra_env=None):
    """The Mocha command and environment that run 'test_args' under the recorder, which writes what it saw to
    'out'. 'test_args' are test files, or single tests ('file::describe::name'); with none, the project's config
    says which files. Parallel mode is turned off: the recorder lives in one process."""
    project = Path(".").resolve()
    hooks = write_files(project, Path(memory["package"]))
    env = javascript.recorder_env(memory, out, extra_env)

    files = sorted({arg.split("::", 1)[0] for arg in test_args})
    only = ["--grep", name_pattern(test_args)] if test_args and all("::" in arg for arg in test_args) else []
    command = [memory.get("python") or "node", str(entry(project)), "--require", str(hooks), "--reporter", "dot",
               "--no-parallel", *memory.get("runner_args", []), *only, *files]
    return command, env


def could_not_run(exit_code, output):
    """When Mocha could not run the tests at all, the lines of its output that say why. None when they ran, even if
    some failed: Mocha exits with the number of failures, and a run prints how many passed."""
    if exit_code == 0 or re.search(r"^\s*\d+ (passing|failing)", output, re.MULTILINE):
        return None
    reasons = [line for line in output.splitlines() if "Error" in line]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests, whole_files=False):
    """The command a person runs to run these tests themselves: Mocha takes the test files, and a pattern that
    matches the tests' full titles (their describe blocks and name, joined by spaces)."""
    files = sorted({test.split("::", 1)[0] for test in tests})
    # always with the pattern: a project's .mocharc 'spec' adds its own test files to the ones named here
    return "npx mocha " + " ".join(shlex.quote(file) for file in files) + " --grep " + shlex.quote(name_pattern(tests))


def name_pattern(tests):
    """A regular expression for Mocha's '--grep' that matches exactly these tests ('file::describe::name' ids) by
    their full titles, the describe blocks and name joined by spaces."""
    names = sorted({" ".join(test.split("::")[1:]) for test in tests})
    return "^(" + "|".join(re.sub(r"[.*+?^${}()|[\]\\/]", r"\\\g<0>", name) for name in names) + ")$"
