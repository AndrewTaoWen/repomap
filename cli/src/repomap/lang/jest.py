"""The Jest runner for JavaScript/TypeScript projects (docs/typescript-design.md, D3). Jest has no plugin hook, so
'repomap record' writes a Jest config into .repomap/jest/ that loads the project's own config and swaps in:

  a transformer     wraps each transformer the project's config resolves to (ts-jest, babel-jest...): the
                    project's runs first, then repomap's rewriter (_plugin/js/jest.mjs)
  an environment    wraps the project's test environment (node, jsdom...): it holds the recorder for each test file
                    and hears Jest's test events
  global setup and  clear the pieces folder at the start and merge what each test file recorded at the end,
  teardown          calling the project's own global setup and teardown too

Which transformers and environment the project uses comes from 'jest --showConfig', so presets (like ts-jest's) and
defaults are already resolved. The files live inside the project, so Jest and the project's packages resolve from
its node_modules.
"""
import json, re, shlex, subprocess
from pathlib import Path

from . import javascript

NAME = "jest"

# how the one-test file 'repomap call' writes gets its test function
CALL_IMPORT = ""
CALL_FUNCTION = "test"

# the config file names Jest looks for, in its own order ('jest.config.ts' needs ts-node, which repomap can't load)
JEST_CONFIGS = ("jest.config.js", "jest.config.cjs", "jest.config.mjs", "jest.config.json")


