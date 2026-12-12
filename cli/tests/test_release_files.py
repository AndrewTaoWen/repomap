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
