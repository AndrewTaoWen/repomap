"""'repomap trace' on a TypeScript project: a whole Node program, run with repomap's recorder loaded after the
project's own loader (tsx), saved as a run the Flow view can follow. Uses the node:test example, which has tsx."""
import json, os, shutil, subprocess, sys

import pytest

from conftest import CLI

EXAMPLE = CLI / "examples" / "shopkit-node"

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (EXAMPLE / "node_modules").exists(),
                                reason="needs Node and 'npm ci' in examples/shopkit-node")

# a small program that uses the shop, and fails when asked to
DEMO = """import { Cart, Catalog, total } from "../src/shopkit/index";

const catalog = new Catalog();
catalog.add("pen", 2.5);
const cart = new Cart(catalog);
cart.add("pen", 3);
console.log("total", total(cart));
if (process.argv[2] === "boom") cart.add("nope");
"""


def repomap(cwd, *args):
    """Run the CLI the way a user would, with Node on PATH."""
    env = {"PYTHONPATH": str(CLI / "src"), "PATH": os.environ["PATH"]}
    return subprocess.run([sys.executable, "-m", "repomap", *args], cwd=cwd, capture_output=True, text=True, env=env)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """The node:test example with scripts/demo.ts added, sharing the example's installed packages."""
    folder = tmp_path_factory.mktemp("trace-js") / "shopkit-node"
    shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns("node_modules", ".repomap"))
    (folder / "node_modules").symlink_to(EXAMPLE / "node_modules")
    (folder / "scripts").mkdir()
    (folder / "scripts" / "demo.ts").write_text(DEMO)
    return folder


def saved_run(project, name):
    return json.loads((project / ".repomap" / "runs.json").read_text())[name]


def test_a_program_run_with_tsx_is_recorded_in_order(project):
    """'npx tsx script.ts' works with no recording made first: every package call the program made is saved in
    order, with its output and exit code."""
    done = repomap(project, "trace", "--", "npx", "tsx", "scripts/demo.ts")

    assert done.returncode == 0, done.stderr + done.stdout
    assert "total 7.88" in done.stdout and "exited with 0" in done.stdout
    run = saved_run(project, "run::npx tsx scripts/demo.ts")
    called = [row[3] for row in run["rows"]]
    assert called[:3] == ["shopkit/catalog.ts:Catalog.add", "shopkit/cart.ts:Cart.constructor", "shopkit/cart.ts:Cart.add"]
    assert "shopkit/checkout.ts:total" in called and "shopkit/money.ts:roundCents" in called
    assert run["result"]["exit"] == 0


def test_an_uncaught_error_is_kept_with_the_calls_before_it(project):
    """A program that dies still gives a run: the calls up to the error, the error itself and exit code 1. Node's
    own flags ('--import tsx') are kept, in front of repomap's."""
    done = repomap(project, "trace", "--", "node", "--import", "tsx", "scripts/demo.ts", "boom")

    assert done.returncode == 0, done.stderr
    assert 'raised Error: unknown product "nope"' in done.stdout
    run = saved_run(project, "run::node --import tsx scripts/demo.ts boom")
    assert run["result"]["exit"] == 1
    assert [row[3] for row in run["rows"]][-2:] == ["shopkit/cart.ts:Cart.add", "shopkit/catalog.ts:Catalog.has"]


def test_a_command_that_isnt_node_stops_with_a_message(project):
    """Only Node programs can be traced in a TypeScript project; anything else says what to run instead."""
    done = repomap(project, "trace", "--", "python", "x.py")

    assert done.returncode != 0
    assert "isn't 'node' or 'tsx'" in done.stderr
