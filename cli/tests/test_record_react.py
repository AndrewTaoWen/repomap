"""'repomap record' on a React project: examples/shopkit-react (Vitest, React Testing Library, jsdom) and the same app
under Jest (examples/shopkit-react-jest: ts-jest, jest-environment-jsdom). Every check runs on both. This first
check is about plain calls: JSX compiles to function calls, so the recorder already sees each component as a function.
On top of that, React's commits turn those calls into render rows (react.mjs): nested the way the page is, with
state and the reason for each re-render."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI, git

EXAMPLES = CLI / "examples"
EXAMPLE = EXAMPLES / "shopkit-react"
EXPECTED = json.loads((EXAMPLE / "expected.json").read_text())["tests"]
RUNNERS = {"vitest": "shopkit-react", "jest": "shopkit-react-jest"}

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True,
                          env=env, check=True).stdout


@pytest.fixture(scope="module", params=list(RUNNERS))
def recorded(request, tmp_path_factory):
    """The example for one runner in a fresh git repo, recorded with no options."""
    example = EXAMPLES / RUNNERS[request.param]
    if not (example / "node_modules").exists():
        pytest.skip(f"needs 'npm ci' in examples/{example.name}")
    project = tmp_path_factory.mktemp(request.param) / example.name
    shutil.copytree(example, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(example / "node_modules")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    repomap(project, "record")
    return project


def calls_of(project):
    return json.loads((project / ".repomap" / "calls.json").read_text())


def test_the_jest_copy_has_the_same_app_and_tests():
    """shopkit-react-jest must stay the same app with the same tests, so both runners are checked against one
    expected.json: only the test imports differ ('@jest/globals', jest.fn)."""
    jest = EXAMPLES / "shopkit-react-jest"
    for source in (EXAMPLE / "src").rglob("*.ts*"):
        assert (jest / source.relative_to(EXAMPLE)).read_text() == source.read_text(), source.name
    assert (jest / "expected.json").read_text() == (EXAMPLE / "expected.json").read_text()
    for test in (EXAMPLE / "tests").iterdir():
        vitest_text = test.read_text().replace("vi.fn()", "jest.fn()")
        same_lines = [line for line in vitest_text.splitlines() if "from \"vitest\"" not in line]
        assert [line for line in (jest / "tests" / test.name).read_text().splitlines()
                if "from \"@jest/globals\"" not in line] == same_lines, test.name


def test_a_react_project_is_found_without_options(recorded):
    """The .tsx tests are found and the package is src/shop-ui, with no flags."""
    memory = json.loads((recorded / ".repomap" / "memory.json").read_text())
    assert memory["package"] == "src/shop-ui"
    assert set(memory["tests_map"]) == set(EXPECTED)


def test_each_test_calls_the_functions_written_down_by_hand(recorded):
    """Each test's named calls, components included, are the ones expected.json lists."""
    calls = calls_of(recorded)
    for test, expected in EXPECTED.items():
        called = {row[3] for row in calls[test]["rows"] if "<anonymous" not in row[3] and not row[3].startswith("<step>")}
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


def flow(project, test):
    """The rows 'repomap flow run' gives the VS Code panel for one test."""
    return json.loads(repomap(project, "flow", "run", test, "--json"))["rows"]


def test_child_components_render_under_their_parent(recorded):
    """React calls LineItem and DiscountForm from its own loop, not from CartPage, yet in the recording they sit
    under CartPage's render, as they do on the page."""
    rows = flow(recorded, "tests/CartPage.test.tsx::Cart::shows the items and the total")
    page = next(row for row in rows if row["function"] == "shop-ui/CartPage.tsx:CartPage")
    assert page["kind"] == "render" and page["info"]["render"] == 1 and "why" not in page["info"]
    children = [row["function"].split(":")[1] for row in rows if row["parent_seq"] == page["seq"] and row.get("kind")]
    assert children == ["LineItem", "LineItem", "DiscountForm", "CartPage.useEffect"]


