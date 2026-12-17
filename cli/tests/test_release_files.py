"""The license and release details agree across the pip package, the VS Code extension and the Claude Code plugin."""
import json
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_the_pip_package_ships_the_same_license_as_the_repository():
    assert (REPO / "cli" / "LICENSE").read_text() == (REPO / "LICENSE").read_text()


def test_every_piece_says_it_is_mit_licensed():
    pyproject = tomllib.loads((REPO / "cli" / "pyproject.toml").read_text())
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    plugin = json.loads((REPO / "claude-plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert pyproject["project"]["license"] == "MIT"
    assert extension["license"] == "MIT"
    assert plugin["license"] == "MIT"
    assert (REPO / "LICENSE").read_text().startswith("MIT License")


def test_nothing_still_points_at_the_old_devex_lab_name():
    """The repository was renamed from devex-lab to repomap; links, the plugin marketplace and the publisher follow it."""
    checked = ["README.md", ".claude-plugin/marketplace.json", "claude-plugin/README.md",
               "claude-plugin/.claude-plugin/plugin.json", "claude-plugin/skills/repomap/SKILL.md",
               "github-action/README.md", "cli/README.md", "cli/pyproject.toml", "vscode-extension/package.json",
               "vscode-extension/README.md"]
    still_old = [name for name in checked if "devex-lab" in (REPO / name).read_text()]
    assert still_old == []


def test_the_plugin_installs_as_repomap_at_repomap():
    marketplace = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert marketplace["name"] == "repomap"
    assert [plugin["name"] for plugin in marketplace["plugins"]] == ["repomap"]
    assert json.loads((REPO / "vscode-extension" / "package.json").read_text())["publisher"] == "repomap-tools"


def test_pip_installs_repomap_tests_but_the_commands_keep_the_repomap_name():
    """'repomap' is too close to the 'repo-map' project for PyPI, so only the pip name differs."""
    project = tomllib.loads((REPO / "cli" / "pyproject.toml").read_text())["project"]
    assert project["name"] == "repomap-tests"
    assert set(project["scripts"]) == {"repomap", "repomap-mcp"}
    assert (REPO / "cli" / "src" / "repomap" / "__init__.py").exists()


def test_the_three_pieces_release_with_one_version_number():
    package_version = (REPO / "cli" / "src" / "repomap" / "__init__.py").read_text().split('__version__ = "')[1].split('"')[0]
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    plugin = json.loads((REPO / "claude-plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert extension["version"] == package_version
    assert plugin["version"] == package_version


def test_the_extension_names_its_repository_for_the_marketplace_page():
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    assert extension["repository"]["url"] == "https://github.com/AndrewTaoWen/repomap.git"
    assert "private" not in extension


def test_the_release_workflow_publishes_with_the_extensions_own_vsce():
    """The workflow runs vsce by version; it should be the one the extension builds and tests with."""
    workflow = (REPO / ".github" / "workflows" / "release.yml").read_text()
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    vsce_version = extension["devDependencies"]["@vscode/vsce"]
    published_with = {line.split("@vscode/vsce@")[1].split()[0] for line in workflow.splitlines() if "@vscode/vsce@" in line}
    assert published_with == {vsce_version}
    assert "https://pypi.org/project/repomap-tests/" in workflow


def test_install_steps_use_the_pypi_name():
    """'pip install repomap' would fetch nothing (or someone else's package later), so the docs say repomap-tests."""
    import re
    docs = ["README.md", "cli/README.md", "claude-plugin/README.md", "claude-plugin/skills/repomap/SKILL.md",
            "docs/mcp-server.md", "docs/releasing.md", "vscode-extension/README.md"]
    wrong = [(name, found) for name in docs
             for found in re.findall(r"pip install ['\"]?repomap(?![-\w])\S*", (REPO / name).read_text())]
    assert wrong == []


def test_the_pypi_page_is_the_short_user_facing_readme():
    """PyPI shows 'readme' from pyproject.toml; it should be the short page, not the long command reference."""
    project = tomllib.loads((REPO / "cli" / "pyproject.toml").read_text())["project"]
    assert project["readme"] == {"file": "PYPI.md", "content-type": "text/markdown"}
    page = (REPO / "cli" / "PYPI.md").read_text()
    assert 'pip install "repomap-tests[mcp]"' in page
    assert len(page.split()) < 400


def test_the_pypi_page_has_no_private_or_broken_links():
    """PyPI can't follow links relative to the repository, and private artifact links don't open for anyone else."""
    import re
    page = (REPO / "cli" / "PYPI.md").read_text()
    targets = re.findall(r"\]\(([^)]+)\)", page)
    assert targets, "expected at least one link or image"
    assert [target for target in targets if not target.startswith("https://")] == []
    assert "claude.ai" not in page
    assert "werkzeug" not in page.lower()
    for target in targets:
        prefix = "https://raw.githubusercontent.com/AndrewTaoWen/repomap/main/"
        if target.startswith(prefix):
            assert (REPO / target.removeprefix(prefix)).exists(), target


def test_the_pypi_page_examples_use_real_commands():
    """Each '$ repomap ...' example on the PyPI page names a command the CLI has."""
    import re
    import subprocess
    import sys
    page = (REPO / "cli" / "PYPI.md").read_text()
    shown = set(re.findall(r"^\$ repomap (\w+)", page, re.MULTILINE))
    assert {"record", "impact", "query", "call"} <= shown
    help_text = subprocess.run([sys.executable, str(REPO / "cli" / "repomap.py"), "--help"],
                               capture_output=True, text=True).stdout
    assert [command for command in shown if f"repomap {command}" not in help_text] == []


def test_install_steps_use_the_extensions_real_marketplace_id():
    """The Marketplace ID is publisher.name; 'andrewtaowen' was taken, so the publisher is 'repomap-tools'."""
    import re
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    marketplace_id = f'{extension["publisher"]}.{extension["name"]}'
    assert marketplace_id == "repomap-tools.repomap"
    # The Marketplace display name 'repomap' was taken; Andrew picked a name that says what it does.
    assert extension["displayName"] == "Pytest Code Graph"
    docs = ["README.md", "ROADMAP.md", "cli/PYPI.md", "docs/releasing.md", "vscode-extension/README.md",
            ".github/workflows/release.yml"]
    wrong = [(name, found) for name in docs
             for found in re.findall(r"(?:code --install-extension |`)([\w-]+\.repomap)\b", (REPO / name).read_text())
             if found != marketplace_id]
    assert wrong == []
    assert "andrewtaowen.repomap" not in " ".join((REPO / name).read_text() for name in docs)


def test_the_extension_ships_a_128_pixel_png_icon_for_the_marketplace():
    """The Marketplace only shows an icon given as a PNG; 128 x 128 is its listed size."""
    extension = json.loads((REPO / "vscode-extension" / "package.json").read_text())
    icon = REPO / "vscode-extension" / extension["icon"]
    header = icon.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n"
    assert (int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")) == (128, 128)


def test_the_readme_header_shows_the_logo():
    assert '<img src="docs/logo/repomap.svg"' in (REPO / "README.md").read_text().splitlines()[0]


def test_the_marketplace_page_is_short_and_build_steps_live_in_develop_md():
    """The extension README is its Marketplace page; build-from-source steps are for contributors."""
    page = (REPO / "vscode-extension" / "README.md").read_text()
    assert len(page.split()) < 400
    assert "npm run package" not in page
    assert "npm run package" in (REPO / "vscode-extension" / "DEVELOP.md").read_text()
