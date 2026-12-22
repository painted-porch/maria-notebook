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
        run(book, ["s", "two extracts agree", "a", "", "k"])
        state = claims.current(book, "kinetics")["C1"]
        assert state["strength"] == "indicates" and state["reviewed_by"] == "Jane Doe"
        revision = [e for e in claims.events(book, "kinetics") if e["action"] == "revise"][-1]
        assert revision["why"] == "two extracts agree" and revision["author"] == "Jane Doe"

    def test_weaker_moves_one_step_down(self, book: journal.Notebook) -> None:
        """'Weaker' moves the strength one step down."""
        run(book, ["w", "one run only", "k", "k"])
        assert claims.current(book, "kinetics")["C1"]["strength"] == "consistent-with"

    def test_change_rewrites_the_text(self, book: journal.Notebook) -> None:
        """'Change' takes new wording and a reason, then records the review of the new version."""
        run(book, ["c", "Activity falls at 50 C in one extract.", "narrower", "a", "", "k"])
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
        assert done == {"restored": 0, "intact": 2, "moved_aside": 0, "kept_local": 0}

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


class TestReviewFromTheReview:
    """What the independent review of the review command found."""

    @pytest.mark.parametrize("word", ["skip", "sure", "stop", "yes"])
    def test_a_word_is_not_read_by_its_first_letter(self, book: journal.Notebook, word: str) -> None:
        """'skip' must not become 'stronger'; anything not a known answer is asked again."""
        run(book, [word, "k", "k"])
        assert claims.current(book, "kinetics")["C1"]["strength"] == "suggests"

    def test_full_words_are_understood(self, book: journal.Notebook) -> None:
        """'agree' and 'skip' work as well as 'a' and 'k'."""
        done, _ = run(book, ["agree", "", "skip"])
        assert done["agreed"] == 1 and done["skipped"] == 1

    def test_a_revised_claim_is_not_reviewed_until_the_person_says_so(self, book: journal.Notebook) -> None:
        """After 'stronger' the person is asked about the new version; skipping leaves it unreviewed."""
        run(book, ["s", "two extracts agree", "k", "k"])
        state = claims.current(book, "kinetics")["C1"]
        assert state["strength"] == "indicates" and state["reviewed_by"] is None

    def test_ctrl_c_stops_cleanly_and_keeps_the_answers_given(self, book: journal.Notebook) -> None:
        """An interrupt ends the session without a traceback."""
        answers = iter(["a", ""])

        def ask(prompt: str) -> str:
            try:
                return next(answers)
            except StopIteration:
                raise KeyboardInterrupt from None

        try:
            done = review.session(book, "kinetics", author="Jane Doe", ask=ask, say=lambda *a: None)
        except KeyboardInterrupt:
            pytest.fail("Ctrl-C escaped the review session")
        assert done["agreed"] == 1

    def test_a_record_that_does_not_verify_is_refused_before_asking(
            self, book: journal.Notebook) -> None:
        """Nobody is asked questions whose answers could not be recorded."""
        path = book.root / "entries.jsonl"
        path.write_text(path.read_text().replace("Boiled-extract control", "Boiled control"))
        script = Script(["a", ""])
        with pytest.raises(journal.JournalError, match="does not verify"):
            review.session(book, "kinetics", author="Jane Doe", ask=script.ask, say=script.say)
        assert script.asked == []


