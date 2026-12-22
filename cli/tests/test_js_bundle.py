"""The JS parts of repomap ship as one file, _plugin/js/repomap-js.mjs, inside the pip package (decision D10). These
check that the file matches its sources, works with no npm packages installed, and is in the package."""
import shutil, subprocess, sys, tomllib, zipfile
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parents[1]
BUNDLE = CLI / "src" / "repomap" / "_plugin" / "js" / "repomap-js.mjs"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node 20.6 or newer")


@needs_node
@pytest.mark.skipif(not (CLI / "node_modules").exists(), reason="needs 'npm ci' in cli/ (esbuild)")
def test_the_shipped_bundle_matches_its_sources():
    """Someone who changes a file in _plugin/js and forgets to rebuild gets told here, not by a user."""
    check = subprocess.run(["node", "scripts/bundle-js.mjs", "--check"], cwd=CLI, capture_output=True, text=True)
    assert check.returncode == 0, check.stderr


@needs_node
def test_the_bundle_works_with_no_npm_packages_around(tmp_path):
    """A user's project has none of our npm packages, so the bundle alone must rewrite code and record a call."""
    shutil.copy(BUNDLE, tmp_path / "repomap-js.mjs")
    script = tmp_path / "check.mjs"
    script.write_text("""
import { GLOBAL, Recorder, instrument } from "./repomap-js.mjs";
import { writeFileSync } from "node:fs";
const out = instrument("export function double(x) { return x * 2; }\\n",
                       { filename: process.argv[2] + "/pkg/a.js", packageRoot: process.argv[2] + "/pkg" });
writeFileSync(process.argv[2] + "/a.mjs", out.code);
const recorder = new Recorder("pkg");
globalThis[GLOBAL] = recorder;
recorder.beginTest("t::double");
const { double } = await import(process.argv[2] + "/a.mjs");
console.log(double(21));
recorder.endTest("pass");
console.log(JSON.stringify(recorder.output().calls["t::double"].rows[0][3]));
""")
    run = subprocess.run(["node", str(script), str(tmp_path)], cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["42", '"pkg/a.js:double"']


def test_the_pip_package_includes_the_bundle():
    """setuptools only ships files named in package-data; the bundle has to be one of them."""
    package_data = tomllib.loads((CLI / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["repomap"]
    for name in ("repomap-js.mjs", "repomap-reader.mjs", "vitest-setup.mjs", "vitest-global.mjs"):
        assert f"_plugin/js/{name}" in package_data
    assert BUNDLE.exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_built_wheel_contains_the_bundle_and_not_the_sources(tmp_path):
    """Only the two bundles and the two Vitest setup files (which Vitest needs as files) go into the wheel: the separate
    .mjs sources and node_modules stay out."""
    # build from a copy: building in place writes into cli/build, which the repository tracks
    source = tmp_path / "source"
    shutil.copytree(CLI, source, ignore=shutil.ignore_patterns("node_modules", "build", "*.egg-info", "__pycache__"))
    built = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-q",
                            "-w", str(tmp_path), str(source)], capture_output=True, text=True)
    if built.returncode:
        pytest.skip("couldn't build a wheel here: " + built.stderr[-300:])
    names = zipfile.ZipFile(next(tmp_path.glob("*.whl"))).namelist()
    js = sorted(name for name in names if "/_plugin/js/" in name)
    assert js == ["repomap/_plugin/js/repomap-js.mjs", "repomap/_plugin/js/repomap-reader.mjs",
                  "repomap/_plugin/js/vitest-global.mjs",
                  "repomap/_plugin/js/vitest-setup.mjs"]
