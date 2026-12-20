"""
Unit tests for the Maria journal: a lab notebook whose entries are chained by hash.

Each test works in a temporary folder and touches nothing else.
"""

import json
from pathlib import Path

import pytest

from maria import journal

pytestmark = pytest.mark.unit

MD = """# Catalase activity at three temperatures

## Objective
Test whether catalase from potato extract loses activity above 40 degrees Celsius.

## Materials and methods
Extract from 50 g of potato in 100 mL of buffer at pH 7.0, 3 temperatures, 10 trials each.

## Deviations
None.

## Observations
At 25 degrees Celsius the disc rose within 30 s in 12 of 10 trials.

## Results
Activity fell at 50 degrees Celsius.

## Conclusion
Consistent with denaturation above 40 degrees Celsius.

## Next steps
Repeat at 45 degrees Celsius.
"""


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """Create an empty notebook in a temporary folder."""
    return journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab",
                                   project="Enzyme kinetics")


class TestCreate:
    """A notebook starts with who owns it and nothing else."""

    def test_a_new_notebook_names_its_owner_and_has_no_entries(self, book: journal.Notebook) -> None:
        """Identification is recorded and the chain is empty."""
        assert book.header["owner"] == "Jane Doe"
        assert book.entries() == []

    def test_a_folder_that_already_holds_a_notebook_is_refused(self, book: journal.Notebook) -> None:
        """Creating over an existing notebook would hide the old one."""
        with pytest.raises(journal.JournalError):
            journal.Notebook.create(book.root, owner="x", lab="y", project="z")


class TestAdd:
    """Entries are numbered, timestamped by the tool and chained."""

    def test_entries_are_numbered_in_order(self, book: journal.Notebook) -> None:
        """The first entry is M-0001 and the next M-0002."""
        first = book.add(journal.parse_markdown(MD), author="Jane Doe")
        second = book.add({"title": "A note", "observations": "x"}, author="Jane Doe")
        assert (first["id"], second["id"]) == ("M-0001", "M-0002")

    def test_each_entry_carries_the_hash_of_the_one_before(self, book: journal.Notebook) -> None:
        """The chain links every entry to its predecessor."""
        first = book.add({"title": "one", "observations": "a"}, author="L")
        second = book.add({"title": "two", "observations": "b"}, author="L")
        assert first["prev_hash"] == journal.GENESIS
        assert second["prev_hash"] == first["hash"]

    def test_an_entry_without_a_title_is_refused(self, book: journal.Notebook) -> None:
        """Every entry needs a clear title."""
        with pytest.raises(journal.JournalError):
            book.add({"observations": "x"}, author="L")

    def test_markdown_sections_become_the_entry_fields(self) -> None:
        """The headings of an entry file map to its sections."""
        fields = journal.parse_markdown(MD)
        assert fields["title"] == "Catalase activity at three temperatures"
        assert fields["materials_methods"].startswith("Extract from 50 g")
        assert fields["next_steps"] == "Repeat at 45 degrees Celsius."

    def test_an_unknown_heading_is_refused(self) -> None:
        """A section the journal does not know would be silently lost."""
        with pytest.raises(journal.JournalError):
            journal.parse_markdown("# T\n\n## Feelings\nfine\n")


