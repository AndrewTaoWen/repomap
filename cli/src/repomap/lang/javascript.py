"""The JavaScript/TypeScript adapter: what is the same whichever test runner a project uses. The source files, the
bundled recorder and TypeScript reader, and how a recording's tests are named are shared; running the tests under
the recorder is up to the project's runner (lang/vitest.py, jest.py, mocha.py, node_test.py), which the recording names.
"""
import hashlib, json, os, shutil, subprocess
from pathlib import Path

NAME = "javascript"
LABEL = "TypeScript or JavaScript"  # how messages name the language

# the bundle and the Vitest setup files shipped inside the pip package
JS = Path(__file__).resolve().parents[1] / "_plugin" / "js"
BUNDLE = JS / "repomap-js.mjs"
READER = JS / "repomap-reader.mjs"  # the TypeScript source reader, a bundle of its own (it carries TypeScript)

# the project's own source, as opposed to type declarations, tests and installed packages
SOURCE_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TEST_NAME_PARTS = (".test.", ".spec.")
NOT_SOURCE_FOLDERS = {"node_modules", "dist", "build", "coverage", "__tests__", ".repomap"}

# the test runners repomap can record with, in the order 'record' tries them; a recording that names none is Vitest's
RUNNERS = {}
DEFAULT_RUNNER = "vitest"

# what the reader found in each source text, by (file extension, hash of the text): reading costs a Node process, and
# impact and refresh ask about the same recorded file many times
READ_CACHE = {}


def runner_named(name):
    """The runner module for a runner name; stops if repomap doesn't know it."""
    if name not in RUNNERS:
        raise SystemExit(f"repomap can't record with '{name}' yet. It can record with: {', '.join(RUNNERS)}.")
    return RUNNERS[name]


def runner_for(memory):
    """The runner a recording was made with: the one it names, or Vitest for recordings made before runners were
    told apart."""
    return runner_named(memory.get("runner", DEFAULT_RUNNER))


def detect_runner(folder=Path(".")):
    """The name of the runner a project uses, from its package.json, or None if it uses none repomap knows."""
    return next((name for name, runner in RUNNERS.items() if runner.is_used(folder)), None)


def is_project(folder=Path(".")):
    """Whether a folder is a JavaScript/TypeScript project whose tests repomap can record."""
    return detect_runner(folder) is not None


def recorder_env(memory, out, extra_env=None):
    """The environment the JS recorder reads in the test processes, the same for every runner: where the package
    and project are, where to write, and how much to record."""
    options = memory.get("trace_opts", {})
    return {**os.environ,
            "REPOMAP_ROOT": str(Path(memory["package"]).resolve()), "REPOMAP_PROJECT": str(Path(".").resolve()),
            "REPOMAP_OUT": str(Path(out).resolve()),
            "REPOMAP_PIECES": str((Path(out).parent / "pieces").resolve()),
            "REPOMAP_STEPS": str(options.get("steps", 500)),
            "REPOMAP_VALUES": "1" if options.get("values", True) else "0",
            "REPOMAP_REPR": str(options.get("repr_len", 300)),
            **(extra_env or {})}


def traced_test_command(memory, test_args, out, plugin=None, extra_env=None):
    """The command and environment that run 'test_args' under the recorder, with the recording's runner."""
    if plugin:
        raise SystemExit(f"'{plugin}' isn't available for JavaScript projects yet.")
    return runner_for(memory).traced_test_command(memory, test_args, out, extra_env)


def could_not_run(exit_code, output, memory=None):
    """When the runner could not run the tests at all, the lines of its output that say why; None when they ran."""
    return runner_for(memory or {}).could_not_run(exit_code, output)


def run_command(memory, tests):
    """The command a person runs to run these tests themselves, in the recording's runner."""
    return runner_for(memory).run_command(memory, tests)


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
    """Why the file at 'path' isn't valid TypeScript/JavaScript, as (line number, message), or None when it parses."""
    error = read_sources({str(path): Path(path).read_text(errors="replace")})[str(path)]["error"]
    return tuple(error) if error else None


def functions(source, filename):
    """[(start, end, name)] for every function in a source text, outer ones first, named the way the graph keys
    them ('Cart.add', 'receipt.<anonymous:15>'). The file name only says how to parse it (.ts, .tsx, .js...)."""
    found = read_sources({filename: source})[filename]["functions"]
    return sorted((tuple(span) for span in found), key=lambda span: (span[0], -span[1]))


def read_sources(texts):
    """{file name: {'functions': [[start, end, name]], 'error': [line, message] or None}} for {file name: text}, read
    by the bundled TypeScript reader in one Node process. Texts read before come from READ_CACHE."""
    def cache_key(name, text):
        return Path(name).suffix, hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()

    # read only the texts not seen before, all in one go
    missing = {name: text for name, text in texts.items() if cache_key(name, text) not in READ_CACHE}
    if missing:
        script = ("let input = ''; for await (const chunk of process.stdin) input += chunk;"
                  f"const {{ readSources }} = await import({json.dumps(READER.as_uri())});"
                  "process.stdout.write(JSON.stringify(readSources(JSON.parse(input))));")
        command = [shutil.which("node") or "node", "--input-type=module", "-e", script]
        found = subprocess.run(command, input=json.dumps(missing), capture_output=True, text=True)
        if found.returncode != 0:
            raise SystemExit(f"Reading the TypeScript source failed:\n{found.stderr[-2000:]}")
        for name, result in json.loads(found.stdout).items():
            READ_CACHE[cache_key(name, missing[name])] = result

    return {name: READ_CACHE[cache_key(name, text)] for name, text in texts.items()}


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


# the runners register last: each one reads this module's shared parts
from . import jest, mocha, node_test, vitest  # noqa: E402

RUNNERS[vitest.NAME] = vitest
RUNNERS[jest.NAME] = jest
RUNNERS[mocha.NAME] = mocha
RUNNERS[node_test.NAME] = node_test