def test_a_re_render_says_why(recorded):
    """Typing re-renders DiscountForm because its text state changed; applying the code re-renders CartPage because
    its discount state changed, and DiscountForm again because CartPage hands it a new onApply."""
    rows = flow(recorded, "tests/CartPage.test.tsx::Cart::applies a discount code")
    renders = [(row["function"].split(":")[1], row["info"]) for row in rows if row.get("kind") == "render"]
    form = [info for name, info in renders if name == "DiscountForm"]
    assert form[1]["why"] == ['state 1: "" -> "S"']
    assert form[6]["why"] == ['state 1: "SAVE1" -> "SAVE10"'] and form[6]["render"] == 7
    page = [info for name, info in renders if name == "CartPage"]
    assert page[1]["why"] == ["state 2: null -> { code: 'SAVE10', percent: 10 }"]
    assert form[7]["why"] == ["props onApply changed"]


def test_memo_rows_skipped_by_react_are_shown(recorded):
    """After 'Remove Mug', CartPage renders again but the Tea row keeps its props, so memo skips it: that shows as a
    skipped render rather than nothing at all."""
    rows = flow(recorded, "tests/CartPage.test.tsx::Cart::removing an item saves the smaller cart")
    skipped = [row for row in rows if row.get("info", {}).get("skipped")]
    assert [row["function"] for row in skipped] == ["shop-ui/LineItem.tsx:LineItem"]
    assert skipped[0]["info"]["skipped"] == "memo, same props"


def test_effects_run_under_the_render_they_follow(recorded):
    """useEffect runs after React commits, from React's own scheduler; it is put under the render it followed, and
    saveCart, which it calls, under it."""
    rows = flow(recorded, "tests/CartPage.test.tsx::Cart::removing an item saves the smaller cart")
    effects = [row for row in rows if row.get("kind") == "effect"]
    renders = [row for row in rows if row["function"] == "shop-ui/CartPage.tsx:CartPage"]
    assert [effect["parent_seq"] for effect in effects] == [render["seq"] for render in renders]
    save = next(row for row in rows if row["parent_seq"] == effects[1]["seq"])
    assert save["function"] == "shop-ui/storage.ts:saveCart"


def test_the_text_flow_view_marks_renders(recorded):
    """'repomap flow run' in a terminal shows the render count and reason beside each component."""
    text = repomap(recorded, "flow", "run", "tests/CartPage.test.tsx::Cart::removing an item saves the smaller cart")
    assert "DiscountForm  render 2: props onApply changed" in text
    assert "LineItem  skipped: memo, same props" in text
    assert "CartPage.useEffect  effect" in text


def test_clicks_and_typing_are_step_rows_before_what_they_cause(recorded):
    """'user.type(field, "SAVE10")' and 'user.click(Apply)' become headings in call order: typing is followed by
    DiscountForm's onChange and renders, the click by apply, applyCode and CartPage's next render."""
    rows = flow(recorded, "tests/CartPage.test.tsx::Cart::applies a discount code")
    steps = [row for row in rows if row.get("kind") == "step"]
    assert [step["info"] for step in steps] == [
        {"action": "type", "target": "Discount code", "text": "SAVE10"},
        {"action": "click", "target": "Apply"}]
    after_click = [row["function"].split(":")[1] for row in rows if row["seq"] > steps[1]["seq"]][:3]
    assert after_click == ["DiscountForm.apply", "CartPage.applyCode", "parseCode"]


def test_the_text_flow_view_shows_steps_as_headings(recorded):
    """In a terminal, a step reads as the test would say it."""
    text = repomap(recorded, "flow", "run", "tests/CartPage.test.tsx::Cart::applies a discount code")
    assert ' type "SAVE10" into "Discount code"\n' in text
    assert ' click "Apply"\n' in text


def test_steps_are_not_counted_as_code(recorded):
    """A step is a heading, not a function: graph metrics, which count what runs under each function, leave it out."""
    from repomap import graph, graphmetrics
    db = graph.connect(recorded / ".repomap" / "graph.db")
    assert not any(unit.startswith("<step>") for unit in graphmetrics.traced_reach(db))


