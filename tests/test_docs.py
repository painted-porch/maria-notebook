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


SKILL = DOCS.parent / "skills" / "maria"


def _options(command: str) -> set[str]:
    """The long options a maria command accepts, including those of its own subcommands."""
    parser = cli.build_parser()
    found: set[str] = set()
    todo = [next(a for a in parser._actions if a.dest == "command").choices[command]]
    while todo:
        sub = todo.pop()
        for action in sub._actions:
            found |= {o for o in action.option_strings if o.startswith("--")}
            if isinstance(action.choices, dict):
                todo.extend(action.choices.values())
    return found


def test_the_skill_names_only_real_commands_and_options() -> None:
    """Every `maria <command> --option` the agent skill tells an agent to run exists.

    A command continued onto the next line with a backslash is read whole, and an option
    mentioned anywhere else in the skill must belong to at least one command.
    """
    parser = cli.build_parser()
    commands = set(next(a for a in parser._actions if a.dest == "command").choices)
    every = {o for c in commands for o in _options(c)} | {o for a in parser._actions
                                                          for o in a.option_strings}
    text = (SKILL / "SKILL.md").read_text().replace("\\\n", " ")
    for command, rest in re.findall(r"maria (?:--notebook \S+ )?(\w+)([^`\n]*)", text):
        if command not in commands:
            continue
        for option in re.findall(r"(--[a-z][a-z-]*)", rest):
            assert option in _options(command), f"maria {command} has no {option}"
    used = {c for c, _ in re.findall(r"`maria (?:--notebook \S+ )?(\w+)([^`]*)`", text)}
    assert used <= commands, f"the skill names commands maria lacks: {used - commands}"
    named = set(re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", text))
    assert named <= every, f"the skill names options maria lacks: {named - every}"


def test_the_skill_has_the_frontmatter_an_agent_needs() -> None:
    """The skill starts with a name and a description, and its writing guide is beside it."""
    text = (SKILL / "SKILL.md").read_text()
    head = text.split("---")[1]
    assert re.search(r"^name: maria$", head, re.M) and "description:" in head
    assert (SKILL / "WRITING.md").is_file()