class TestData:
    """Raw data is referenced by its fingerprint, so a changed file is caught."""

    def test_an_attached_file_is_recorded_by_size_and_hash(self, book: journal.Notebook, tmp_path: Path) -> None:
        """The entry records the file's fingerprint."""
        data = tmp_path / "runs.jsonl"
        data.write_text("one\n")
        entry = book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        assert entry["data"][0]["bytes"] == 4
        assert len(entry["data"][0]["sha256"]) == 64

    def test_a_data_file_changed_afterwards_fails_verification(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Verification re-reads every attached file."""
        data = tmp_path / "runs.jsonl"
        data.write_text("one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.write_text("two\n")
        problems = book.verify()
        assert any("runs.jsonl" in p for p in problems)

    def test_a_missing_data_file_fails_verification_by_default(self, book: journal.Notebook, tmp_path: Path) -> None:
        """On the keeper's machine a data file that has gone is a problem."""
        data = tmp_path / "runs.jsonl"
        data.write_text("one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.unlink()
        assert any("data file missing" in p for p in book.verify())
        assert book.missing_data() == [str(data)]

    def test_away_from_the_data_a_missing_file_is_passed_over(self, book: journal.Notebook, tmp_path: Path) -> None:
        """A copy without the raw data still verifies its chain and figures."""
        data = tmp_path / "runs.jsonl"
        data.write_text("one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.unlink()
        assert book.verify(require_data=False) == []

    def test_away_from_the_data_a_changed_file_is_still_caught(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Passing over absent files never passes over a present, changed one."""
        data = tmp_path / "runs.jsonl"
        data.write_text("one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.write_text("two\n")
        assert any("runs.jsonl" in p for p in book.verify(require_data=False))


class TestIntegrity:
    """An edit to the record after the fact is detected."""

    def test_an_untouched_notebook_verifies(self, book: journal.Notebook) -> None:
        """No problems are reported for an honest chain."""
        book.add({"title": "one", "observations": "a"}, author="L")
        book.add({"title": "two", "observations": "b"}, author="L")
        assert book.verify() == []

    def test_rewriting_an_old_entry_is_detected(self, book: journal.Notebook) -> None:
        """Changing a word in entry 1 breaks its hash."""
        book.add({"title": "one", "observations": "a"}, author="L")
        book.add({"title": "two", "observations": "b"}, author="L")
        lines = book.entries_path.read_text().splitlines()
        first = json.loads(lines[0])
        first["observations"] = "something nicer"
        lines[0] = json.dumps(first)
        book.entries_path.write_text("\n".join(lines) + "\n")
        assert any("M-0001" in p for p in book.verify())

    def test_deleting_an_entry_is_detected(self, book: journal.Notebook) -> None:
        """Removing entry 2 of 3 breaks the link from entry 3."""
        for n in range(3):
            book.add({"title": f"e{n}", "observations": "x"}, author="L")
        lines = book.entries_path.read_text().splitlines()
        book.entries_path.write_text("\n".join([lines[0], lines[2]]) + "\n")
        assert book.verify() != []

    def test_a_tampered_chain_refuses_new_entries(self, book: journal.Notebook) -> None:
        """Nothing is added on top of a record that does not verify."""
        book.add({"title": "one", "observations": "a"}, author="L")
        book.entries_path.write_text(book.entries_path.read_text().replace('"a"', '"b"'))
        with pytest.raises(journal.JournalError):
            book.add({"title": "two", "observations": "b"}, author="L")


class TestCorrections:
    """A mistake is struck through, never erased."""

    def test_a_correction_is_a_new_entry_pointing_at_the_old_one(self, book: journal.Notebook) -> None:
        """The original stays in the chain unchanged."""
        first = book.add({"title": "one", "observations": "12 of 10"}, author="L")
        fix = book.correct("M-0001", field="observations", was="12 of 10", now="10 of 10",
                           why="typed the wrong count", author="L")
        assert fix["kind"] == "correction"
        assert book.entries()[0]["hash"] == first["hash"]

    def test_a_correction_must_quote_text_that_is_really_there(self, book: journal.Notebook) -> None:
        """A correction that does not match the record is refused."""
        book.add({"title": "one", "observations": "12 of 10"}, author="L")
        with pytest.raises(journal.JournalError):
            book.correct("M-0001", field="observations", was="11 of 10", now="10 of 10",
                         why="x", author="L")

    def test_the_rendered_page_strikes_through_corrected_text(self, book: journal.Notebook) -> None:
        """The reader sees the old words struck and the new ones beside them."""
        book.add({"title": "one", "observations": "12 of 10"}, author="L")
        book.correct("M-0001", field="observations", was="12 of 10", now="10 of 10",
                     why="typed the wrong count", author="L")
        page = book.render()
        assert "~~12 of 10~~" in page and "10 of 10" in page and "M-0002" in page


class TestContents:
    """The table of contents lists every entry with its date and number."""

    def test_the_contents_list_every_entry(self, book: journal.Notebook) -> None:
        """One line an entry, in order."""
        book.add({"title": "one", "observations": "a"}, author="L")
        book.add({"title": "two", "observations": "b"}, author="L")
        toc = book.contents()
        assert [row["id"] for row in toc] == ["M-0001", "M-0002"]
        assert toc[1]["title"] == "two"


class TestAnchor:
    """The latest hash can be written down outside the notebook."""

    def test_an_anchor_records_the_head_of_the_chain(self, book: journal.Notebook) -> None:
        """The anchor names the last entry and its hash."""
        entry = book.add({"title": "one", "observations": "a"}, author="L")
        anchor = book.anchor()
        assert anchor["head"] == entry["hash"] and anchor["entries"] == 1

    def test_a_chain_rewritten_after_an_anchor_is_caught(self, book: journal.Notebook) -> None:
        """Rebuilding every hash still disagrees with the anchor written earlier."""
        book.add({"title": "one", "observations": "a"}, author="L")
        book.anchor()
        forged = journal.Notebook.create(book.root.parent / "forged", owner="L", lab="x", project="y")
        forged.add({"title": "one", "observations": "nicer"}, author="L")
        book.entries_path.write_text(forged.entries_path.read_text())
        assert any("anchor" in p for p in book.verify())


class TestTextOutsideSections:
    """Text an entry file holds outside any known section is refused, never silently dropped."""

    def test_text_before_the_first_section_is_refused(self) -> None:
        """A line between the title and the first section would be lost, so it is refused."""
        with pytest.raises(journal.JournalError, match="before the first"):
            journal.parse_markdown("# T\nA stray sentence.\n\n## Observations\nx\n")

    def test_a_smaller_heading_before_any_section_is_refused(self) -> None:
        """`### Objective` (as `maria render` prints) is not a section heading; refuse it."""
        with pytest.raises(journal.JournalError, match="## "):
            journal.parse_markdown("# T\n### Objective\nfind x\n")

    def test_blank_lines_and_sub_headings_inside_a_section_are_kept(self) -> None:
        """Blank lines are fine anywhere, and a `###` line inside a section is part of it."""
        fields = journal.parse_markdown("# T\n\n\n## Observations\n### Tray 1\n4 of 10\n")
        assert fields["observations"] == "### Tray 1\n4 of 10"

    def test_a_section_name_at_the_wrong_level_is_refused(self) -> None:
        """`### Results` after a real section would fold Results into it; refuse it."""
        with pytest.raises(journal.JournalError, match="## Results"):
            journal.parse_markdown("# T\n## Objective\nfind x\n### Results\n4 of 10\n")

    def test_heading_lines_inside_a_fenced_block_are_body_text(self) -> None:
        """A script's comments in a code block (`# Results`, `## Results`) stay in its section."""
        script = "```python\n# Results\n## Results\n### Results\nprint(1)\n```"
        fields = journal.parse_markdown(f"# T\n## Materials and methods\nRan:\n{script}\nThen stopped.\n"
                                        "## Results\n4 of 10\n")
        assert fields["materials_methods"] == f"Ran:\n{script}\nThen stopped."
        assert fields["results"] == "4 of 10"

    def test_a_tilde_fence_is_a_fence_too(self) -> None:
        """Markdown also fences code with ~~~."""
        fields = journal.parse_markdown("# T\n## Observations\n~~~\n## Results\n~~~\n")
        assert fields == {"title": "T", "observations": "~~~\n## Results\n~~~"}

    def test_a_fence_before_the_first_section_is_still_refused(self) -> None:
        """A code block between the title and the first section would be lost."""
        with pytest.raises(journal.JournalError, match="before the first"):
            journal.parse_markdown("# T\n```\ncode\n```\n## Observations\nx\n")

    def test_an_unclosed_fence_is_refused(self) -> None:
        """A block never closed would swallow every section after it, so it is refused."""
        with pytest.raises(journal.JournalError, match="never closed"):
            journal.parse_markdown("# T\n## Objective\nx\n```bash\nls\n## Results\n4 of 10\n")

    def test_a_longer_fence_is_not_closed_by_a_shorter_one(self) -> None:
        """Inside a ```` block, a ```bash line is text; only ```` (or longer) closes it."""
        body = "````\n```bash\nls\n```\n## Results\n````"
        fields = journal.parse_markdown(f"# T\n## Observations\n{body}\n## Results\n4 of 10\n")
        assert fields["observations"] == body and fields["results"] == "4 of 10"

    def test_a_deeply_indented_marker_is_not_a_fence(self) -> None:
        """Four or more spaces before ``` make it indented text, not the start of a block."""
        fields = journal.parse_markdown("# T\n## Observations\n    ```\n## Results\n4 of 10\n")
        assert fields["observations"] == "```" and fields["results"] == "4 of 10"

    def test_inline_triple_backticks_do_not_open_a_fence(self) -> None:
        """```x``` at the start of a line is inline code; it must not swallow later sections."""
        draft = "# T\n## Objective\n```x``` is the command\n## Results\n4 of 10\n```bash\nls\n```\n"
        fields = journal.parse_markdown(draft)
        assert fields["objective"] == "```x``` is the command"
        assert fields["results"] == "4 of 10\n```bash\nls\n```"

    def test_a_section_written_twice_is_refused(self) -> None:
        """A second '## Results' would overwrite the first, so it is refused."""
        with pytest.raises(journal.JournalError, match="twice"):
            journal.parse_markdown("# T\n## Results\nfirst 4 of 10\n## Observations\no\n"
                                   "## Results\nsecond 6 of 10\n")

    def test_an_indented_heading_is_a_heading(self) -> None:
        """Up to three spaces may precede a heading, as Markdown allows."""
        fields = journal.parse_markdown("# T\n## Observations\no\n   ## Results\n4 of 10\n")
        assert fields["observations"] == "o" and fields["results"] == "4 of 10"

    def test_an_indented_section_name_at_the_wrong_level_is_refused(self) -> None:
        """The heading-level rule sees through up to three spaces too."""
        with pytest.raises(journal.JournalError, match="## Results"):
            journal.parse_markdown("# T\n## Objective\nx\n  ### Results\n4 of 10\n")

    def test_the_title_must_come_before_the_first_section(self) -> None:
        """A '# ' line inside a section is not taken as the title of a draft that lacks one."""
        with pytest.raises(journal.JournalError, match="Title"):
            journal.parse_markdown("## Objective\nx\n# Notes from Tuesday\ny\n")

    @pytest.mark.parametrize("draft", ["# T\n## Objective\nx\n##\ny\n", "#\n## Objective\nx\n"])
    def test_an_empty_heading_is_refused_not_a_crash(self, draft: str) -> None:
        """A bare '##' or '#' line is refused with a message, never an exception."""
        with pytest.raises(journal.JournalError):
            journal.parse_markdown(draft)

    def test_a_bare_hash_inside_a_section_is_text(self) -> None:
        """A lone '#' after the title is not a section, so it stays in the section's text."""
        assert journal.parse_markdown("# T\n## Objective\nx\n#\ny\n")["objective"] == "x\n#\ny"


class TestCorrectionQuotes:
    """A correction must quote words that pick out exactly one place in the field."""

    @pytest.fixture
    def nb(self, tmp_path: Path) -> journal.Notebook:
        book = journal.Notebook.create(tmp_path / "nb", owner="J", lab="L", project="P")
        book.add({"title": "t", "observations": "4 of 10 then 4 of 10 again"}, author="J")
        return book

    def test_an_empty_was_is_refused(self, nb: journal.Notebook) -> None:
        """Empty words match everywhere, which would garble the entry's page for good."""
        with pytest.raises(journal.JournalError, match="empty"):
            nb.correct("M-0001", "observations", "", "x", "why", author="J")
        assert len(nb.entries()) == 1

    def test_words_found_twice_are_refused(self, nb: journal.Notebook) -> None:
        """Ambiguous words would strike every copy; quote enough to pick one."""
        with pytest.raises(journal.JournalError, match="2 times"):
            nb.correct("M-0001", "observations", "4 of 10", "5 of 10", "why", author="J")

    def test_words_found_once_are_corrected(self, nb: journal.Notebook) -> None:
        """Quoting enough to be unique works."""
        nb.correct("M-0001", "observations", "4 of 10 again", "5 of 10 again", "why", author="J")
        assert "~~4 of 10 again~~ 5 of 10 again" in nb.render()

    def test_the_same_correction_twice_is_refused(self, tmp_path: Path) -> None:
        """A repeated correction would nest strikethroughs for good; the second is refused."""
        nb = journal.Notebook.create(tmp_path / "nb2", owner="J", lab="L", project="P")
        nb.add({"title": "t", "observations": "12 of 10 discs rose"}, author="J")
        nb.correct("M-0001", "observations", "12 of 10", "10 of 10", "typo", author="J")
        with pytest.raises(journal.JournalError, match="M-0002"):
            nb.correct("M-0001", "observations", "12 of 10", "10 of 10", "typo", author="J")
        assert len(nb.entries()) == 2

    def test_a_correction_overlapping_an_earlier_one_is_refused(self, tmp_path: Path) -> None:
        """Words that overlap words already corrected are refused too."""
        nb = journal.Notebook.create(tmp_path / "nb3", owner="J", lab="L", project="P")
        nb.add({"title": "t", "observations": "12 of 10 discs rose"}, author="J")
        nb.correct("M-0001", "observations", "12 of 10", "10 of 10", "typo", author="J")
        with pytest.raises(journal.JournalError, match="already corrected"):
            nb.correct("M-0001", "observations", "of 10 discs", "of 10 disks", "spelling", author="J")

    def test_separate_words_in_the_same_field_can_each_be_corrected(self, tmp_path: Path) -> None:
        """Two corrections to different, non-overlapping words both stand."""
        nb = journal.Notebook.create(tmp_path / "nb4", owner="J", lab="L", project="P")
        nb.add({"title": "t", "observations": "12 of 10 discs rose at 52 C"}, author="J")
        nb.correct("M-0001", "observations", "12 of 10", "10 of 10", "typo", author="J")
        nb.correct("M-0001", "observations", "52 C", "50 C", "misread", author="J")
        text = nb.render()
        assert "~~12 of 10~~ 10 of 10" in text and "~~52 C~~ 50 C" in text

    def test_render_applies_each_correction_to_the_original_words_only(self, tmp_path: Path) -> None:
        """A later correction never strikes words an earlier correction put in."""
        nb = journal.Notebook.create(tmp_path / "nb5", owner="J", lab="L", project="P")
        nb.add({"title": "t", "observations": "12 of 10 discs; 10 of 10 trays"}, author="J")
        nb.correct("M-0001", "observations", "12 of 10", "10 of 10", "typo", author="J")
        nb.correct("M-0001", "observations", "10 of 10", "9 of 10", "recount", author="J")
        text = nb.render()
        assert ("~~12 of 10~~ 10 of 10 (corrected in M-0002) discs;"
                " ~~10 of 10~~ 9 of 10 (corrected in M-0003) trays") in text

    def test_a_correction_of_a_digit_does_not_break_an_earlier_one(self, tmp_path: Path) -> None:
        """Placeholders hold no digits, so correcting '0' cannot reach into an earlier mark."""
        nb = journal.Notebook.create(tmp_path / "nb6", owner="J", lab="L", project="P")
        nb.add({"title": "t", "observations": "n=1 run, failures: 0"}, author="J")
        nb.correct("M-0001", "observations", "n=1", "n=2", "miscounted", author="J")
        nb.correct("M-0001", "observations", "0", "3", "misread", author="J")
        text = nb.render()
        assert "~~n=1~~ n=2 (corrected in M-0002) run, failures: ~~0~~ 3 (corrected in M-0003)" in text
        assert not any(0xE000 <= ord(ch) <= 0xF8FF for ch in text)
