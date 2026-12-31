"""The Python adapter: tests run under pytest with the 'repomap_trace' plugin, and the project's code is .py files.

Each function here answers one question that depends on the language. The CLI calls them through
'repomap.lang.for_recording(memory)', so a second language only has to answer the same questions.
"""
import json, os, sys
from pathlib import Path

NAME = "python"
LABEL = "Python"  # how messages name the language

# only the pytest plugin goes on the traced interpreter's path
PLUGIN = Path(__file__).resolve().parents[1] / "_plugin"

# pytest exit codes that mean the tests ran: 0 all passed, 1 some failed, 5 nothing to run
RAN_EXIT_CODES = (0, 1, 5)


def source_files(package):
    """Every file of the package's own code, sorted, as paths relative to where repomap runs."""
    return sorted(str(path) for path in Path(package).rglob("*.py"))


def is_source(path):
    """Whether a file is Python source."""
    return Path(path).suffix == ".py"


def parse_error(path):
    """Why the file at 'path' isn't valid Python, as (line number or None, message), or None when it parses."""
    try:
        compile(Path(path).read_bytes(), path, "exec")
    except (SyntaxError, ValueError) as error:
        return getattr(error, "lineno", None), str(getattr(error, "msg", error))

    return None


def traced_test_command(memory, test_args, out, plugin=None, extra_env=None):
    """The pytest command and environment that run 'test_args' under the tracer, which writes what it saw to 'out'.
    'plugin' names a second pytest plugin to load after the tracer (such as 'repomap_replay')."""
    options = memory.get("trace_opts", {})
    package = Path(memory["package"])

    # the package's parent folder lets the tests import it; the plugin folder lets pytest load the tracer
    python_path = os.pathsep.join([str(package.parent), str(PLUGIN), os.environ.get("PYTHONPATH", "")])

    # processes the tests start (Spark workers, subprocesses) trace themselves into this folder
    worker_dir = str((Path(out).parent / "workers").resolve()) if options.get("subprocesses", True) else ""

    env = {**os.environ, "PYTHONPATH": python_path,
           "REPOMAP_ROOT": str(package.resolve()), "REPOMAP_OUT": str(out), "REPOMAP_EDGES": "1",
           "REPOMAP_WORKER_DIR": worker_dir,
           "REPOMAP_STEPS": str(options.get("steps", 500)),
           "REPOMAP_VALUES": "1" if options.get("values", True) else "0",
           "REPOMAP_REPR": str(options.get("repr_len", 300)),
           "REPOMAP_TRUST_REPR": ",".join(options.get("trust_repr", [])),
           "REPOMAP_STEPS_FOR": json.dumps(options.get("steps_for") or {}),
           **(extra_env or {})}

    command = [memory["python"], "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
               "-o", "addopts=", "-p", "repomap_trace", *(["-p", plugin] if plugin else []),
               *memory.get("pytest_args", []), *test_args]
    return command, env


def could_not_run(exit_code, output, memory=None):
    """When the runner could not run the tests at all (an import or collection error, a crash, bad usage), the lines
    of its output that say why. None when the tests ran, even if some of them failed."""
    if exit_code in RAN_EXIT_CODES:
        return None

    reasons = [line for line in output.splitlines() if line.startswith(("E  ", "ERROR", "INTERNALERROR"))]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests):
    """The command a person runs to run these tests themselves (at most 40 of them, then '…')."""
    more = " …" if len(tests) > 40 else ""
    return f"{memory['python']} -m pytest -q " + " ".join(tests[:40]) + more


def guess_package():
    """The one package folder under src/ (or at the top, outside tests/ and docs/), or None if there isn't exactly one."""
    candidates = list(Path("src").glob("*/__init__.py")) or [
        init for init in Path(".").glob("*/__init__.py") if init.parent.name not in ("tests", "docs")]
    return str(candidates[0].parent) if len(candidates) == 1 else None


def guess_interpreter():
    """The repo's own virtualenv if it has one (the tests need its packages), else the Python running repomap."""
    for folder in (".venv", "venv", ".env", "env"):
        for executable in (Path(folder) / "bin" / "python", Path(folder) / "Scripts" / "python.exe"):
            if executable.exists():
                return str(executable.absolute())

    return sys.executable


def extract_static(package, files=None):
    """The source layer of the code graph: dots and arrows read from the package's .py files (repomap.static)."""
    from .. import static

    return static.extract(package, files=files)
