"""Language adapters: the parts of repomap that depend on which language the project's tests are written in.

Everything after the tests have run (memory.json, calls.json, graph.db, impact, the Graph view, the MCP server) is
the same for every language. What differs is how the tests are run under the tracer, which files hold the project's
code, how to check that a changed file still parses, how to tell that the test runner could not run at all, and
where to find the project's interpreter. Each language answers those questions in its own module here.

Only Python exists today. A recording made before languages were told apart is Python.
"""
from . import python

ADAPTERS = {python.NAME: python}
DEFAULT = python.NAME


def for_recording(memory):
    """The adapter for a recording: the language it was made in, or Python for one that doesn't say."""
    language = memory.get("language", DEFAULT)

    if language not in ADAPTERS:
        raise SystemExit(f"This recording is for '{language}', which this version of repomap doesn't support. "
                         f"Upgrade repomap or record again.")

    return ADAPTERS[language]
