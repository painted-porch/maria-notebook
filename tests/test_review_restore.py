"""
Unit tests for ``maria review`` (a person is asked, claim by claim, whether they agree) and
``maria restore`` (sealed data files brought back from the notebook's storage).
"""

import hashlib
import json
from pathlib import Path

import pytest

from maria import claims, cli, journal, review, store

pytestmark = pytest.mark.unit


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with three entries on kinetics and two adopted claims and one draft."""
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    nb.add({"title": "Plan the temperature test", "objective": "o"}, author="J", kind="plan",
           new_topics=["kinetics"])
    nb.add({"title": "Extract A at 25 and 50 C", "results": "r"}, author="J", topics=["kinetics"])
    nb.add({"title": "Boiled-extract control", "results": "r"}, author="J", topics=["kinetics"])
    claims.add(nb, "kinetics", "Activity falls at 50 C.", strength="suggests",
               supporting=["M-0002"], author="Agent", role="result")
    claims.add(nb, "kinetics", "The rise needs active enzyme.", strength="suggests",
               supporting=["M-0003"], author="Agent", role="control", doubt="Is it the paper?")
    claims.add(nb, "kinetics", "A draft not yet adopted.", strength="may",
               supporting=["M-0002"], author="Agent")
    claims.adopt(nb, "kinetics", "C1", author="Agent")
    claims.adopt(nb, "kinetics", "C2", author="Agent")
    return nb


class Script:
    """Answers a review session's questions from a list, and keeps everything it printed."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []
        self.said: list[str] = []

    def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def say(self, text: str = "") -> None:
        self.said.append(text)


def run(book: journal.Notebook, answers: list[str], topic: str = "kinetics") -> tuple[dict[str, int], Script]:
    script = Script(answers)
    done = review.session(book, topic, author="Jane Doe", ask=script.ask, say=script.say)
    return done, script


class TestReview:
    """Each adopted claim waiting for review is put to the person, and their answer is recorded."""

    def test_agree_records_the_review(self, book: journal.Notebook) -> None:
        """Agreeing records a review by the person, with their note."""
        done, _ = run(book, ["a", "looks right", "a", ""])
        state = claims.current(book, "kinetics")
        assert state["C1"]["reviewed_by"] == "Jane Doe" and state["C1"]["review_note"] == "looks right"
        assert state["C2"]["reviewed_by"] == "Jane Doe" and done["agreed"] == 2

    def test_the_claim_is_shown_with_its_evidence_titles(self, book: journal.Notebook) -> None:
        """The person sees the claim, its strength and role, and what each entry is."""
        _, script = run(book, ["k", "k"])
        shown = "\n".join(script.said)
        assert "Activity falls at 50 C." in shown and "suggests" in shown and "result" in shown
        assert "M-0002 Extract A at 25 and 50 C" in shown and "Is it the paper?" in shown

    def test_drafts_are_not_asked_about_but_counted(self, book: journal.Notebook) -> None:
        """A draft is not ready for review; the session says how many wait to be adopted."""
        _, script = run(book, ["k", "k"])
        shown = "\n".join(script.said)
        assert "A draft not yet adopted." not in shown and "1 draft" in shown

    def test_stronger_revises_then_records_the_review(self, book: journal.Notebook) -> None:
        """'Stronger' moves the strength one step up, with the reason, and the new version is reviewed."""
        run(book, ["s", "two extracts agree", "k"])
        state = claims.current(book, "kinetics")["C1"]
        assert state["strength"] == "indicates" and state["reviewed_by"] == "Jane Doe"
        revision = [e for e in claims.events(book, "kinetics") if e["action"] == "revise"][-1]
        assert revision["why"] == "two extracts agree" and revision["author"] == "Jane Doe"

    def test_weaker_moves_one_step_down(self, book: journal.Notebook) -> None:
        """'Weaker' moves the strength one step down."""
        run(book, ["w", "one run only", "k"])
        assert claims.current(book, "kinetics")["C1"]["strength"] == "consistent-with"

    def test_change_rewrites_the_text(self, book: journal.Notebook) -> None:
        """'Change' takes new wording and a reason, then records the review of the new version."""
        run(book, ["c", "Activity falls at 50 C in one extract.", "narrower", "k"])
        state = claims.current(book, "kinetics")["C1"]
        assert state["text"] == "Activity falls at 50 C in one extract." and state["reviewed_by"] == "Jane Doe"

    def test_retire_needs_a_reason(self, book: journal.Notebook) -> None:
        """'Retire' asks for the reason until one is given."""
        run(book, ["r", "", "overstated", "k"])
        state = claims.current(book, "kinetics")["C1"]
        assert state["status"] == "retired" and state["retired_why"] == "overstated"

    def test_quit_stops_and_keeps_what_was_answered(self, book: journal.Notebook) -> None:
        """Quitting halfway keeps the reviews already recorded."""
        done, _ = run(book, ["a", "", "q"])
        state = claims.current(book, "kinetics")
        assert state["C1"]["reviewed_by"] == "Jane Doe" and state["C2"]["reviewed_by"] is None
        assert done["agreed"] == 1

    def test_end_of_input_stops_cleanly(self, book: journal.Notebook) -> None:
        """No more answers (Ctrl-D) ends the session without an error."""
        done, _ = run(book, [])
        assert done == {"agreed": 0, "revised": 0, "retired": 0, "skipped": 0}

    def test_an_unknown_answer_is_asked_again(self, book: journal.Notebook) -> None:
        """A typo is not taken as an answer."""
        run(book, ["x", "a", "", "k"])
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] == "Jane Doe"

    def test_a_stale_reviewed_claim_is_asked_again(self, book: journal.Notebook) -> None:
        """After new entries on the topic, a reviewed claim comes back to ask whether it still stands."""
        run(book, ["a", "", "a", ""])
        book.add({"title": "Extract B at 50 C", "results": "r"}, author="J", topics=["kinetics"])
        _, script = run(book, ["a", "still stands", "k"])
        shown = "\n".join(script.said)
        assert "newer on the topic: M-0004" in shown
        assert claims.stale(book, "kinetics").get("C1") is None

    def test_nothing_to_review_says_so(self, book: journal.Notebook) -> None:
        """When every adopted claim is reviewed and current, the session says so."""
        run(book, ["a", "", "a", ""])
        _, script = run(book, [])
        assert any("nothing to review" in line for line in script.said)

    def test_the_command_line_uses_the_notebook_owner_by_default(
            self, book: journal.Notebook, monkeypatch: pytest.MonkeyPatch,
            capsys: pytest.CaptureFixture[str]) -> None:
        """``maria review kinetics`` asks at the terminal and records the owner's review."""
        answers = iter(["a", "", "q"])
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        assert cli.main(["--notebook", str(book.root), "review", "kinetics"]) == 0
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] == "Jane Doe"
        assert "1 agreed" in capsys.readouterr().out


