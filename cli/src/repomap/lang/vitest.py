"""The Vitest runner for JavaScript/TypeScript projects: Vitest runs the tests with repomap's plugin, which rewrites
the project's code as Vitest loads it so it reports to the JS recorder (docs/typescript-design.md, D1 to D3, D10).

'repomap record' writes a small Vitest config into .repomap/vitest/ that loads the project's own config (if it has
one) and adds three things: the rewriting plugin, a setup file that tells the recorder when each test starts and
ends, and a global setup that merges what each test file recorded into one file. The files live inside the project,
so 'vitest' and the project's own packages resolve from its node_modules.
"""
import json, re, shlex
from pathlib import Path

from . import javascript

NAME = "vitest"

# how the one-test file 'repomap call' writes gets its test function
CALL_IMPORT = 'import { test } from "vitest";\n'
CALL_FUNCTION = "test"

# the config file names Vitest looks for, in its own order
VITEST_CONFIGS = ("vitest.config.ts", "vitest.config.mts", "vitest.config.js", "vitest.config.mjs",
                  "vite.config.ts", "vite.config.mts", "vite.config.js", "vite.config.mjs")

# Vitest exit codes that mean the tests ran: 0 all passed, 1 some failed
RAN_EXIT_CODES = (0, 1)

def is_used(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project tested with Vitest: a package.json that lists vitest."""
    manifest = Path(folder) / "package.json"
    if not manifest.exists():
        return False
    try:
        data = json.loads(manifest.read_text())
    except ValueError:
        return False
    return any("vitest" in (data.get(section) or {}) for section in ("dependencies", "devDependencies"))


def own_config(project):
    """The project's own Vitest (or Vite) config file, or None."""
    return next((project / name for name in VITEST_CONFIGS if (project / name).exists()), None)


def write_files(project, package):
    """Write .repomap/vitest/: the config Vitest runs with, plus copies of the setup files that import the bundle by
    its absolute path. Returns the config's path."""
    folder = project / ".repomap" / "vitest"
    folder.mkdir(parents=True, exist_ok=True)

    # the setup files import the bundle next to them in the package; here they import it where it is installed. The
    # setup file runs inside Vite, which before Vite 6 can't load a 'file://' import, so it gets a plain path
    bundle_url = javascript.BUNDLE.as_uri()
    bundle_path = str(javascript.BUNDLE.resolve())
    for name, target, where in (("vitest-setup.mjs", "setup.mjs", bundle_path),
                                ("vitest-global.mjs", "global.mjs", bundle_url)):
        text = (javascript.JS / name).read_text().replace('"./repomap-js.mjs"', json.dumps(where))
        (folder / target).write_text(text)

    # the project's own config, merged with what repomap adds
    config = own_config(project)
    load_own = f"import own from {json.dumps(config.resolve().as_uri())};" if config else "const own = {};"
    (folder / "vitest.config.mjs").write_text(f"""// Written by 'repomap record'. Loads the project's own config and adds repomap's recorder.
import {{ mergeConfig }} from "vitest/config";
import {{ repomapPlugin }} from {json.dumps(bundle_url)};
{load_own}

const resolved = typeof own === "function" ? await own({{ command: "serve", mode: "test" }}) : own;
const merged = mergeConfig(resolved, {{
  plugins: [repomapPlugin({json.dumps(str(package.resolve()))})],
  test: {{
    root: {json.dumps(str(project.resolve()))},
    globalSetup: [{json.dumps(str((folder / "global.mjs").resolve()))}],
    // 'repomap call' runs one test file in .repomap/call/, which the project's own 'include' may not reach
    ...(process.env.REPOMAP_CALL_FILE ? {{ include: [".repomap/call/repomap-call.test.*"] }} : {{}}),
  }},
}});

// repomap's setup file goes first: the project's own setup files often import its code, and code loaded before the
// recorder is in place is never recorded
merged.test.setupFiles = [{json.dumps(str((folder / "setup.mjs").resolve()))}, ...[resolved.test?.setupFiles ?? []].flat()];
export default merged;
""")
    return folder / "vitest.config.mjs"


def traced_test_command(memory, test_args, out, extra_env=None):
    """The Vitest command and environment that run 'test_args' under the recorder, which writes what it saw to
    'out'. 'test_args' are test files or folders, or single tests ('file::describe::name')."""
    project = Path(".").resolve()
    config = write_files(project, Path(memory["package"]))
    env = javascript.recorder_env(memory, out, extra_env)

    # Vitest takes files; when every argument names one test ('file::describe::name', as refresh passes them), a
    # name pattern keeps the other tests in those files from running
    files = sorted({arg.split("::", 1)[0] for arg in test_args})
    only = ["-t", name_pattern(test_args)] if test_args and all("::" in arg for arg in test_args) else []
    command = [memory.get("python") or "node", str(entry(project)), "run", "--config", str(config),
               "--reporter=dot", *memory.get("runner_args", []), *only, *files]
    return command, env


def entry(project):
    """The project's own Vitest command (node_modules/vitest/vitest.mjs). Stops with what to do if it is missing."""
    entry = project / "node_modules" / "vitest" / "vitest.mjs"
    if not entry.exists():
        raise SystemExit("Vitest isn't installed in this project: run 'npm install' (or your package manager's install) "
                         "first, then record again.")
    return entry


def could_not_run(exit_code, output):
    """When Vitest could not run the tests at all, the lines of its output that say why. None when they ran, even
    if some failed."""
    if exit_code in RAN_EXIT_CODES:
        return None

    reasons = [line for line in output.splitlines() if "Error" in line or line.strip().startswith("FAIL")]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests, whole_files=False):
    """The command a person runs to run these tests themselves: Vitest takes the test files, and a pattern that
    matches the tests' full names (their describe blocks and name, joined by ' > ', as Vitest names them)."""
    files = sorted({test.split("::", 1)[0] for test in tests})
    command = "npx vitest run " + " ".join(shlex.quote(file) for file in files)
    return command if whole_files else command + " -t " + shlex.quote(name_pattern(tests))


def name_pattern(tests, folder=Path(".")):
    """A regular expression for Vitest's '-t' that matches exactly these tests ('file::describe::name' ids) by their
    full names. How Vitest joins a full name changed over versions, so the pattern follows the installed one."""
    start, separator = name_format(folder)
    names = sorted({tuple(test.split("::")[1:]) for test in tests})
    return start + "(" + "|".join(separator.join(escape_regex(part) for part in name) for name in names) + ")$"


def escape_regex(text):
    """The text with the characters a regular expression treats specially escaped."""
    return re.sub(r"[.*+?^${}()|[\]\\/]", r"\\\g<0>", text)


def name_format(folder=Path(".")):
    """How the installed Vitest spells a test's full name for '-t', as (pattern start, separator between the describe
    blocks and the name). Vitest 5 joins them with ' > '; 2 and 3 with a space; 1 with a space and a space in front.
    When the version is unknown (or 4, not checked), the pattern takes either spelling."""
    try:
        version = json.loads((Path(folder) / "node_modules" / "vitest" / "package.json").read_text())["version"]
        major = int(version.split(".")[0])
    except (OSError, ValueError, KeyError):
        major = None

    if major is not None and major >= 5:
        return "^", " > "
    if major in (2, 3):
        return "^", " "
    if major == 1:
        return "^ ?", " "
    return "^ ?", "(?: > | )"
