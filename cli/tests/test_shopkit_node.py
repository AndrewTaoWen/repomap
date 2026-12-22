"""The node:test example (examples/shopkit-node) is the TypeScript example run with Node's own test runner through
tsx. It must stay the same code and the same tests as examples/shopkit-ts, so one hand-written expected.json checks
recordings from every runner. Its tests use node:assert instead of expect, so they are compared by name."""
import json, re, shutil, subprocess
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
NODE = EXAMPLES / "shopkit-node"
VITEST = EXAMPLES / "shopkit-ts"


def relative_files(root, folder):
    """The files under root/folder, as paths relative to root."""
    return sorted(path.relative_to(root) for path in (root / folder).rglob("*") if path.is_file())


def declared_names(path):
    """The describe blocks and tests a test file declares, in order: what the recording's test ids are made of."""
    return re.findall(r'^\s*(describe|test)\("([^"]+)"', path.read_text(), re.MULTILINE)


def test_the_source_is_the_same_as_the_vitest_example():
    """Same files, same text: a difference would make one runner's recording disagree with expected.json."""
    assert relative_files(NODE, "src") == relative_files(VITEST, "src")
    for path in relative_files(NODE, "src"):
        assert (NODE / path).read_text() == (VITEST / path).read_text(), path


def test_the_tests_have_the_same_files_blocks_and_names():
    """Each test file declares the same describe blocks and tests, in the same order, as the Vitest one."""
    assert relative_files(NODE, "tests") == relative_files(VITEST, "tests")
    for path in relative_files(NODE, "tests"):
        assert declared_names(NODE / path) == declared_names(VITEST / path), path


def test_the_hand_written_answers_are_shared():
    """expected.json is the same file in both examples."""
    assert json.loads((NODE / "expected.json").read_text()) == json.loads((VITEST / "expected.json").read_text())


@pytest.mark.skipif(not shutil.which("node") or not (NODE / "node_modules").exists(),
                    reason="needs Node and 'npm ci' in examples/shopkit-node")
def test_the_example_passes_under_node_test():
    """The example's own tests pass under 'npm test' (node --import tsx --test), so a recording starts green."""
    run = subprocess.run(["npm", "test", "--silent"], cwd=NODE, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-2000:]
    assert "# pass 18" in run.stdout
