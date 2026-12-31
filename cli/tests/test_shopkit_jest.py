"""The Jest example (examples/shopkit-jest) is the TypeScript example run with Jest instead of Vitest. It must stay
the same code and the same tests as examples/shopkit-ts, so one hand-written expected.json checks recordings from
both runners."""
import json, shutil, subprocess
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
JEST = EXAMPLES / "shopkit-jest"
VITEST = EXAMPLES / "shopkit-ts"


def relative_files(root, folder):
    """The files under root/folder, as paths relative to root."""
    return sorted(path.relative_to(root) for path in (root / folder).rglob("*") if path.is_file())


def test_the_source_is_the_same_as_the_vitest_example():
    """Same files, same text: a difference would make one runner's recording disagree with expected.json."""
    assert relative_files(JEST, "src") == relative_files(VITEST, "src")
    for path in relative_files(JEST, "src"):
        assert (JEST / path).read_text() == (VITEST / path).read_text(), path


def test_the_tests_differ_only_in_where_they_import_the_test_functions_from():
    """Each test file matches the Vitest one once '@jest/globals' is read as 'vitest'."""
    assert relative_files(JEST, "tests") == relative_files(VITEST, "tests")
    for path in relative_files(JEST, "tests"):
        jest_text = (JEST / path).read_text().replace('from "@jest/globals";', 'from "vitest";')
        assert jest_text == (VITEST / path).read_text(), path


def test_the_hand_written_answers_are_shared():
    """expected.json is the same file in both examples."""
    assert json.loads((JEST / "expected.json").read_text()) == json.loads((VITEST / "expected.json").read_text())


@pytest.mark.skipif(not shutil.which("npx") or not (JEST / "node_modules").exists(),
                    reason="needs Node and 'npm ci' in examples/shopkit-jest")
def test_the_example_passes_under_jest():
    """The example's own tests pass under Jest with ts-jest, so a recording of it starts from a green suite."""
    run = subprocess.run(["npx", "jest"], cwd=JEST, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-2000:]
    assert "18 passed, 18 total" in run.stderr
