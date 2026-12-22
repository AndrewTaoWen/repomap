"""'repomap call' on TypeScript projects (docs/typescript-design.md, D12): the call runs as a one-test file in the
project's own test runner, so it is recorded like a test and saved as a run the Flow view can follow. Each runner's
copy of the shopkit example is used, with no recording made first."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI

EXAMPLES = {"vitest": "shopkit-ts", "jest": "shopkit-jest", "node-test": "shopkit-node", "mocha": "shopkit-mocha"}
ROUND_CENTS = "src/shopkit/money.ts:roundCents(1.005)"


def example_ready(runner):
    """Whether the runner's example has its packages installed, so the test can run."""
    return shutil.which("node") and (CLI / "examples" / EXAMPLES[runner] / "node_modules").exists()


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True, env=env)


def copy_of_example(folder, runner):
    """The runner's shopkit example under 'folder', sharing the example's installed packages."""
    example = CLI / "examples" / EXAMPLES[runner]
    project = folder / example.name
    shutil.copytree(example, project, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (project / "node_modules").symlink_to(example / "node_modules")
    return project


def saved_runs(project):
    return json.loads((project / ".repomap" / "runs.json").read_text())


@pytest.fixture(scope="module")
def vitest_project(tmp_path_factory):
    if not example_ready("vitest"):
        pytest.skip("needs Node and 'npm ci' in examples/shopkit-ts")
    return copy_of_example(tmp_path_factory.mktemp("call-vitest"), "vitest")


@pytest.mark.parametrize("runner", list(EXAMPLES))
def test_a_call_runs_in_each_runner_and_is_saved_as_a_run(tmp_path, runner):
    """Whichever runner the project uses, the call returns the real value, its one call is recorded with the
    argument given, and the temporary test file is gone afterwards. Jest's example only looks in tests/ ('roots'),
    so this also checks that the call's file is reached anyway."""
    if not example_ready(runner):
        pytest.skip(f"needs Node and 'npm ci' in examples/{EXAMPLES[runner]}")
    project = copy_of_example(tmp_path, runner)

    done = repomap(project, "call", ROUND_CENTS)

    assert done.returncode == 0, done.stderr + done.stdout
    assert "roundCents(1.005) returned 1.01" in done.stdout
    run = saved_runs(project)["call::" + ROUND_CENTS]
    assert [row[3] for row in run["rows"]] == ["shopkit/money.ts:roundCents"]
    assert run["rows"][0][4] == {"amount": {"type": "number", "repr": "1.005"}}
    assert not list((project / ".repomap" / "call").glob("repomap-call.test.*"))


def test_a_call_that_throws_is_saved_with_what_it_raised(vitest_project):
    """An error is an answer too: the run keeps the calls made up to it and says what was raised."""
    done = repomap(vitest_project, "call", "src/shopkit/catalog.ts:new Catalog().add('pen', -1)")

    assert done.returncode == 0, done.stderr
    assert "raised RangeError: price can't be negative" in done.stdout
    run = saved_runs(vitest_project)["call::src/shopkit/catalog.ts:new Catalog().add('pen', -1)"]
    assert run["rows"][-1][3] == "shopkit/catalog.ts:Catalog.add" and run["rows"][-1][6] == "RangeError"


def test_what_the_package_index_exports_is_in_scope(vitest_project):
    """Building the objects a call needs often takes other classes: the package index's exports can be used from
    any module, as the Python version gives the top package."""
    expression = "src/shopkit/money.ts:(() => { const c = new Catalog(); c.add('pen', 2); return new Cart(c).catalog.priceOf('pen'); })()"
    done = repomap(vitest_project, "call", expression)

    assert done.returncode == 0, done.stderr
    assert "returned 2" in done.stdout


def test_the_file_can_be_named_without_its_extension_or_folder(vitest_project):
    """'money' and 'src/shopkit/money' find src/shopkit/money.ts, the same as its full path."""
    for spec in ("money:formatPrice(3)", "src/shopkit/money:formatPrice(3)"):
        done = repomap(vitest_project, "call", spec)
        assert done.returncode == 0, done.stderr
        assert 'returned "$3.00"' in done.stdout


def test_an_expression_that_isnt_javascript_stops_with_a_message(vitest_project):
    """A typo is reported as such, and nothing is saved for it."""
    done = repomap(vitest_project, "call", "src/shopkit/money.ts:roundCents(")

    assert done.returncode != 0
    assert "is not a JavaScript expression" in done.stderr
    assert "call::src/shopkit/money.ts:roundCents(" not in saved_runs(vitest_project)


def test_a_file_that_doesnt_exist_stops_with_a_message(vitest_project):
    """The file is checked before any runner starts."""
    done = repomap(vitest_project, "call", "src/shopkit/nope.ts:x()")

    assert done.returncode != 0
    assert "no TypeScript or JavaScript file 'src/shopkit/nope.ts'" in done.stderr


# ---------- 'repomap call --from': one recorded call, with other values ----------

CHECKOUT_TEST = "tests/checkout.test.ts::total with tax"
CART_ADD = "shopkit/cart.ts:Cart.add"


@pytest.fixture(scope="module")
def recorded_vitest(tmp_path_factory):
    """The Vitest example, recorded, so a test's calls can be replayed."""
    if not example_ready("vitest"):
        pytest.skip("needs Node and 'npm ci' in examples/shopkit-ts")
    project = copy_of_example(tmp_path_factory.mktemp("call-from-vitest"), "vitest")
    done = repomap(project, "record")
    assert done.returncode == 0, done.stderr
    return project


@pytest.mark.parametrize("runner", list(EXAMPLES))
def test_call_from_a_test_replays_one_call_with_a_new_value(tmp_path, runner):
    """In each runner, the test runs up to its call of Cart.add, 'qty' becomes five times what the test passed, and
    only that call and what it calls are saved. 'sku' stays the test's own value."""
    if not example_ready(runner):
        pytest.skip(f"needs Node and 'npm ci' in examples/{EXAMPLES[runner]}")
    project = copy_of_example(tmp_path, runner)
    assert repomap(project, "record").returncode == 0

    done = repomap(project, "call", "--from", CHECKOUT_TEST, "--function", CART_ADD, "--set", "qty=qty*5")

    assert done.returncode == 0, done.stderr + done.stdout
    assert "Cart.add(qty=qty*5) returned undefined" in done.stdout
    run = saved_runs(project)[f"call::shopkit/cart.ts:Cart.add(qty=qty*5) in {CHECKOUT_TEST}"]
    assert [row[3] for row in run["rows"]] == [CART_ADD, "shopkit/catalog.ts:Catalog.has"]
    assert run["rows"][0][4] == {"sku": {"type": "string", "repr": '"book"'}, "qty": {"type": "number", "repr": "10"}}


def test_call_from_a_test_keeps_what_the_new_value_raised(recorded_vitest):
    """A value the function rejects gives a run that ends in the error, like any other call."""
    done = repomap(recorded_vitest, "call", "--from", CHECKOUT_TEST, "--function", CART_ADD, "--set", "sku='nope'")

    assert done.returncode == 0, done.stderr
    assert 'raised Error: unknown product "nope"' in done.stdout


def test_call_from_a_test_refuses_a_name_that_isnt_a_parameter(recorded_vitest):
    """A wrong name stops with the names it could have been."""
    done = repomap(recorded_vitest, "call", "--from", CHECKOUT_TEST, "--function", CART_ADD, "--set", "count=1")

    assert done.returncode != 0
    assert "count is not one of its parameters (sku, qty)" in done.stderr