def test_a_change_to_a_child_component_reaches_the_component_that_renders_it(recorded):
    """React, not CartPage, calls LineItem, so no call arrow joins them; the '<LineItem />' in CartPage's JSX is a
    'renders' arrow, and impact follows it from LineItem to CartPage."""
    from repomap import graph
    db = graph.connect(recorded / ".repomap" / "graph.db")
    renders = set(db.execute("SELECT src, dst FROM effective_arrows WHERE kind = 'renders'"))
    assert renders == {("shop-ui/CartPage.tsx:CartPage", "shop-ui/LineItem.tsx:LineItem"),
                       ("shop-ui/CartPage.tsx:CartPage", "shop-ui/DiscountForm.tsx:DiscountForm")}
    result = graph.impact(db, {"shop-ui/LineItem.tsx:LineItem"})
    page = next(item for item in result["downstream"] if item["key"] == "shop-ui/CartPage.tsx:CartPage")
    assert page["via"] == "shop-ui/LineItem.tsx:LineItem" and page["source"] == "static"


def test_call_from_counts_only_renders_that_ran(recorded):
    """After 'Remove Mug' memo skips the Tea row: that row ran nothing, so it isn't a call 'call --from' can pick.
    LineItem really ran twice in that test (Mug, Tea), and the second can be run again with another item."""
    test = "tests/CartPage.test.tsx::Cart::removing an item saves the smaller cart"
    args = ["call", "--from", test, "--function", "shop-ui/LineItem.tsx:LineItem"]
    result = json.loads(repomap(recorded, *args, "--nth", "2", "--set", "item={ ...item, name: 'Cocoa' }", "--json"))
    assert "Cocoa" in json.dumps(result), result

    refused = subprocess.run([sys.executable, "-m", "repomap", *args, "--nth", "3"], cwd=recorded, capture_output=True,
                             text=True, env={"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]})
    assert refused.returncode != 0 and "has 2 recorded calls" in refused.stderr


def test_a_component_renders_with_the_props_given(recorded):
    """'repomap call FILE:<LineItem ... />' renders the component in the project's own runner: it answers with the
    HTML, and the run in the Flow list has the render rows."""
    jsx = "<LineItem item={{ sku: 'C3', name: 'Cocoa', price: 4.5, qty: 3 }} onRemove={() => {}} />"
    result = json.loads(repomap(recorded, "call", f"src/shop-ui/LineItem.tsx:{jsx}", "--json"))
    assert result["result"]["returned"] == {
        "type": "HTML", "repr": "<li><span>Cocoa</span> × 3 <span>$13.50</span><button>Remove Cocoa</button></li>"}
    rows = json.loads(repomap(recorded, "flow", "run", result["name"], "--json"))["rows"]
    assert rows[0]["function"] == "shop-ui/LineItem.tsx:LineItem" and rows[0]["kind"] == "render"


def test_a_render_takes_names_from_the_package(recorded):
    """The JSX may use what the package exports (here parseCode from the index) and plain JavaScript globals."""
    jsx = "<CartPage initialItems={[{ sku: 'A', name: parseCode('save10').code, price: Math.max(1, 2), qty: 1 }]} store={{ save() {} }} />"
    result = json.loads(repomap(recorded, "call", f"src/shop-ui/CartPage.tsx:{jsx}", "--json"))
    assert "<span>SAVE10</span>" in result["result"]["returned"]["repr"] and "Total $2.00" in result["result"]["returned"]["repr"]


def test_components_are_offered_as_jsx_with_their_props(recorded):
    """'repomap callables', which the editor asks, offers a component as JSX with its destructured props as the
    things to fill in, also when it is wrapped in memo."""
    for file, template, props in [
            ("LineItem.tsx", "<LineItem item={item} onRemove={onRemove} />", ["item", "onRemove"]),
            ("DiscountForm.tsx", "<DiscountForm onApply={onApply} />", ["onApply"])]:
        answer = json.loads(repomap(recorded, "callables", f"src/shop-ui/{file}", "--json"))
        component = answer["callables"][0]
        assert component["component"] and component["template"] == template
        assert [arg["name"] for arg in component["args"]] == props
    totals = json.loads(repomap(recorded, "callables", "src/shop-ui/totals.ts", "--json"))["callables"]
    assert not any(callable.get("component") for callable in totals)  # hooks and helpers stay calls
