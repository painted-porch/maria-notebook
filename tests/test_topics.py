"""
Unit tests for topics: which line of work an entry belongs to, and a view of one line at a time.

Topics never change an entry already written. A new entry carries its topics
inside its seal; an older entry is given a topic by a label entry written at the
end of the chain, so the record of who labelled what, and when, is sealed too.
"""

from pathlib import Path

import pytest

from maria import cli, journal, site

pytestmark = pytest.mark.unit


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """An empty notebook."""
    return journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab",
                                   project="Enzyme kinetics")


def entry(book: journal.Notebook, title: str, **kwargs: object) -> dict[str, object]:
    """Write a short entry."""
    return book.add({"title": title, "observations": "o"}, author="L", **kwargs)  # type: ignore[arg-type]


class TestTopicsOnNewEntries:
    """A new entry names its topics, and they are sealed with it."""

    def test_a_new_topic_is_sealed_into_the_entry(self, book: journal.Notebook) -> None:
        """The topic is part of what the hash covers."""
        written = entry(book, "Kinetics plan", new_topics=["kinetics"])
        assert written["topics"] == ["kinetics"] and journal.entry_hash(written) == written["hash"]

    def test_a_known_topic_can_be_named_again(self, book: journal.Notebook) -> None:
        """Once a topic exists, later entries name it without starting it."""
        entry(book, "Kinetics plan", new_topics=["kinetics"])
        assert entry(book, "Kinetics run", topics=["kinetics"])["topics"] == ["kinetics"]

    def test_an_unknown_topic_is_refused(self, book: journal.Notebook) -> None:
        """A misspelt topic does not quietly start a second line of work."""
        entry(book, "Kinetics plan", new_topics=["kinetics"])
        with pytest.raises(journal.JournalError, match="kinetic"):
            entry(book, "Kinetics run", topics=["kinetic"])

    def test_starting_a_topic_that_exists_is_refused(self, book: journal.Notebook) -> None:
        """A topic is started once."""
        entry(book, "Kinetics plan", new_topics=["kinetics"])
        with pytest.raises(journal.JournalError, match="already"):
            entry(book, "Kinetics run", new_topics=["kinetics"])

    @pytest.mark.parametrize("name", ["Kinetics", "cell culture", "-cells", "assays_", ""])
    def test_a_topic_name_must_be_a_lowercase_slug(self, book: journal.Notebook, name: str) -> None:
        """Topic names are lowercase words joined by hyphens, so a page can be named after one."""
        with pytest.raises(journal.JournalError, match="topic"):
            entry(book, "x", new_topics=[name])

    def test_an_entry_without_topics_takes_those_of_the_entries_it_builds_on(
            self, book: journal.Notebook) -> None:
        """A result that refers to its plan joins the plan's line of work."""
        entry(book, "Imaging plan", new_topics=["imaging"])
        entry(book, "Assays plan", new_topics=["assays"])
        assert entry(book, "Both", refs=["M-0001", "M-0002"])["topics"] == ["imaging", "assays"]

    def test_named_topics_win_over_the_referenced_ones(self, book: journal.Notebook) -> None:
        """A writer who names a topic gets that topic only."""
        entry(book, "Imaging plan", new_topics=["imaging"])
        entry(book, "Assays plan", new_topics=["assays"])
        assert entry(book, "Assays", topics=["assays"], refs=["M-0001"])["topics"] == ["assays"]

    def test_a_correction_takes_the_topics_of_the_entry_it_corrects(self, book: journal.Notebook) -> None:
        """A correction sits in the same line of work as what it corrects."""
        entry(book, "Imaging run", new_topics=["imaging"])
        fix = book.correct("M-0001", "observations", "o", "p", "typo", author="L")
        assert fix["topics"] == ["imaging"]

    def test_an_entry_with_no_topic_and_no_reference_has_none(self, book: journal.Notebook) -> None:
        """Nothing is guessed."""
        assert entry(book, "Loose")["topics"] == []

    def test_entries_written_before_topics_still_verify(self, book: journal.Notebook) -> None:
        """An entry with no topics field at all, as every entry before topics was, is still whole."""
        written = entry(book, "Old")
        line = book.entries_path.read_text()
        old = line.replace(', "topics": []', "")
        body = journal.json.loads(old)
        body["hash"] = journal.entry_hash(body)
        book.entries_path.write_text(journal.json.dumps(body) + "\n")
        assert "topics" not in book.entries()[0] and book.verify() == [] and written["id"] == "M-0001"


