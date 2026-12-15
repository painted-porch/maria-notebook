"""
Unit tests for a notebook's own entry sections, chosen when it is started.

A chemistry lab may write Aim, Procedure and Yield; a field ecologist Site,
Conditions and Counts. The default is the seven sections of a standard lab
notebook entry, which notebooks started before sections were configurable keep.
"""

import json
from pathlib import Path

import pytest

from maria import cli, journal, site

pytestmark = pytest.mark.unit

FIELD = ["Site", "Conditions", "Counts", "Notes"]


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with field-ecology sections."""
    return journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab",
                                   project="Pond survey", sections=FIELD)


class TestSections:
    """The sections are fixed when the notebook starts and used everywhere after."""

    def test_the_default_is_the_standard_seven(self, tmp_path: Path) -> None:
        """A notebook started without sections uses the standard ones."""
        nb = journal.Notebook.create(tmp_path / "nb", owner="J", lab="L", project="P")
        assert nb.sections == journal.SECTIONS

    def test_chosen_sections_are_kept_in_the_header(self, book: journal.Notebook) -> None:
        """The headings and their keys are written into notebook.json."""
        header = json.loads((book.root / "notebook.json").read_text())
        assert header["sections"] == {"site": "Site", "conditions": "Conditions",
                                      "counts": "Counts", "notes": "Notes"}
        assert journal.Notebook(book.root).sections == header["sections"]

    def test_an_entry_is_read_with_the_notebooks_headings(self, book: journal.Notebook) -> None:
        """The Markdown headings are this notebook's, not the standard ones."""
        fields = journal.parse_markdown("# Visit 1\n\n## Site\nPond A\n\n## Counts\n12 newts\n",
                                        book.sections)
        entry = book.add(fields, author="J", kind="observation")
        assert (entry["site"], entry["counts"]) == ("Pond A", "12 newts")

    def test_a_standard_heading_is_refused_where_it_was_not_chosen(self, book: journal.Notebook) -> None:
        """Results is not a section of this notebook, so it is refused by name."""
        with pytest.raises(journal.JournalError, match="Counts"):
            journal.parse_markdown("# T\n\n## Results\nr\n", book.sections)
        with pytest.raises(journal.JournalError, match="unknown fields"):
            book.add({"title": "T", "results": "r"}, author="J")

    def test_a_heading_with_spaces_becomes_a_key(self, tmp_path: Path) -> None:
        """'Materials and methods' is kept as materials_and_methods."""
        nb = journal.Notebook.create(tmp_path / "nb", owner="J", lab="L", project="P",
                                     sections=["Materials and methods", "Yield (%)"])
        assert nb.sections == {"materials_and_methods": "Materials and methods", "yield": "Yield (%)"}

    @pytest.mark.parametrize("bad, match", [
        ([], "at least one"),
        (["Notes", "notes"], "twice"),
        (["Title"], "title"),
        (["Data"], "reserved"),
        (["???"], "letter"),
    ])
    def test_bad_sections_are_refused(self, tmp_path: Path, bad: list[str], match: str) -> None:
        """Empty, repeated, reserved or unnameable sections are refused, and no notebook is made."""
        with pytest.raises(journal.JournalError, match=match):
            journal.Notebook.create(tmp_path / "nb", owner="J", lab="L", project="P", sections=bad)
        assert not (tmp_path / "nb" / "notebook.json").exists()

    def test_a_correction_names_a_section_of_this_notebook(self, book: journal.Notebook) -> None:
        """Corrections reach the notebook's own sections, and the page shows the correction."""
        book.add({"title": "Visit", "counts": "12 newts"}, author="J")
        book.correct("M-0001", "counts", "12 newts", "21 newts", "transposed digits", author="J")
        assert "~~12 newts~~ 21 newts" in book.render()

    def test_the_viewer_and_the_rendered_notebook_use_the_headings(self, book: journal.Notebook,
                                                                  tmp_path: Path) -> None:
        """Pages show the notebook's headings."""
        book.add({"title": "Visit", "site": "Pond A"}, author="J")
        out = site.build(book, tmp_path / "out")
        assert "<h2>Site</h2>" in (out / "M-0001.html").read_text()
        assert "### Site" in book.render()


class TestCommandLine:
    """``maria init --sections`` and ``maria add`` with the notebook's headings."""

    def test_init_with_sections_then_add(self, tmp_path: Path) -> None:
        """The headings chosen at init are the ones an entry file uses."""
        nb = tmp_path / "nb"
        assert cli.main(["init", str(nb), "--owner", "J", "--lab", "L", "--project", "P",
                         "--sections", "Aim", "Procedure", "Yield"]) == 0
        entry = tmp_path / "e.md"
        entry.write_text("# Batch 3\n\n## Aim\nmake it\n\n## Yield\n82%\n")
        assert cli.main(["--notebook", str(nb), "add", str(entry), "--kind", "observation"]) == 0
        assert journal.Notebook(nb).entries()[0]["yield"] == "82%"
