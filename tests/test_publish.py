"""
Unit tests for publishing a notebook: its record committed to git and pushed.

Each test pushes to a bare repository in a temporary folder.
"""

import json
import subprocess
from pathlib import Path

import pytest

from maria import cli, journal, publish

pytestmark = pytest.mark.unit


def git(root: Path, *args: str) -> str:
    """Run git and return what it printed."""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=True).stdout


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with one entry, in a git repository whose origin is a bare repository."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    git(nb.root, "init", "--quiet", "-b", "main")
    git(nb.root, "config", "user.name", "Test")
    git(nb.root, "config", "user.email", "test@example.invalid")
    git(nb.root, "remote", "add", "origin", str(remote))
    nb.add({"title": "First", "observations": "o"}, author="L")
    return nb


def remote(book: journal.Notebook) -> Path:
    """The bare repository the notebook pushes to."""
    return book.root.parent / "remote.git"


class TestPublish:
    """The record reaches the remote, and only the record."""

    def test_the_record_is_committed_and_pushed(self, book: journal.Notebook) -> None:
        """After publishing, the remote holds the same entries."""
        done = publish.publish(book)
        assert done["committed"] and done["entries"] == 1
        pushed = git(remote(book), "show", "main:entries.jsonl")
        assert pushed == (book.root / "entries.jsonl").read_text()
        assert git(remote(book), "log", "-1", "--format=%s", "main").strip() == "M-0001: First"

    def test_drafts_and_the_viewer_stay_behind(self, book: journal.Notebook) -> None:
        """Only notebook.json, entries, anchors and figures are committed."""
        (book.root / "drafts").mkdir()
        (book.root / "drafts" / "m1.md").write_text("# First\n")
        (book.root / "site").mkdir()
        (book.root / "site" / "index.html").write_text("<p>")
        publish.publish(book)
        files = git(remote(book), "ls-tree", "-r", "--name-only", "main").split()
        assert files == ["entries.jsonl", "notebook.json"]

    def test_an_anchor_is_written_and_pushed(self, book: journal.Notebook) -> None:
        """--anchor seals the head and the seal leaves with the record."""
        done = publish.publish(book, anchor=True)
        assert done["anchor"]["head"] == book.entries()[-1]["hash"]
        line = json.loads(git(remote(book), "show", "main:anchors.jsonl"))
        assert line == done["anchor"]

    def test_a_later_publish_names_only_the_new_entries(self, book: journal.Notebook) -> None:
        """Each commit message lists what that commit adds."""
        publish.publish(book)
        book.add({"title": "Second", "observations": "o"}, author="L")
        book.add({"title": "Third", "observations": "o"}, author="L")
        publish.publish(book)
        body = git(remote(book), "log", "-1", "--format=%B", "main")
        assert body.startswith("M-0002 to M-0003")
        assert "M-0001" not in body

    def test_nothing_new_still_pushes(self, book: journal.Notebook) -> None:
        """A retry after a failed push commits nothing and pushes what is there."""
        publish.publish(book)
        done = publish.publish(book)
        assert not done["committed"]
        assert git(remote(book), "rev-parse", "main").strip() == done["commit"]


class TestRefusals:
    """Publishing never sends a record that is broken or rewritten."""

    def test_a_notebook_that_does_not_verify_is_not_published(self, book: journal.Notebook) -> None:
        """A changed entry stops the push."""
        path = book.root / "entries.jsonl"
        path.write_text(path.read_text().replace('"o"', '"changed"'))
        with pytest.raises(journal.JournalError, match="does not verify"):
            publish.publish(book)

    def test_a_record_rewritten_after_publishing_is_refused(self, book: journal.Notebook) -> None:
        """A consistent rewrite of what was already pushed is caught before it is committed."""
        publish.publish(book)
        (book.root / "entries.jsonl").write_text("")
        book.add({"title": "Rewritten", "observations": "o"}, author="L")
        with pytest.raises(journal.JournalError, match="no longer begins with"):
            publish.publish(book)

    def test_a_notebook_outside_git_is_refused(self, tmp_path: Path) -> None:
        """A notebook that is not a repository says how to set one up."""
        nb = journal.Notebook.create(tmp_path / "plain", owner="L", lab="x", project="y")
        with pytest.raises(journal.JournalError, match="git init"):
            publish.publish(nb)

    def test_the_command_exits_1_on_a_broken_record(self, book: journal.Notebook) -> None:
        """A script can stop on a notebook that would not publish."""
        path = book.root / "entries.jsonl"
        path.write_text(path.read_text().replace('"o"', '"changed"'))
        assert cli.main(["--notebook", str(book.root), "publish"]) == 1
