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
    assert json.loads((REPO / "vscode-extension" / "package.json").read_text())["publisher"] == "andrewtaowen"
