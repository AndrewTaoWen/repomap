"""'repomap record' on a React project (examples/shopkit-react: Vitest, React Testing Library, jsdom). This first
check is about plain calls: JSX compiles to function calls, so the recorder already sees each component as a function.
Renders and steps come in the next PRs of the React stack."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI, git

EXAMPLE = CLI / "examples" / "shopkit-react"
EXPECTED = json.loads((EXAMPLE / "expected.json").read_text())["tests"]

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-react")


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=True).stdout


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """shopkit-react in a fresh git repo, recorded with no options."""
    project = tmp_path_factory.mktemp("react") / "shopkit-react"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(EXAMPLE / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record")
    return project


def calls_of(project):
    return json.loads((project / ".repomap" / "calls.json").read_text())


def test_a_react_project_is_found_without_options(recorded):
    """The .tsx tests are found and the package is src/shop-ui, with no flags."""
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    assert memory["package"] == "src/shop-ui"
    assert set(memory["tests_map"]) == set(EXPECTED)


def test_each_test_calls_the_functions_written_down_by_hand(recorded):
    """Each test's named calls, components included, are the ones expected.json lists."""
    calls = calls_of(recorded)
    for test, expected in EXPECTED.items():
        called = {row[3] for row in calls[test]["rows"] if "<anonymous" not in row[3]}
        assert called == set(expected), test


def test_handlers_run_by_a_click_are_recorded(recorded):
    """Clicking Apply runs DiscountForm's 'apply', which calls CartPage's 'applyCode' with the typed code."""
    rows = calls_of(recorded)["tests/CartPage.test.tsx::Cart::applies a discount code"]["rows"]
    apply_code = next(row for row in rows if row[3] == "shop-ui/CartPage.tsx:CartPage.applyCode")
    assert apply_code[4]["text"]["repr"] == '"SAVE10"'
    assert apply_code[5]["repr"] == "true"


def test_values_read_like_jsx(recorded):
    """CartPage returns '<main>…</main>' rather than React's internal object, and the test's mock store shows as
    'ƒ mock' rather than pages of mock bookkeeping."""
    rows = calls_of(recorded)["tests/CartPage.test.tsx::Cart::shows the items and the total"]["rows"]
    page = next(row for row in rows if row[3] == "shop-ui/CartPage.tsx:CartPage")
    assert page[5] == {"type": "ReactElement", "repr": "<main>…</main>"}
    assert page[4]["store"]["repr"] == "{ save: ƒ mock }"

    # destructured props are recorded by each name; 'remove' is an arrow passed to useCallback, so it has no name
    row = next(row for row in rows if row[3] == "shop-ui/LineItem.tsx:LineItem")
    assert row[4]["item"]["repr"] == "{ sku: 'A1', name: 'Mug', price: 12, qty: 2 }"
    assert row[4]["onRemove"] == {"type": "function", "repr": "ƒ"}