class TestRestoreFromTheReview:
    """What the independent review of restore found."""

    def test_a_blocked_folder_is_refused_before_anything_moves(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """If a file now sits where a folder must be, nothing is moved aside or written."""
        book, folder, runs = stored
        (runs / "sub").mkdir()
        (runs / "sub" / "c.csv").write_text("t\n16\n")
        (runs / "x.csv").write_text("t\n17\n")
        book.add({"title": "Extract C", "results": "r"}, author="J", topics=["kinetics"],
                 data=[runs / "x.csv", runs / "sub" / "c.csv"], no_code="timed by hand")
        store.store(book, folder)
        (runs / "x.csv").write_text("edited\n")
        (runs / "sub" / "c.csv").unlink()
        (runs / "sub").rmdir()
        (runs / "sub").write_text("a file where the folder was\n")
        with pytest.raises(journal.JournalError, match="sub"):
            store.restore(book, folder, ["M-0005"], aside=tmp_path / "aside")
        assert (runs / "x.csv").read_text() == "edited\n" and not (tmp_path / "aside").exists()

    def test_a_folder_at_a_recorded_path_is_refused(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A directory where a data file belongs is a refusal, not a crash."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        (runs / "a.csv").mkdir()
        with pytest.raises(journal.JournalError, match="folder"):
            store.restore(book, folder, ["M-0004"])

    def test_an_aside_that_is_a_file_is_refused(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """--aside must name a folder."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        not_a_folder = tmp_path / "aside"
        not_a_folder.write_text("x")
        with pytest.raises(journal.JournalError, match="not a folder"):
            store.restore(book, folder, ["M-0004"], aside=not_a_folder)
        assert (runs / "a.csv").read_text() == "edited\n"

    def test_a_broken_link_in_aside_is_not_overwritten(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """A dangling symbolic link counts as something already there."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = tmp_path / "aside"
        aside.mkdir()
        (aside / "a.csv").symlink_to(tmp_path / "nowhere")
        with pytest.raises(journal.JournalError, match="already"):
            store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").is_symlink()

    def test_files_kept_local_are_skipped_not_refused(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """A keep_local file is never in storage; restore skips it and restores the rest."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        done = store.restore(book, folder, None, keep_local=[runs / "b.csv"])
        assert done["restored"] == 1 and done["kept_local"] == 1 and (runs / "a.csv").exists()

    def test_a_restored_file_is_readable_by_others_as_usual(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Restored files get the usual permissions, not the temporary file's 0600."""
        import os
        import stat

        book, folder, runs = stored
        (runs / "a.csv").unlink()
        store.restore(book, folder, ["M-0004"])
        mask = os.umask(0)
        os.umask(mask)
        assert stat.S_IMODE((runs / "a.csv").stat().st_mode) == 0o666 & ~mask

    def test_restore_refuses_a_notebook_broken_in_other_ways(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path,
            capsys: pytest.CaptureFixture[str]) -> None:
        """Only changed or missing data files are restore's to fix; any other problem stops it."""
        book, folder, _ = stored
        (book.root / "hosting.json").write_text(json.dumps({"storage": {"type": "folder",
                                                                         "path": str(folder.path)}}))
        picture = tmp_path / "raw data file.png"
        picture.write_bytes(b"png")
        fig = book.add({"title": "A figure", "results": "r"}, author="J", topics=["kinetics"],
                       figures=[(picture, "caption")])
        (book.root / fig["figures"][0]["file"]).write_bytes(b"tampered")
        assert any("figure changed" in p and "data file" in p for p in book.verify())
        assert cli.main(["--notebook", str(book.root), "restore", "M-0004"]) == 1


class TestRestoreFromCodex:
    """What Codex found in restore."""

    def test_an_aside_that_overlaps_a_restore_target_is_refused(
            self, book: journal.Notebook, tmp_path: Path) -> None:
        """A changed file moved aside must never land where a restored file is then written."""
        live, kept = tmp_path / "live", tmp_path / "kept"
        live.mkdir()
        kept.mkdir()
        (live / "result.csv").write_text("live\n")
        (kept / "result.csv").write_text("kept\n")
        book.add({"title": "Two results", "results": "r"}, author="J", topics=["kinetics"],
                 data=[live / "result.csv", kept / "result.csv"], no_code="by hand")
        share = tmp_path / "share"
        share.mkdir()
        folder = store.Folder(share)
        store.store(book, folder)
        (live / "result.csv").write_text("edited, must survive\n")
        (kept / "result.csv").unlink()
        with pytest.raises(journal.JournalError, match="also being restored"):
            store.restore(book, folder, ["M-0004"], aside=kept)
        assert (live / "result.csv").read_text() == "edited, must survive\n"

    def test_a_failed_fetch_leaves_no_partial_files(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Copies are staged next to their destinations; a refusal removes every staged copy."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        (runs / "b.csv").unlink()
        (folder.path / "sha256" / hashlib.sha256(b"t\n15\n").hexdigest()).unlink()
        with pytest.raises(journal.JournalError):
            store.restore(book, folder, ["M-0004"])
        assert sorted(p.name for p in runs.iterdir()) == []

    def test_moving_aside_works_across_drives(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path,
            monkeypatch: pytest.MonkeyPatch) -> None:
        """When a plain rename cannot cross drives, the changed file is copied over and kept."""
        import errno
        import os

        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = tmp_path / "other-drive"
        real_rename, real_replace, real_link = os.rename, os.replace, os.link

        def cross(real):  # type: ignore[no-untyped-def]
            def move(src: str, dst: str, **kw: object) -> None:
                if str(dst).startswith(str(aside)) and not str(src).startswith(str(aside)):
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                real(src, dst, **kw)
            return move

        monkeypatch.setattr(os, "rename", cross(real_rename))
        monkeypatch.setattr(os, "replace", cross(real_replace))
        monkeypatch.setattr(os, "link", cross(real_link))
        done = store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").read_text() == "edited\n" and (runs / "a.csv").read_text() == "t\n14\n"
        assert done["moved_aside"] == 1


class TestFinalReview:
    """The last independent review: checks that match the writes, and no false success."""

    def test_a_missing_data_file_is_refused_before_asking(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Review checks the record exactly as every write will, before the first question."""
        book, _, runs = stored
        (runs / "a.csv").unlink()
        script = Script(["a", ""])
        with pytest.raises(journal.JournalError, match="data file missing"):
            review.session(book, "kinetics", author="Jane Doe", ask=script.ask, say=script.say)
        assert script.asked == []

    @pytest.mark.parametrize("damage", ["changed", "missing"])
    def test_restore_fails_when_a_kept_local_file_still_breaks_the_record(
            self, stored: tuple[journal.Notebook, store.Folder, Path], damage: str,
            capsys: pytest.CaptureFixture[str]) -> None:
        """A local-only file storage cannot restore leaves the record broken, so restore exits 1."""
        book, folder, runs = stored
        (book.root / "hosting.json").write_text(json.dumps(
            {"storage": {"type": "folder", "path": str(folder.path)}, "keep_local": [str(runs / "b.csv")]}))
        if damage == "changed":
            (runs / "b.csv").write_text("edited\n")
        else:
            (runs / "b.csv").unlink()
        assert cli.main(["--notebook", str(book.root), "restore", "M-0004"]) == 1
        out = capsys.readouterr()
        assert "b.csv" in out.out + out.err and "still does not verify" in out.err


class TestStagingLeavesNothing:
    """A refused or interrupted restore leaves no temporary files and no new folders."""

    @pytest.fixture
    def deep(self, book: journal.Notebook, tmp_path: Path) -> tuple[journal.Notebook, store.Folder, Path]:
        """An entry with a file in a nested folder and two beside it, all stored."""
        runs = tmp_path / "runs"
        (runs / "deep" / "new").mkdir(parents=True)
        for name, text in (("deep/new/x.csv", "x\n"), ("y.csv", "y\n"), ("z.csv", "z\n")):
            (runs / name).write_text(text)
        book.add({"title": "Nested", "results": "r"}, author="J", topics=["kinetics"],
                 data=[runs / "deep" / "new" / "x.csv", runs / "y.csv", runs / "z.csv"], no_code="h")
        share = tmp_path / "share"
        share.mkdir()
        folder = store.Folder(share)
        store.store(book, folder)
        return book, folder, runs

    def leftovers(self, runs: Path) -> list[str]:
        return sorted(str(p.relative_to(runs)) for p in runs.rglob("*") if p.name.startswith(".partial-"))

    def test_a_refusal_removes_the_folders_staging_created(
            self, deep: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Folders made for a staged copy are removed again when a later copy is refused."""
        book, folder, runs = deep
        (runs / "deep" / "new" / "x.csv").unlink()
        (runs / "deep" / "new").rmdir()
        (runs / "deep").rmdir()
        (runs / "y.csv").unlink()
        (folder.path / "sha256" / hashlib.sha256(b"y\n").hexdigest()).unlink()
        with pytest.raises(journal.JournalError):
            store.restore(book, folder, ["M-0004"])
        assert not (runs / "deep").exists() and self.leftovers(runs) == []

    def test_a_write_error_while_staging_is_a_refusal_and_leaves_nothing(
            self, deep: tuple[journal.Notebook, store.Folder, Path],
            monkeypatch: pytest.MonkeyPatch) -> None:
        """If writing a staged copy fails (a full disk), the refusal cleans up every staged copy."""
        import os

        book, folder, runs = deep
        (runs / "y.csv").unlink()
        (runs / "z.csv").unlink()
        real = os.chmod
        calls = []

        def chmod(path: str, mode: int) -> None:
            calls.append(path)
            if len(calls) == 2:
                raise OSError(28, "No space left on device")
            real(path, mode)

        monkeypatch.setattr(os, "chmod", chmod)
        with pytest.raises(journal.JournalError, match="No space left"):
            store.restore(book, folder, ["M-0004"])
        assert self.leftovers(runs) == [] and not (runs / "y.csv").exists()

    def test_an_interrupt_while_replacing_cleans_up_the_staged_copies(
            self, deep: tuple[journal.Notebook, store.Folder, Path],
            monkeypatch: pytest.MonkeyPatch) -> None:
        """Ctrl-C in the last step leaves no temporary files behind."""
        import os

        book, folder, runs = deep
        (runs / "y.csv").unlink()
        (runs / "z.csv").unlink()

        def interrupt(src: str, dst: str, **_: object) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(os, "link", interrupt)
        with pytest.raises(KeyboardInterrupt):
            store.restore(book, folder, ["M-0004"])
        assert self.leftovers(runs) == []

    def test_an_aside_folder_at_a_path_being_restored_is_refused(
            self, deep: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """--aside must not be, or lie inside, a path a file is restored to."""
        book, folder, runs = deep
        (runs / "y.csv").unlink()
        (runs / "z.csv").write_text("edited\n")
        with pytest.raises(journal.JournalError, match="being restored"):
            store.restore(book, folder, ["M-0004"], aside=runs / "y.csv")
        assert not (runs / "y.csv").exists() and (runs / "z.csv").read_text() == "edited\n"


class Meddler(Script):
    """A script during which another writer changes C1 just before a given prompt returns."""

    def __init__(self, answers: list[str], book: journal.Notebook, at: str, change) -> None:
        super().__init__(answers)
        self.book, self.at, self.change, self.done = book, at, change, False

    def ask(self, prompt: str) -> str:
        answer = super().ask(prompt)
        if not self.done and prompt.startswith(self.at):
            self.done = True
            self.change(self.book)
        return answer


def meddle(book: journal.Notebook, answers: list[str], at: str, change) -> tuple[dict[str, int], Script]:
    script = Meddler(answers, book, at, change)
    done = review.session(book, "kinetics", author="Jane Doe", ask=script.ask, say=script.say)
    return done, script


def reword(book: journal.Notebook) -> None:
    claims.revise(book, "kinetics", "C1", author="Other", why="meanwhile", text="Opposite claim.")


class TestAnswersMatchWhatWasShown:
    """An answer is recorded only for the claim as the person saw it (from Codex on 3e61add)."""

    def test_agreeing_to_a_claim_changed_meanwhile_is_not_recorded(self, book: journal.Notebook) -> None:
        """If C1 is reworded while the note is typed, the agreement is not put on the new words."""
        meddle(book, ["a", "fine", "k", "k"], "Note", reword)
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] is None

    def test_the_changed_claim_is_shown_and_asked_again(self, book: journal.Notebook) -> None:
        """The person is told it changed, sees the new words, and can agree to those."""
        _, script = meddle(book, ["a", "fine", "a", "ok", "k"], "Note", reword)
        state = claims.current(book, "kinetics")["C1"]
        assert "Opposite claim." in "\n".join(script.said) and "changed" in "\n".join(script.said)
        assert state["reviewed_by"] == "Jane Doe" and state["text"] == "Opposite claim."

    def test_a_revision_is_refused_if_the_claim_changed_meanwhile(self, book: journal.Notebook) -> None:
        """Weakening a claim someone else just reworded does not weaken the new words unseen."""
        meddle(book, ["w", "too strong", "k", "k"], "Why", reword)
        state = claims.current(book, "kinetics")["C1"]
        assert state["text"] == "Opposite claim." and state["strength"] == "suggests"

    def test_new_wording_is_refused_if_the_claim_changed_meanwhile(self, book: journal.Notebook) -> None:
        """A rewording typed against the old words does not overwrite another writer's change."""
        meddle(book, ["c", "My wording.", "better", "k", "k"], "Why", reword)
        assert claims.current(book, "kinetics")["C1"]["text"] == "Opposite claim."

    def test_a_retirement_is_refused_if_the_claim_changed_meanwhile(self, book: journal.Notebook) -> None:
        """Retiring is for the claim as shown; a reworded claim is shown again instead."""
        meddle(book, ["r", "wrong", "k", "k"], "Why does", reword)
        assert claims.current(book, "kinetics")["C1"]["status"] == "adopted"

    def test_a_claim_retired_meanwhile_is_passed_over(self, book: journal.Notebook) -> None:
        """If another writer retires C1 mid-answer, the session says so and moves to C2."""
        def gone(nb: journal.Notebook) -> None:
            claims.retire(nb, "kinetics", "C1", author="Other", why="superseded")
        done, script = meddle(book, ["a", "fine", "a", ""], "Note", gone)
        assert "retired" in "\n".join(script.said) and done["agreed"] == 1
        assert claims.current(book, "kinetics")["C2"]["reviewed_by"] == "Jane Doe"

    def test_the_write_functions_check_the_version_seen(self, book: journal.Notebook) -> None:
        """claims.review with an out-of-date version refuses under the lock."""
        shown = claims.version(claims.current(book, "kinetics")["C1"])
        reword(book)
        with pytest.raises(claims.ClaimChanged):
            claims.review(book, "kinetics", "C1", author="Jane Doe", shown=shown)


class TestWhatWasShownIsOneSnapshot:
    """The version an answer is checked against is read once, with the evidence shown
    (from Codex and the independent review on 006f72f)."""

    def test_a_revision_just_after_the_claim_is_drawn_is_caught(self, book: journal.Notebook) -> None:
        """If C1 is revised after its lines were built but before the answer, agreement is refused."""
        script = Script(["a", "", "k", "k"])
        said = script.say

        def say(text: str = "") -> None:
            said(text)
            if text == "  Activity falls at 50 C." and not getattr(say, "done", False):
                say.done = True  # type: ignore[attr-defined]
                reword(book)

        review.session(book, "kinetics", author="Jane Doe", ask=script.ask, say=say)
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] is None

    def test_a_new_entry_on_the_topic_while_answering_is_shown_first(
            self, book: journal.Notebook) -> None:
        """Agreeing is refused if new evidence arrived unseen; the claim is shown again with it."""
        def newer(nb: journal.Notebook) -> None:
            nb.add({"title": "Extract C contradicts", "results": "r"}, author="J", topics=["kinetics"])
        _, script = meddle(book, ["a", "fine", "k", "k"], "Note", newer)
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] is None
        assert "newer on the topic: M-0004" in "\n".join(script.said)

    def test_after_seeing_the_new_entry_the_agreement_is_recorded(self, book: journal.Notebook) -> None:
        """Once the person has been shown the new entry, agreeing records the review."""
        def newer(nb: journal.Notebook) -> None:
            nb.add({"title": "Extract C", "results": "r"}, author="J", topics=["kinetics"])
        meddle(book, ["a", "fine", "a", "still holds", "k"], "Note", newer)
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] == "Jane Doe"
        assert "C1" not in claims.stale(book, "kinetics")

    def test_an_entry_on_another_topic_does_not_interrupt(self, book: journal.Notebook) -> None:
        """New work elsewhere in the notebook is not evidence for this topic."""
        def elsewhere(nb: journal.Notebook) -> None:
            nb.add({"title": "Unrelated", "results": "r"}, author="J", new_topics=["optics"])
        done, _ = meddle(book, ["a", "fine", "k"], "Note", elsewhere)
        assert done["agreed"] == 1


class TestRestoreDoesNotOverwriteNewWork:
    """A file that appears while stored copies are fetched is never overwritten (from Codex)."""

    def test_a_file_created_during_the_fetch_is_kept(
            self, stored: tuple[journal.Notebook, store.Folder, Path]) -> None:
        """Restore refuses, the new file is untouched, and nothing is left behind."""
        book, folder, runs = stored
        (runs / "a.csv").unlink()
        real = folder.get

        def get(name: str) -> bytes | None:
            (runs / "a.csv").write_text("new result\n")
            return real(name)

        folder.get = get  # type: ignore[method-assign]
        with pytest.raises(journal.JournalError, match="appeared"):
            store.restore(book, folder, ["M-0004"])
        assert (runs / "a.csv").read_text() == "new result\n"
        assert not list(runs.glob(".partial-*"))

    def test_placing_a_copy_never_replaces_an_existing_file(self, tmp_path: Path) -> None:
        """The final step refuses if a file stands at the destination, even at the last moment."""
        temp, dest = tmp_path / "t", tmp_path / "d"
        temp.write_text("restored")
        dest.write_text("someone else's")
        with pytest.raises(FileExistsError):
            store._place(temp, dest)
        assert dest.read_text() == "someone else's"

    def test_placing_works_where_hard_links_are_not_allowed(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """On a drive without hard links the copy is still put in place."""
        temp, dest = tmp_path / "t", tmp_path / "d"
        temp.write_text("restored")

        def no_links(*_: object, **__: object) -> None:
            raise PermissionError("links not allowed")

        monkeypatch.setattr(store.os, "link", no_links)
        store._place(temp, dest)
        assert dest.read_text() == "restored" and not temp.exists()

    def test_the_fallback_never_replaces_an_existing_file_either(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without hard links, a file standing at the destination is still kept."""
        temp, dest = tmp_path / "t", tmp_path / "d"
        temp.write_text("restored")
        dest.write_text("someone else's")

        def no_links(*_: object, **__: object) -> None:
            raise PermissionError("links not allowed")

        monkeypatch.setattr(store.os, "link", no_links)
        with pytest.raises(FileExistsError):
            store._place(temp, dest)
        assert dest.read_text() == "someone else's"


class TestTheTokenComesFromTheSameReading:
    """The version checked is the one drawn, even if a change lands right after the reading."""

    def test_a_change_just_after_the_reading_is_caught(
            self, book: journal.Notebook, monkeypatch: pytest.MonkeyPatch) -> None:
        """A revision between reading the claim and drawing it does not slip into the token."""
        real = claims.view
        calls = []

        def view(nb: journal.Notebook, topic: str):  # type: ignore[no-untyped-def]
            got = real(nb, topic)
            if not calls:
                calls.append(1)
                reword(nb)
            return got

        monkeypatch.setattr(claims, "view", view)
        run(book, ["a", "", "k", "k"])
        assert claims.current(book, "kinetics")["C1"]["reviewed_by"] is None


class TestMovingAsideNeverOverwrites:
    """A file that appears in the --aside folder during the fetch is kept (from Codex on 5cbedfc)."""

    def test_an_aside_file_created_during_the_fetch_is_kept(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path) -> None:
        """Restore refuses; the new aside file and the changed file both stay as they are."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = tmp_path / "kept"
        aside.mkdir()
        real = folder.get

        def get(name: str) -> bytes | None:
            (aside / "a.csv").write_text("someone else's\n")
            return real(name)

        folder.get = get  # type: ignore[method-assign]
        with pytest.raises(journal.JournalError, match="appeared"):
            store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").read_text() == "someone else's\n"
        assert (runs / "a.csv").read_text() == "edited\n"

    def test_moving_aside_refuses_a_file_standing_at_the_target(self, tmp_path: Path) -> None:
        """The move itself never replaces a file, even one created at the last moment."""
        source, target = tmp_path / "s", tmp_path / "t"
        source.write_text("edited")
        target.write_text("someone else's")
        with pytest.raises(FileExistsError):
            store._move_aside(source, target)
        assert target.read_text() == "someone else's" and source.read_text() == "edited"

    def test_moving_aside_across_drives_refuses_a_file_at_the_target(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Across drives the copy is also put in place without replacing anything."""
        import errno

        source, target = tmp_path / "s", tmp_path / "aside" / "t"
        target.parent.mkdir()
        source.write_text("edited")
        target.write_text("someone else's")
        real_link = store.os.link

        def link(src: str, dst: str, **kw: object) -> None:
            if Path(src).parent != Path(dst).parent:
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            real_link(src, dst, **kw)

        monkeypatch.setattr(store.os, "link", link)
        with pytest.raises(FileExistsError):
            store._move_aside(source, target)
        assert target.read_text() == "someone else's" and source.read_text() == "edited"
        assert not list(target.parent.glob(".partial-*"))

    def test_an_aside_file_created_after_the_last_check_is_kept(
            self, stored: tuple[journal.Notebook, store.Folder, Path], tmp_path: Path,
            monkeypatch: pytest.MonkeyPatch) -> None:
        """A file written into --aside after the re-check, just before the move, is not replaced."""
        book, folder, runs = stored
        (runs / "a.csv").write_text("edited\n")
        aside = (tmp_path / "kept").resolve()
        aside.mkdir()
        real_get, real_lexists = folder.get, store.os.path.lexists
        fetched = []

        def get(name: str) -> bytes | None:
            fetched.append(name)
            return real_get(name)

        def lexists(path: object) -> bool:
            # After the fetch, the move checks the aside folder exists just before moving into it.
            if fetched and Path(str(path)) == aside and not (aside / "a.csv").exists():
                (aside / "a.csv").write_text("someone else's\n")
            return real_lexists(path)

        folder.get = get  # type: ignore[method-assign]
        monkeypatch.setattr(store.os.path, "lexists", lexists)
        with pytest.raises(journal.JournalError, match="stopped part way"):
            store.restore(book, folder, ["M-0004"], aside=aside)
        assert (aside / "a.csv").read_text() == "someone else's\n"
        assert (runs / "a.csv").read_text() == "edited\n"

    def test_a_symlink_is_moved_aside_across_drives(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A changed file that is a symbolic link is moved aside as a link, across drives too."""
        import errno

        elsewhere = tmp_path / "elsewhere.csv"
        elsewhere.write_text("linked\n")
        source, target = tmp_path / "s", tmp_path / "aside" / "t"
        target.parent.mkdir()
        source.symlink_to(elsewhere)
        real_link = store.os.link

        def link(src: str, dst: str, **kw: object) -> None:
            if Path(src).parent != Path(dst).parent:
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            real_link(src, dst, **kw)

        monkeypatch.setattr(store.os, "link", link)
        store._move_aside(source, target)
        assert target.is_symlink() and Path(store.os.readlink(target)) == elsewhere
        assert not store.os.path.lexists(source) and elsewhere.read_text() == "linked\n"
        assert not list(target.parent.glob(".partial-*"))


class TestRestoreReadsFilesInPieces:
    """Checking a file on disk never loads it whole (from Codex on cd41798)."""

    def test_an_intact_file_is_checked_without_reading_it_whole(
            self, stored: tuple[journal.Notebook, store.Folder, Path],
            monkeypatch: pytest.MonkeyPatch) -> None:
        """A file too big for memory is still found intact."""
        book, folder, _ = stored

        def too_big(self: Path) -> bytes:
            raise MemoryError

        monkeypatch.setattr(Path, "read_bytes", too_big)
        assert store.restore(book, folder, ["M-0004"])["intact"] == 2