@pytest.fixture
def stored(book: journal.Notebook, tmp_path: Path) -> tuple[journal.Notebook, store.Folder, Path]:
    """The notebook with an entry recording two data files, both copied to a folder storage."""
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "a.csv").write_text("t\n14\n")
    (runs / "b.csv").write_text("t\n15\n")
    book.add({"title": "Extract B", "results": "r"}, author="J", topics=["kinetics"],
             data=[runs / "a.csv", runs / "b.csv"], no_code="timed by hand")
    share = tmp_path / "share"
    share.mkdir()
    folder = store.Folder(share)
    store.store(book, folder)
    return book, folder, runs


class TestRestore:
    """Sealed data files come back from storage, checked against their fingerprints."""

    def test_a_missing_file_is_restored(self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A deleted file is written back, byte for byte, and the notebook verifies."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        done = store.restore(book, folder, ["M-0004"])
        assert (runs / "a.csv").read_text() == "t\n14\n" and done["restored"] == 1
        assert book.verify() == []

    def test_an_intact_file_is_left_alone(self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Files that still match their seal are not rewritten."""
        book, folder, _ = stored
        done = store.restore(book, folder, ["M-0004"])
        assert done == {"restored": 0, "intact": 2, "moved_aside": 0}

    def test_a_changed_file_is_refused_without_a_folder_for_it(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A file someone edited is never overwritten silently."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        with pytest.raises(journal.JournalError, match="--aside"):
            store.restore(book, folder, ["M-0004"])
        assert (runs / "a.csv").read_text() == "edited\n"

    def test_a_changed_file_is_moved_aside_then_restored(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """With --aside, the edited version is kept under its own name and the original comes back."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = tmp_path / "current"
        done = store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").read_text() == "edited\n" and (runs / "a.csv").read_text() == "t\n14\n"
        assert done["moved_aside"] == 1 and book.verify() == []

    def test_an_aside_that_would_overwrite_is_refused(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """Moving a changed file aside never overwrites something already there."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = tmp_path / "current"
        aside.mkdir()
        (aside / "a.csv").write_text("older edit\n")
        with pytest.raises(journal.JournalError, match="already"):
            store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").read_text() == "older edit\n"

    def test_a_damaged_copy_in_storage_is_refused(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A stored copy that no longer matches its fingerprint is never written out."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        sha = hashlib.sha256(b"t\n14\n").hexdigest()
        (folder.path / "sha256" / sha).write_text("tampered\n")
        with pytest.raises(journal.JournalError, match="does not match"):
            store.restore(book, folder, ["M-0004"])
        assert not (runs / "a.csv").exists()

    def test_a_copy_missing_from_storage_is_named(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A file the storage lacks cannot be restored, and the refusal says which."""
        book, folder, runs = stored
        (runs / "b.csv").unlink()
        sha = hashlib.sha256(b"t\n15\n").hexdigest()
        (folder.path / "sha256" / sha).unlink()
        with pytest.raises(journal.JournalError, match=r"b\.csv"):
            store.restore(book, folder, ["M-0004"])

    def test_an_unknown_entry_is_refused(self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Only entries in the notebook can be restored."""
        book, folder, _ = stored
        with pytest.raises(journal.JournalError, match="M-0099"):
            store.restore(book, folder, ["M-0099"])

    def test_all_restores_every_entry(self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """With no entry named, every missing data file in the notebook is restored."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        (runs / "b.csv").unlink()
        assert store.restore(book, folder, None)["restored"] == 2

    def test_the_command_line(self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path,
                              capsys: pytest.CaptureFixture[str]) -> None:
        """``maria restore M-0004 --aside DIR`` with folder storage named in hosting.json."""
        book, folder, runs = stored
        (book.root / "hosting.json").write_text(json.dumps({"storage": {"type": "folder",
                                                                         "path": str(folder.path)}}))
        (runs / "a.csv").write_text("edited\n")
        assert cli.main(["--notebook", str(book.root), "restore", "M-0004"]) == 2
        assert "--aside" in capsys.readouterr().err
        assert cli.main(["--notebook", str(book.root), "restore", "M-0004",
                         "--aside", str(tmp_path / "current")]) == 0
        assert "restored 1" in capsys.readouterr().out and book.verify() == []
