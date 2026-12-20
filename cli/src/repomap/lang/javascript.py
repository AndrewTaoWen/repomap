"""The JavaScript/TypeScript adapter: tests run under Vitest with repomap's plugin, which rewrites the project's code
as Vitest loads it so it reports to the JS recorder (docs/typescript-design.md, D1 to D3, D10).

Vitest is the only runner so far. 'repomap record' writes a small Vitest config into .repomap/vitest/ that loads the
project's own config (if it has one) and adds three things: the rewriting plugin, a setup file that tells the recorder
when each test starts and ends, and a global setup that merges what each test file recorded into one file. The
files live inside the project, so 'vitest' and the project's own packages resolve from its node_modules.
"""
import json, os, shutil, subprocess
from pathlib import Path

NAME = "javascript"

# the bundle and the Vitest setup files shipped inside the pip package
JS = Path(__file__).resolve().parents[1] / "_plugin" / "js"
BUNDLE = JS / "repomap-js.mjs"
READER = JS / "repomap-reader.mjs"  # the TypeScript source reader, a bundle of its own (it carries TypeScript)

# the project's own source, as opposed to type declarations, tests and installed packages
SOURCE_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TEST_NAME_PARTS = (".test.", ".spec.")
NOT_SOURCE_FOLDERS = {"node_modules", "dist", "build", "coverage", "__tests__", ".repomap"}

# the config file names Vitest looks for, in its own order
VITEST_CONFIGS = ("vitest.config.ts", "vitest.config.mts", "vitest.config.js", "vitest.config.mjs",
                  "vite.config.ts", "vite.config.mts", "vite.config.js", "vite.config.mjs")

# Vitest exit codes that mean the tests ran: 0 all passed, 1 some failed
RAN_EXIT_CODES = (0, 1)


def is_project(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project tested with Vitest: a package.json that lists vitest."""
    manifest = Path(folder) / "package.json"
    if not manifest.exists():
        return False
    try:
        data = json.loads(manifest.read_text())
    except ValueError:
        return False
    return any("vitest" in (data.get(section) or {}) for section in ("dependencies", "devDependencies"))


def is_source(path):
    """Whether a file is project source: a JS/TS file that isn't a type declaration or a test."""
    name = path.name
    return (name.endswith(SOURCE_SUFFIXES) and not name.endswith(".d.ts")
            and not any(part in name for part in TEST_NAME_PARTS)
            and not NOT_SOURCE_FOLDERS.intersection(path.parts))


def source_files(package):
    """Every file of the package's own code, sorted, as paths relative to where repomap runs."""
    return sorted(str(path) for path in Path(package).rglob("*") if path.is_file() and is_source(path))


def parse_error(path):
    """Checking that a TypeScript file parses comes with the source reader; until then every file passes."""
    return None


def own_config(project):
    """The project's own Vitest (or Vite) config file, or None."""
    return next((project / name for name in VITEST_CONFIGS if (project / name).exists()), None)


def write_vitest_files(project, package):
    """Write .repomap/vitest/: the config Vitest runs with, plus copies of the setup files that import the bundle by
    its absolute path. Returns the config's path."""
    folder = project / ".repomap" / "vitest"
    folder.mkdir(parents=True, exist_ok=True)

    # the setup files import the bundle next to them in the package; here they import it where it is installed
    bundle_url = BUNDLE.as_uri()
    for name, target in (("vitest-setup.mjs", "setup.mjs"), ("vitest-global.mjs", "global.mjs")):
        text = (JS / name).read_text().replace('"./repomap-js.mjs"', json.dumps(bundle_url))
        (folder / target).write_text(text)

    # the project's own config, merged with what repomap adds
    config = own_config(project)
    load_own = f"import own from {json.dumps(config.resolve().as_uri())};" if config else "const own = {};"
    (folder / "vitest.config.mjs").write_text(f"""// Written by 'repomap record'. Loads the project's own config and adds repomap's recorder.
import {{ mergeConfig }} from "vitest/config";
import {{ repomapPlugin }} from {json.dumps(bundle_url)};
{load_own}

const resolved = typeof own === "function" ? await own({{ command: "serve", mode: "test" }}) : own;
export default mergeConfig(resolved, {{
  plugins: [repomapPlugin({json.dumps(str(package.resolve()))})],
  test: {{
    root: {json.dumps(str(project.resolve()))},
    setupFiles: [{json.dumps(str((folder / "setup.mjs").resolve()))}],
    globalSetup: [{json.dumps(str((folder / "global.mjs").resolve()))}],
  }},
}});
""")
    return folder / "vitest.config.mjs"


def traced_test_command(memory, test_args, out, plugin=None, extra_env=None):
    """The Vitest command and environment that run 'test_args' under the recorder, which writes what it saw to
    'out'. 'test_args' are test files or folders; Vitest runs whole files."""
    if plugin:
        raise SystemExit(f"'{plugin}' isn't available for JavaScript projects yet.")
    options = memory.get("trace_opts", {})
    project = Path(".").resolve()
    config = write_vitest_files(project, Path(memory["package"]))

    env = {**os.environ,
           "REPOMAP_ROOT": str(Path(memory["package"]).resolve()), "REPOMAP_PROJECT": str(project),
           "REPOMAP_OUT": str(Path(out).resolve()),
           "REPOMAP_PIECES": str((Path(out).parent / "pieces").resolve()),
           "REPOMAP_STEPS": str(options.get("steps", 500)),
           "REPOMAP_VALUES": "1" if options.get("values", True) else "0",
           "REPOMAP_REPR": str(options.get("repr_len", 300)),
           **(extra_env or {})}

    # test ids ('file::describe::name') run as their whole file
    files = sorted({arg.split("::", 1)[0] for arg in test_args})
    command = [memory.get("python") or "node", str(vitest_entry(project)), "run", "--config", str(config),
               "--reporter=dot", *memory.get("runner_args", []), *files]
    return command, env


def vitest_entry(project):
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


def guess_package():
    """The one folder under src/ that holds source files, else src/ itself if it holds source, else None."""
    src = Path("src")
    if not src.is_dir():
        return None
    folders = [folder for folder in sorted(src.iterdir()) if folder.is_dir() and source_files(folder)]
    if len(folders) == 1 and not any(is_source(path) for path in src.iterdir() if path.is_file()):
        return str(folders[0])
    return "src" if source_files(src) else None


def guess_interpreter():
    """Node on PATH."""
    return shutil.which("node") or "node"


def extract_static(package, files=None):
    """The source layer of the code graph, read by the bundled TypeScript reader (_plugin/js/static.mjs): the same
    dots and arrows the Python reader gives, for .ts and .js files. 'files' limits it to those file keys."""
    script = ("const [, root, only] = process.argv;"
              f"const {{ extractStatic }} = await import({json.dumps(READER.as_uri())});"
              "process.stdout.write(JSON.stringify(extractStatic(root, only ? JSON.parse(only) : null)));")
    command = [shutil.which("node") or "node", "--input-type=module", "-e", script, "--", str(Path(package).resolve()),
               json.dumps(sorted(files)) if files is not None else ""]
    found = subprocess.run(command, capture_output=True, text=True)
    if found.returncode != 0:
        raise SystemExit(f"Reading the TypeScript source failed:\n{found.stderr[-2000:]}")
    extracted = json.loads(found.stdout)
    extracted["arrows"] = [tuple(arrow) for arrow in extracted["arrows"]]
    return extracted
