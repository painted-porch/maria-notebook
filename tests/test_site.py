"""
Unit tests for the notebook's viewer: figures kept inside the notebook, and the pages that show them.
"""

from pathlib import Path

import pytest

from maria import journal, site

pytestmark = pytest.mark.unit


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """An empty notebook."""
    return journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab",
                                   project="Enzyme kinetics")


def figure(tmp_path: Path, name: str, body: bytes = b"x") -> Path:
    """Write a small file to attach."""
    path = tmp_path / name
    path.write_bytes(body)
    return path


class TestFigures:
    """A figure is copied into the notebook and fingerprinted, so the record holds it."""

    def test_a_figure_is_copied_into_the_notebook(self, book: journal.Notebook, tmp_path: Path) -> None:
        """The entry names the copy, its size and its hash, with its caption."""
        entry = book.add({"title": "t", "observations": "o"}, author="L",
                         figures=[(figure(tmp_path, "plot.html", b"<p>hi</p>"), "The titration curve")])
        fig = entry["figures"][0]
        assert (book.root / fig["file"]).read_bytes() == b"<p>hi</p>"
        assert fig["caption"] == "The titration curve" and len(fig["sha256"]) == 64

    def test_a_figure_changed_inside_the_notebook_fails_verification(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """Swapping a nicer picture in is caught."""
        entry = book.add({"title": "t", "observations": "o"}, author="L",
                         figures=[(figure(tmp_path, "gel.png", b"one"), "")])
        (book.root / entry["figures"][0]["file"]).write_bytes(b"two")
        assert any("gel.png" in p for p in book.verify())


class TestPages:
    """The viewer shows every entry and each figure in the way its kind needs."""

    def test_the_index_lists_every_entry_and_says_the_chain_verifies(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """Contents and the integrity line are on the first page."""
        book.add({"title": "First run", "observations": "o"}, author="L")
        out = site.build(book, tmp_path / "out")
        page = (out / "index.html").read_text()
        assert "First run" in page and "M-0001" in page and "verifies" in page

    def test_each_kind_of_figure_is_shown_as_it_should_be(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """A page is framed, a picture is an image, a film plays, data is linked."""
        book.add({"title": "t", "observations": "o"}, author="L", figures=[
            (figure(tmp_path, "plot.html"), "plot"), (figure(tmp_path, "gel.png"), "gel"),
            (figure(tmp_path, "film.mp4"), "film"), (figure(tmp_path, "runs.jsonl", b'{"a":1}\n'), "raw")])
        page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
        assert "<iframe" in page and "<img" in page and "<video" in page and "runs.jsonl" in page

    def test_a_corrected_word_is_struck_through_on_the_page(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """The old words stay visible, struck, with the correction beside them."""
        book.add({"title": "t", "observations": "12 of 10"}, author="L")
        book.correct("M-0001", field="observations", was="12 of 10", now="10 of 10",
                     why="typo", author="L")
        page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
        assert "<del>12 of 10</del>" in page and "10 of 10" in page

    def test_a_tampered_notebook_says_so_on_every_page(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """The warning is not hidden on the index."""
        book.add({"title": "t", "observations": "a"}, author="L")
        book.entries_path.write_text(book.entries_path.read_text().replace('"a"', '"b"'))
        out = site.build(book, tmp_path / "out")
        assert "does not verify" in (out / "M-0001.html").read_text().lower()

    def test_a_models_words_cannot_inject_markup(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Every field is escaped before it is shown."""
        book.add({"title": "<script>x</script>", "observations": "a"}, author="L")
        page = (site.build(book, tmp_path / "out") / "index.html").read_text()
        assert "<script>x</script>" not in page


class TestAwayFromTheData:
    """Pages built where the raw data is absent say so instead of saying the notebook is broken."""

    def test_the_banner_counts_the_data_not_checked(self, book: journal.Notebook, tmp_path: Path) -> None:
        """The box stays green and names how many files were not checked."""
        data = figure(tmp_path, "runs.jsonl", b"one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.unlink()
        out = site.build(book, tmp_path / "site", require_data=False)
        index = (out / "index.html").read_text()
        assert 'class="ok"' in index
        assert "1 raw data file stays on the keeper's machine and was not checked here" in index

    def test_on_the_keepers_machine_a_missing_file_is_still_red(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Without the option a missing data file still fails the page."""
        data = figure(tmp_path, "runs.jsonl", b"one\n")
        book.add({"title": "t", "observations": "o"}, author="L", data=[data], no_code="test data")
        data.unlink()
        index = (site.build(book, tmp_path / "site") / "index.html").read_text()
        assert 'class="bad"' in index


class TestSections:
    """A section's text is shown as the paragraphs, lists and tables it was written as."""

    def page_for(self, book: journal.Notebook, tmp_path: Path, text: str) -> str:
        """Add one entry whose results are ``text`` and return its page."""
        book.add({"title": "t", "results": text}, author="L")
        out = site.build(book, tmp_path / "out")
        return (out / "M-0001.html").read_text()

    def test_a_pipe_table_becomes_a_table(self, book: journal.Notebook, tmp_path: Path) -> None:
        """A Markdown table is drawn as a table, with its first row as the header."""
        page = self.page_for(book, tmp_path, "| Run | Turns |\n| --- | --- |\n| grip | 614 |")
        assert "<th>Run</th>" in page and "<td>614</td>" in page and "| Run |" not in page

    def test_bullets_become_a_list(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Lines starting with a dash are one list."""
        page = self.page_for(book, tmp_path, "- one\n- two")
        assert "<ul><li>one</li><li>two</li></ul>" in page

    def test_a_numbered_item_continues_on_an_indented_line(self, book: journal.Notebook, tmp_path: Path) -> None:
        """An indented line after a numbered item belongs to that item."""
        page = self.page_for(book, tmp_path, "1. Ask each moment.\n   Count the answers.\n2. Score them.")
        assert "<ol><li>Ask each moment. Count the answers.</li><li>Score them.</li></ol>" in page

    def test_lines_of_a_paragraph_join_and_blank_lines_split_paragraphs(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """One sentence a line still reads as one paragraph; a blank line starts the next."""
        page = self.page_for(book, tmp_path, "First sentence.\nSecond sentence.\n\nNew paragraph.")
        assert "<p>First sentence. Second sentence.</p><p>New paragraph.</p>" in page

    def test_bold_and_code_are_shown(self, book: journal.Notebook, tmp_path: Path) -> None:
        """**Bold** and `code` are drawn, not printed with their marks."""
        page = self.page_for(book, tmp_path, "Run **once** with `maria add`.")
        assert "<b>once</b>" in page and "<code>maria add</code>" in page

    def test_html_in_a_section_is_shown_as_text(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Nothing written in an entry can inject markup into the viewer."""
        page = self.page_for(book, tmp_path, "<script>alert(1)</script>")
        assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page

    def test_a_correction_inside_a_table_cell_is_shown_in_place(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """A corrected value in a table keeps the table and shows the old value struck through."""
        book.add({"title": "t", "results": "| Run | Turns |\n| --- | --- |\n| grip | 641 |"}, author="L")
        book.correct("M-0001", "results", "641", "614", "typed the digits the wrong way round", "L")
        page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
        assert "<td><del>641</del> <ins>614</ins>" in page


class TestLaterEntries:
    """An entry's page names the later entries that build on it, so an addendum is found from the original."""

    def test_a_later_entry_that_builds_on_this_one_is_listed(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """M-0001's page links M-0002, which builds on it."""
        book.add({"title": "Run", "results": "r"}, author="L")
        book.add({"title": "Conclusion for the run", "conclusion": "c"}, author="L", refs=["M-0001"])
        page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
        assert 'Built on by <a href="M-0002.html">M-0002</a>' in page


class TestChainPage:
    """The chain is drawn on a page of its own, linked from the integrity box, not on the first page."""

    @pytest.fixture
    def built(self, book: journal.Notebook, tmp_path: Path) -> Path:
        """A notebook of three entries with one anchor, built."""
        for n in range(3):
            book.add({"title": f"Run {n}", "observations": "o"}, author="L")
        book.anchor()
        return site.build(book, tmp_path / "out")

    def test_the_first_page_does_not_draw_the_chain(self, built: Path) -> None:
        """The contents follow the topics without a wall of links in between."""
        page = (built / "index.html").read_text()
        assert 'class="chain"' not in page and "<h2>The chain</h2>" not in page

    def test_the_integrity_box_links_to_the_chain(self, built: Path) -> None:
        """Whoever wants to see the links finds them from the verdict."""
        assert 'href="chain.html"' in (built / "index.html").read_text()

    def test_every_entry_page_links_to_the_chain_too(self, built: Path) -> None:
        """The box is the same on every page, and so is its link."""
        assert 'href="chain.html"' in (built / "M-0002.html").read_text()

    def test_the_chain_page_links_every_entry_with_its_fingerprint(self, book: journal.Notebook,
                                                                  built: Path) -> None:
        """Each link shows the entry and the start of its hash, in order."""
        page = (built / "chain.html").read_text()
        ids = [e["id"] for e in book.entries()]
        assert [page.index(f'href="{i}.html"') for i in ids] == sorted(
            page.index(f'href="{i}.html"') for i in ids)
        assert all(e["hash"][:6] in page for e in book.entries())

    def test_the_chain_page_lists_the_anchors(self, book: journal.Notebook, built: Path) -> None:
        """Each anchor is shown with when it was written, the head it holds and how many entries."""
        page = (built / "chain.html").read_text()
        mark = book.anchors()[0]
        assert mark["head"] in page and mark["at"][:16].replace("T", " ") in page
        assert "after 3 entries" in page

    def test_the_chain_page_leads_back_to_the_contents(self, built: Path) -> None:
        """It is reached and left like any other page."""
        assert 'href="index.html"' in (built / "chain.html").read_text()

    def test_the_chain_page_does_not_link_to_itself(self, built: Path) -> None:
        """Its own integrity box has no link back to the page it is on."""
        assert 'href="chain.html"' not in (built / "chain.html").read_text()

    def test_the_anchors_come_before_the_links(self, built: Path) -> None:
        """The short table of anchors is not buried below every link."""
        page = (built / "chain.html").read_text()
        assert page.index("<h2>Anchors</h2>") < page.index('class="chain"')


def test_the_viewer_keeps_both_corrections_when_the_second_quotes_a_digit(
        book: journal.Notebook, tmp_path: Path) -> None:
    """Correcting '0' after 'n=1' keeps both marks on the entry's page, with no stray characters."""
    book.add({"title": "t", "observations": "n=1 run, failures: 0"}, author="J")
    book.correct("M-0001", "observations", "n=1", "n=2", "miscounted", author="J")
    book.correct("M-0001", "observations", "0", "3", "misread", author="J")
    page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
    assert "<del>n=1</del> <ins>n=2</ins>" in page and "<del>0</del> <ins>3</ins>" in page
    assert not any(0xE000 <= ord(ch) <= 0xF8FF for ch in page)