def is_used(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project tested with Jest: a package.json that lists jest, or
    has a 'jest' section."""
    manifest = Path(folder) / "package.json"
    if not manifest.exists():
        return False
    try:
        data = json.loads(manifest.read_text())
    except ValueError:
        return False
    return "jest" in data or any("jest" in (data.get(section) or {}) for section in ("dependencies", "devDependencies"))


def entry(project):
    """The project's own Jest command (node_modules/jest/bin/jest.js). Stops with what to do if it is missing."""
    found = project / "node_modules" / "jest" / "bin" / "jest.js"
    if not found.exists():
        raise SystemExit("Jest isn't installed in this project: run 'npm install' (or your package manager's install) "
                         "first, then record again.")
    return found


def own_config(project):
    """How the generated config loads the project's own: an import of its config file, the 'jest' section of
    package.json, or nothing. Returned as a line of JavaScript that defines 'own'."""
    if (project / "jest.config.ts").exists():
        raise SystemExit("repomap can't load jest.config.ts yet: rename it to jest.config.js (or .mjs) to record.")
    config = next((project / name for name in JEST_CONFIGS if (project / name).exists()), None)
    if config and config.suffix == ".json":
        return f"const own = {config.read_text()};"
    if config:
        return f"import loaded from {json.dumps(config.resolve().as_uri())}; const own = loaded;"
    section = json.loads((project / "package.json").read_text()).get("jest", {})
    return f"const own = {json.dumps(section)};"


def resolved_config(project, memory):
    """The project's Jest config as Jest resolves it (presets applied, defaults filled in), from 'jest --showConfig'.
    Stops when Jest can't read it, or when it has several projects, which repomap doesn't record yet."""
    command = [memory.get("python") or "node", str(entry(project)), "--showConfig", *memory.get("runner_args", [])]
    shown = subprocess.run(command, cwd=project, capture_output=True, text=True)
    if shown.returncode != 0:
        raise SystemExit("Jest couldn't read this project's config:\n" + (shown.stderr or shown.stdout)[-2000:])
    configs = json.loads(shown.stdout)["configs"]
    if len(configs) != 1:
        raise SystemExit("This Jest config has several projects; repomap records one project at a time for now.")
    return configs[0]


def write_files(project, package, memory):
    """Write .repomap/jest/: the config Jest runs with, the transformer and environment that load repomap's bundle
    by its absolute path, and the global setup and teardown. Returns the config's path."""
    folder = project / ".repomap" / "jest"
    folder.mkdir(parents=True, exist_ok=True)
    resolved = resolved_config(project, memory)
    bundle = json.dumps(javascript.BUNDLE.as_uri())

    # the transformer: each of the project's transform entries, wrapped
    (folder / "transform.mjs").write_text(
        f"import {{ createRecordingTransformer }} from {bundle};\n"
        "export default { createTransformer: createRecordingTransformer };\n")
    transform = {pattern: [str(folder / "transform.mjs"),
                           {"original": original, "originalOptions": options, "packageRoot": str(package.resolve())}]
                 for pattern, original, options in resolved["transform"]}

    # the environment: the project's own, recording
    (folder / "environment.mjs").write_text(
        f"import base from {json.dumps(Path(resolved['testEnvironment']).as_uri())};\n"
        f"import {{ recordingEnvironment }} from {bundle};\n"
        "export default recordingEnvironment(base.TestEnvironment ?? base.default ?? base);\n")

    # global setup and teardown: repomap's, then the project's own
    for name, step, own in (("global-setup.mjs", "setup", resolved.get("globalSetup")),
                            ("global-teardown.mjs", "teardown", resolved.get("globalTeardown"))):
        call_own = (f"  const own = await import({json.dumps(Path(own).as_uri())});\n"
                    "  await (own.default ?? own)(globalConfig, projectConfig);\n") if own else ""
        (folder / name).write_text(
            f"import {{ jestGlobal{step.title()} }} from {bundle};\n"
            "export default async function (globalConfig, projectConfig) {\n"
            f"  jestGlobal{step.title()}();\n{call_own}"
            "}\n")

    # Testing Library actions as steps: loaded through Jest's own require, so they are the test's copies
    (folder / "steps.cjs").write_text(
        "// Written by 'repomap record': hands Testing Library to the recorder, which makes its actions step rows.\n"
        "const load = name => { try { return require(name); } catch { return null; } };\n"
        "const userEvent = load('@testing-library/user-event');\n"
        "const react = load('@testing-library/react');\n"
        "globalThis.__repomapRecordUserActions?.({ userEvent: userEvent?.default ?? userEvent?.userEvent,\n"
        "                                          fireEvent: react?.fireEvent });\n")

    (folder / "jest.config.mjs").write_text(f"""// Written by 'repomap record'. Loads the project's own Jest config and adds repomap's recorder.
import path from "node:path";
{own_config(project)}

const resolved = typeof own === "function" ? await own() : own;

// 'repomap call' runs one test file in .repomap/call/, which the project's own 'roots' and 'testMatch' may not reach
const callFile = process.env.REPOMAP_CALL_FILE;
const callOnly = callFile ? {{ roots: [path.dirname(callFile)], testMatch: ["**/repomap-call.test.*"], testRegex: undefined }} : {{}};

export default {{
  ...resolved,
  ...callOnly,
  rootDir: {json.dumps(str(project.resolve()))},
  cache: false,
  transform: {json.dumps(transform)},
  testEnvironment: {json.dumps(str(folder / "environment.mjs"))},
  setupFilesAfterEnv: [...(resolved.setupFilesAfterEnv ?? []), {json.dumps(str(folder / "steps.cjs"))}],
  globalSetup: {json.dumps(str(folder / "global-setup.mjs"))},
  globalTeardown: {json.dumps(str(folder / "global-teardown.mjs"))},
}};
""")
    return folder / "jest.config.mjs"


def traced_test_command(memory, test_args, out, extra_env=None):
    """The Jest command and environment that run 'test_args' under the recorder, which writes what it saw to
    'out'. 'test_args' are test files or folders, or single tests ('file::describe::name')."""
    project = Path(".").resolve()
    config = write_files(project, Path(memory["package"]), memory)
    env = javascript.recorder_env(memory, out, extra_env)

    # Jest reads bare arguments as patterns; when they are all files, '--runTestsByPath' takes them as they are.
    # When every argument names one test (as refresh passes them), a name pattern keeps the others from running.
    files = sorted({arg.split("::", 1)[0] for arg in test_args})
    by_path = ["--runTestsByPath"] if files and all(Path(file).is_file() for file in files) else []
    only = ["-t", name_pattern(test_args)] if test_args and all("::" in arg for arg in test_args) else []
    command = [memory.get("python") or "node", str(entry(project)), "--config", str(config), "--ci",
               *memory.get("runner_args", []), *by_path, *only, *files]
    return command, env


def could_not_run(exit_code, output):
    """When Jest could not run the tests at all, the lines of its output that say why. None when they ran, even if
    some failed: Jest exits with 1 for both, but only a run prints its 'Tests:' summary."""
    if exit_code == 0 or re.search(r"^Tests:", output, re.MULTILINE):
        return None
    reasons = [line for line in output.splitlines() if "Error" in line or line.strip().startswith("●")]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests, whole_files=False):
    """The command a person runs to run these tests themselves: Jest takes the test files, and a pattern that
    matches the tests' full names (their describe blocks and name, joined by spaces, as Jest names them)."""
    files = sorted({test.split("::", 1)[0] for test in tests})
    command = "npx jest " + " ".join(shlex.quote(file) for file in files)
    return command if whole_files else command + " -t " + shlex.quote(name_pattern(tests))


def name_pattern(tests):
    """A regular expression for Jest's '-t' that matches exactly these tests ('file::describe::name' ids) by their
    full names, the describe blocks and name joined by spaces."""
    names = sorted({" ".join(test.split("::")[1:]) for test in tests})
    return "^(" + "|".join(re.sub(r"[.*+?^${}()|[\]\\/]", r"\\\g<0>", name) for name in names) + ")$"
