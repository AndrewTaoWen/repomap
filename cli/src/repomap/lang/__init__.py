"""Language adapters: the parts of repomap that depend on which language the project's tests are written in.

Everything after the tests have run (memory.json, calls.json, graph.db, impact, the Graph view, the MCP server) is
the same for every language. What differs is how the tests are run under the tracer, which files hold the project's
code, how to check that a changed file still parses, how to tell that the test runner could not run at all, and
where to find the project's interpreter. Each language answers those questions in its own module here.

Python, and JavaScript/TypeScript (whose test runners are in lang/vitest.py and the like). A recording made before languages were told apart is Python.
"""
from pathlib import Path

from . import javascript, python

ADAPTERS = {python.NAME: python, javascript.NAME: javascript}
DEFAULT = python.NAME

# files that mark a folder as a Python project
PYTHON_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini")


def detect(folder=Path(".")):
    """The language to record in when none is given: JavaScript for a Vitest project with no Python project files,
    else Python."""
    folder = Path(folder)
    if javascript.is_project(folder) and not any((folder / marker).exists() for marker in PYTHON_MARKERS):
        return javascript.NAME
    return python.NAME


def for_name(name):
    """The adapter for a language name; stops if repomap doesn't know it."""
    if name not in ADAPTERS:
        raise SystemExit(f"repomap doesn't support '{name}'. Choose one of: {', '.join(sorted(ADAPTERS))}.")
    return ADAPTERS[name]


def for_file(path):
    """The adapter that reads a source file, from its extension: JavaScript for .ts, .js and the like, else Python."""
    return javascript if str(path).endswith(javascript.SOURCE_SUFFIXES) else python


def for_recording(memory):
    """The adapter for a recording: the language it was made in, or Python for one that doesn't say."""
    language = memory.get("language", DEFAULT)

    if language not in ADAPTERS:
        raise SystemExit(f"This recording is for '{language}', which this version of repomap doesn't support. "
                         f"Upgrade repomap or record again.")

    return ADAPTERS[language]