class TestLabels:
    """An older entry is given a topic by a sealed label entry, never by editing it."""

    def test_a_label_gives_earlier_entries_a_topic(self, book: journal.Notebook) -> None:
        """The labelled entries show the topic; their own words are untouched."""
        entry(book, "Run one")
        entry(book, "Run two")
        before = book.entries_path.read_text()
        book.label("kinetics", ["M-0001", "M-0002"], author="L", new=True)
        assert book.topics_of()["M-0001"] == ["kinetics"] and book.topics_of()["M-0002"] == ["kinetics"]
        assert book.entries_path.read_text().startswith(before) and book.verify() == []

    def test_a_label_is_an_entry_in_the_chain(self, book: journal.Notebook) -> None:
        """Who labelled what, and when, is part of the record."""
        entry(book, "Run one")
        label = book.label("kinetics", ["M-0001"], author="L", new=True)
        assert (label["kind"], label["labels"]) == ("label", {"topic": "kinetics", "entries": ["M-0001"],
                                                              "remove": False})

    def test_a_label_can_be_taken_off_by_a_later_label(self, book: journal.Notebook) -> None:
        """A wrong label is fixed by a new entry, as any mistake is."""
        entry(book, "Run one", new_topics=["kinetics"])
        book.label("kinetics", ["M-0001"], author="L", remove=True)
        assert book.topics_of()["M-0001"] == []

    def test_taking_off_a_topic_an_entry_does_not_have_is_refused(self, book: journal.Notebook) -> None:
        """A removal must name a topic the entry really has."""
        entry(book, "Run one", new_topics=["kinetics"])
        entry(book, "Run two")
        with pytest.raises(journal.JournalError, match="M-0002"):
            book.label("kinetics", ["M-0002"], author="L", remove=True)

    def test_labelling_an_entry_that_does_not_exist_is_refused(self, book: journal.Notebook) -> None:
        """Labels point only at entries already written."""
        entry(book, "Run one", new_topics=["kinetics"])
        with pytest.raises(journal.JournalError, match="M-0009"):
            book.label("kinetics", ["M-0009"], author="L")

    def test_a_label_with_an_unknown_topic_is_refused_unless_it_starts_one(
            self, book: journal.Notebook) -> None:
        """The same guard against misspellings as on a new entry."""
        entry(book, "Run one")
        with pytest.raises(journal.JournalError, match="kinetics"):
            book.label("kinetics", ["M-0001"], author="L")

    def test_a_label_counts_for_the_topics_a_later_entry_inherits(self, book: journal.Notebook) -> None:
        """A result built on a labelled plan joins the plan's topic."""
        entry(book, "Plan")
        book.label("assays", ["M-0001"], author="L", new=True)
        assert entry(book, "Result", refs=["M-0001"])["topics"] == ["assays"]

    def test_an_entry_can_hold_two_topics(self, book: journal.Notebook) -> None:
        """One approval can cover two lines of work."""
        entry(book, "Approves both")
        book.label("spectra", ["M-0001"], author="L", new=True)
        book.label("imaging", ["M-0001"], author="L", new=True)
        assert book.topics_of()["M-0001"] == ["spectra", "imaging"]

    def test_the_known_topics_are_listed_in_the_order_they_were_started(
            self, book: journal.Notebook) -> None:
        """The order the lines of work began in."""
        entry(book, "a", new_topics=["kinetics"])
        entry(book, "b")
        book.label("assays", ["M-0002"], author="L", new=True)
        assert book.known_topics() == ["kinetics", "assays"]


