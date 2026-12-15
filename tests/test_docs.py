"""
Unit tests that keep the documentation true to the code.
"""

import re
from pathlib import Path

import pytest

from maria import cli, journal

pytestmark = pytest.mark.unit

DOCS = Path(__file__).resolve().parent.parent / "docs"


def test_the_documented_hash_recipe_matches_maria() -> None:
    """The Python in docs/file-format.md computes the same hash Maria seals entries with."""
    text = (DOCS / "file-format.md").read_text()
    recipe = re.search(r"```python\n(.*?)```", text, re.S)
    assert recipe is not None
    scope: dict[str, object] = {}
    exec(recipe.group(1), scope)
    entry = {"number": 1, "id": "M-0001", "title": "Catalase at 50 °C", "observations": "4 of 10",
             "prev_hash": journal.GENESIS, "hash": "x"}
    assert scope["entry_hash"](entry) == journal.entry_hash(entry)  # type: ignore[operator]


def test_every_command_has_a_reference_entry() -> None:
    """docs/commands.md describes every command the maria parser accepts, and no others."""
    parser = cli.build_parser()
    commands = set(next(a for a in parser._actions if a.dest == "command").choices)
    documented = set(re.findall(r"^### `maria (\w+)", (DOCS / "commands.md").read_text(), re.M))
    assert documented == commands


def test_the_examples_are_valid_entries() -> None:
    """The example entry files parse with the standard sections."""
    for path in (DOCS.parent / "examples" / "entries").glob("*.md"):
        assert journal.parse_markdown(path.read_text())["title"]
