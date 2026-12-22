"""The JS parts of repomap have their own unit tests (tests/js/*.test.mjs, run with Node's built-in test runner).
This runs them as part of the Python suite, so one 'pytest' checks both."""
import shutil, subprocess
from pathlib import Path

import pytest

JS_TESTS = Path(__file__).resolve().parent / "js"
CLI = JS_TESTS.parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node 20.6 or newer")
@pytest.mark.skipif(not (CLI / "node_modules").exists(), reason="needs 'npm ci' in cli/ (Babel and esbuild)")
def test_js_unit_tests_pass():
    """Every JS unit test passes; on failure, Node's report is shown."""
    files = sorted(str(path) for path in JS_TESTS.glob("*.test.mjs"))
    run = subprocess.run(["node", "--test", *files], capture_output=True, text=True)
    assert run.returncode == 0, (run.stdout + run.stderr)[-4000:]