class TestTopicViews:
    """The table of contents, the rendered page and the viewer can show one topic."""

    def test_the_contents_carry_each_entrys_topics(self, book: journal.Notebook) -> None:
        """The table of contents says which line of work each entry is in."""
        entry(book, "a", new_topics=["kinetics"])
        assert book.contents()[0]["topics"] == ["kinetics"]

    def test_the_contents_can_be_cut_to_one_topic(self, book: journal.Notebook) -> None:
        """Only that topic's entries, in the order written."""
        entry(book, "a", new_topics=["kinetics"])
        entry(book, "b", new_topics=["assays"])
        entry(book, "c", topics=["kinetics"])
        assert [r["id"] for r in book.contents(topic="kinetics")] == ["M-0001", "M-0003"]

    def test_the_viewer_has_a_page_for_each_topic(self, book: journal.Notebook, tmp_path: Path) -> None:
        """A topic page lists that topic's entries and none of the others."""
        entry(book, "Rate run", new_topics=["kinetics"])
        entry(book, "Assays run", new_topics=["assays"])
        out = site.build(book, tmp_path / "out")
        page = (out / "topic-kinetics.html").read_text()
        assert "Rate run" in page and "Assays run" not in page

    def test_a_topic_page_names_only_the_other_topics_of_each_entry(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """On the kinetics page an entry shared with the assays shows the assays, not kinetics again."""
        entry(book, "a", new_topics=["kinetics"])
        entry(book, "b", new_topics=["assays"], topics=["kinetics"])
        page = (site.build(book, tmp_path / "out") / "topic-kinetics.html").read_text()
        rows = page.split("<tbody>")[1]
        assert 'href="topic-assays.html"' in rows and 'href="topic-kinetics.html"' not in rows

    def test_the_index_links_every_topic_with_its_count(self, book: journal.Notebook, tmp_path: Path) -> None:
        """The first page offers each line of work and how many entries it has."""
        entry(book, "a", new_topics=["cell-culture"])
        entry(book, "b", topics=["cell-culture"])
        page = (site.build(book, tmp_path / "out") / "index.html").read_text()
        assert 'href="topic-cell-culture.html"' in page and "Cell culture" in page and "(2)" in page

    def test_an_entry_page_steps_through_its_own_topic(self, book: journal.Notebook, tmp_path: Path) -> None:
        """From one kinetics entry the next kinetics entry is one click away, past the others."""
        entry(book, "a", new_topics=["kinetics"])
        entry(book, "b", new_topics=["assays"])
        entry(book, "c", topics=["kinetics"])
        page = (site.build(book, tmp_path / "out") / "M-0001.html").read_text()
        assert 'href="M-0003.html"><span class="long">Next in Kinetics: </span>M-0003' in page

    def test_a_label_page_links_the_entries_it_labels(self, book: journal.Notebook, tmp_path: Path) -> None:
        """A label entry shows which entries it gave the topic to."""
        entry(book, "a")
        book.label("assays", ["M-0001"], author="L", new=True)
        page = (site.build(book, tmp_path / "out") / "M-0002.html").read_text()
        assert 'href="M-0001.html"' in page and 'href="topic-assays.html"' in page

    def test_the_rendered_notebook_names_each_entrys_topics(self, book: journal.Notebook) -> None:
        """The one-page Markdown copy says the topic too."""
        entry(book, "a", new_topics=["kinetics"])
        assert "Topics: kinetics." in book.render()


class TestCommandLine:
    """The command line names topics, labels entries and cuts the contents."""

    def write(self, tmp_path: Path, title: str) -> str:
        """Write a draft entry and return its path."""
        path = tmp_path / f"{title}.md"
        path.write_text(f"# {title}\n\n## Observations\nfine\n")
        return str(path)

    def test_add_label_and_toc_by_topic(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Start a topic, label a range of older entries with it, then list only that topic."""
        nb = str(tmp_path / "nb")
        assert cli.main(["init", nb, "--owner", "L", "--lab", "G", "--project", "P"]) == 0
        for title in ("one", "two", "three"):
            assert cli.main(["--notebook", nb, "add", self.write(tmp_path, title)]) == 0
        assert cli.main(["--notebook", nb, "add", self.write(tmp_path, "four"), "--new-topic", "assays"]) == 0
        assert cli.main(["--notebook", nb, "label", "assays", "M-0001..M-0002"]) == 0
        capsys.readouterr()
        assert cli.main(["--notebook", nb, "toc", "--topic", "assays"]) == 0
        listed = capsys.readouterr().out
        assert "M-0001" in listed and "M-0002" in listed and "M-0004" in listed and "three" not in listed

    def test_a_misspelt_topic_exits_as_refused(self, tmp_path: Path) -> None:
        """A topic that does not exist is a refused request."""
        nb = str(tmp_path / "nb")
        cli.main(["init", nb, "--owner", "L", "--lab", "G", "--project", "P"])
        assert cli.main(["--notebook", nb, "add", self.write(tmp_path, "one"), "--topic", "gird"]) == 2

    def test_topics_lists_each_topic_with_its_count(
            self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """`maria topics` says what lines of work the notebook holds."""
        nb = str(tmp_path / "nb")
        cli.main(["init", nb, "--owner", "L", "--lab", "G", "--project", "P"])
        cli.main(["--notebook", nb, "add", self.write(tmp_path, "one"), "--new-topic", "kinetics"])
        capsys.readouterr()
        assert cli.main(["--notebook", nb, "topics"]) == 0
        assert "kinetics" in capsys.readouterr().out


class TestRefusalHints:
    """A refusal names the option that would work for the command that was run."""

    def test_label_with_an_unknown_topic_points_to_new(self, book: journal.Notebook) -> None:
        """`maria label` starts a topic with --new, so that is what its refusal suggests."""
        entry(book, "a")
        with pytest.raises(journal.JournalError) as raised:
            book.label("enzymes", ["M-0001"], author="L")
        assert "--new" in str(raised.value) and "--new-topic" not in str(raised.value)

    def test_add_with_an_unknown_topic_points_to_new_topic(self, book: journal.Notebook) -> None:
        """`maria add` starts a topic with --new-topic."""
        with pytest.raises(journal.JournalError, match="--new-topic"):
            entry(book, "a", topics=["enzymes"])
