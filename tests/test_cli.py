"""
Unit tests for the ``maria`` command line.
"""

from pathlib import Path

import pytest

from maria import cli

pytestmark = pytest.mark.unit


def run(*args: str) -> int:
    """Run the command line with these arguments."""
    return cli.main(list(args))


class TestCommandLine:
    """The commands a keeper uses, end to end in a temporary folder."""

    def test_init_add_verify_and_render(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """A notebook can be started, written, checked and read."""
        nb = tmp_path / "nb"
        entry = tmp_path / "e.md"
        entry.write_text("# First\n\n## Observations\nIt worked.\n")
        assert run("init", str(nb), "--owner", "Jane Doe", "--lab", "Example Lab", "--project", "P") == 0
        assert run("--notebook", str(nb), "add", str(entry), "--kind", "observation") == 0
        assert run("--notebook", str(nb), "verify") == 0
        assert run("--notebook", str(nb), "render") == 0
        assert "## M-0001: First" in capsys.readouterr().out

    def test_verify_exits_non_zero_on_a_changed_record(self, tmp_path: Path) -> None:
        """A script can stop on a notebook that does not verify."""
        nb = tmp_path / "nb"
        entry = tmp_path / "e.md"
        entry.write_text("# First\n\n## Observations\nIt worked.\n")
        run("init", str(nb), "--owner", "L", "--lab", "x", "--project", "y")
        run("--notebook", str(nb), "add", str(entry))
        path = nb / "entries.jsonl"
        path.write_text(path.read_text().replace("It worked.", "It worked well."))
        assert run("--notebook", str(nb), "verify") == 1

    def test_a_refused_correction_exits_non_zero(self, tmp_path: Path) -> None:
        """Quoting words that are not in the entry is an error, not a silent change."""
        nb = tmp_path / "nb"
        entry = tmp_path / "e.md"
        entry.write_text("# First\n\n## Observations\n12 of 10\n")
        run("init", str(nb), "--owner", "L", "--lab", "x", "--project", "y")
        run("--notebook", str(nb), "add", str(entry))
        assert run("--notebook", str(nb), "correct", "M-0001", "--field", "observations",
                   "--was", "11 of 10", "--now", "10 of 10", "--why", "typo") == 2


class TestViewer:
    """The viewer is built from the command line, with figures attached there."""

    def test_add_with_a_figure_then_build_the_site(self, tmp_path: Path) -> None:
        """A figure given on the command line is shown on the entry's page."""
        nb = tmp_path / "nb"
        entry = tmp_path / "e.md"
        entry.write_text("# First\n\n## Observations\nIt worked.\n")
        picture = tmp_path / "gel.png"
        picture.write_bytes(b"png")
        run("init", str(nb), "--owner", "L", "--lab", "x", "--project", "y")
        assert run("--notebook", str(nb), "add", str(entry), "--figure", str(picture), "The gel") == 0
        assert run("--notebook", str(nb), "site", "--out", str(tmp_path / "out")) == 0
        assert "The gel" in (tmp_path / "out" / "M-0001.html").read_text()


class TestDraftFiles:
    """A draft that cannot be read is refused (exit 2) with a message, never a traceback."""

    def notebook(self, tmp_path: Path) -> str:
        nb = tmp_path / "nb"
        run("init", str(nb), "--owner", "J", "--lab", "L", "--project", "P")
        return str(nb)

    def test_a_missing_draft_is_refused(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Exit 2 and the file named, so an agent does not read it as a broken record."""
        assert run("--notebook", self.notebook(tmp_path), "add", str(tmp_path / "nope.md")) == 2
        assert "nope.md" in capsys.readouterr().err

    def test_a_draft_that_is_not_utf8_is_refused(self, tmp_path: Path,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
        """Bytes that are not UTF-8 are refused rather than crashing."""
        bad = tmp_path / "bad.md"
        bad.write_bytes(b"# T\n## Observations\n\xff\xfe\n")
        assert run("--notebook", self.notebook(tmp_path), "add", str(bad)) == 2
        assert "UTF-8" in capsys.readouterr().err
