"""The Mocha example (examples/shopkit-mocha) is the TypeScript example run with Mocha through
tsx. It must stay the same code and the same tests as examples/shopkit-ts, so one hand-written expected.json checks
recordings from every runner. Its tests use node:assert and it(), so they are compared by name."""
import json, re, shutil, subprocess
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MOCHA = EXAMPLES / "shopkit-mocha"
VITEST = EXAMPLES / "shopkit-ts"


def relative_files(root, folder):
    """The files under root/folder, as paths relative to root."""
    return sorted(path.relative_to(root) for path in (root / folder).rglob("*") if path.is_file())


def declared_names(path):
    """The describe blocks and tests a test file declares, in order: what the recording's test ids are made of."""
    found = re.findall(r'^\s*(describe|test|it)\("([^"]+)"', path.read_text(), re.MULTILINE)
    return [("test" if kind == "it" else kind, name) for kind, name in found]  # Mocha's 'it' is Vitest's 'test'


def test_the_source_is_the_same_as_the_vitest_example():
    """Same files, same text: a difference would make one runner's recording disagree with expected.json."""
    assert relative_files(MOCHA, "src") == relative_files(VITEST, "src")
    for path in relative_files(MOCHA, "src"):
        assert (MOCHA / path).read_text() == (VITEST / path).read_text(), path


def test_the_tests_have_the_same_files_blocks_and_names():
    """Each test file declares the same describe blocks and tests, in the same order, as the Vitest one."""
    assert relative_files(MOCHA, "tests") == relative_files(VITEST, "tests")
    for path in relative_files(MOCHA, "tests"):
        assert declared_names(MOCHA / path) == declared_names(VITEST / path), path


def test_the_hand_written_answers_are_shared():
    """expected.json is the same file in both examples."""
    assert json.loads((MOCHA / "expected.json").read_text()) == json.loads((VITEST / "expected.json").read_text())


@pytest.mark.skipif(not shutil.which("node") or not (MOCHA / "node_modules").exists(),
                    reason="needs Node and 'npm ci' in examples/shopkit-mocha")
def test_the_example_passes_under_mocha():
    """The example's own tests pass under 'npx mocha', so a recording starts from a green suite."""
    run = subprocess.run(["npx", "mocha"], cwd=MOCHA, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-2000:]
    assert "18 passing" in run.stdout
