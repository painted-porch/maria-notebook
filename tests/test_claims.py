"""
Unit tests for claims: what a notebook's topic now means, kept as an append-only, hash-chained log.

A claim states something the entries on a topic support, with a strength from the notebook's
ladder and the entries for and against it. The agent drafts and adopts claims; a person
reviews them. Background facts come from outside sources and carry a citation instead.
"""

import json
import subprocess
from pathlib import Path

import pytest

from maria import claims, cli, journal, publish

pytestmark = pytest.mark.unit


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with three entries on the topic kinetics and one on imaging."""
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    nb.add({"title": "Plan", "objective": "o"}, author="J", kind="plan", new_topics=["kinetics"])
    nb.add({"title": "Run at 25 C", "results": "r"}, author="J", topics=["kinetics"])
    nb.add({"title": "Run at 50 C", "results": "r"}, author="J", topics=["kinetics"])
    nb.add({"title": "Scope", "observations": "o"}, author="J", new_topics=["imaging"])
    return nb


def log(book: journal.Notebook, topic: str = "kinetics") -> list[dict[str, object]]:
    """The claims log as written."""
    return [json.loads(line) for line in (book.root / "claims" / f"{topic}.jsonl").read_text().splitlines()]


class TestAdd:
    """A claim is added with its strength and evidence, and gets the next ID on its topic."""

    def test_a_claim_is_written_with_the_next_id(self, book: journal.Notebook) -> None:
        """The first claim on a topic is C1; it starts as a draft."""
        made = claims.add(book, "kinetics", "Activity falls above 40 C.", strength="suggests",
                          supporting=["M-0002", "M-0003"], author="Agent")
        assert made["claim"] == "C1"
        state = claims.current(book, "kinetics")["C1"]
        assert state["status"] == "draft" and state["for"] == ["M-0002", "M-0003"]

    def test_ids_count_per_topic(self, book: journal.Notebook) -> None:
        """Each topic numbers its own claims."""
        claims.add(book, "kinetics", "a", strength="suggests", supporting=["M-0002"], author="A")
        claims.add(book, "kinetics", "b", strength="suggests", supporting=["M-0003"], author="A")
        made = claims.add(book, "imaging", "c", strength="may", supporting=["M-0004"], author="A")
        assert made["claim"] == "C1" and set(claims.current(book, "kinetics")) == {"C1", "C2"}

    def test_story_fields_are_optional_and_kept(self, book: journal.Notebook) -> None:
        """Role, the doubt it answers, and the wording it allows are stored when given."""
        claims.add(book, "kinetics", "a", strength="indicates", supporting=["M-0003"], author="A",
                   role="control", doubt="Is it just the heat?", wording="falls above 40 C")
        state = claims.current(book, "kinetics")["C1"]
        assert (state["role"], state["doubt"], state["wording"]) == (
            "control", "Is it just the heat?", "falls above 40 C")

    @pytest.mark.parametrize("kwargs, match", [
        ({"strength": "proves"}, "strength"),
        ({"role": "villain"}, "role"),
        ({"supporting": []}, "evidence"),
        ({"supporting": ["M-0099"]}, "M-0099"),
        ({"supporting": ["M-0004"]}, "kinetics"),
        ({"text": "  "}, "text"),
    ])
    def test_bad_claims_are_refused(self, book: journal.Notebook, kwargs: dict[str, object],
                                    match: str) -> None:
        """An unknown strength or role, no evidence, a missing entry, or an entry off the topic."""
        args: dict[str, object] = {"text": "a", "strength": "suggests", "supporting": ["M-0002"]}
        args.update(kwargs)
        with pytest.raises(journal.JournalError, match=match):
            claims.add(book, "kinetics", author="A", **args)  # type: ignore[arg-type]
        assert not (book.root / "claims" / "kinetics.jsonl").exists()

    def test_an_unknown_topic_is_refused(self, book: journal.Notebook) -> None:
        """Claims belong to a topic the notebook has."""
        with pytest.raises(journal.JournalError, match="no such topic"):
            claims.add(book, "enzymes", "a", strength="may", supporting=["M-0002"], author="A")

    def test_an_entry_labelled_onto_the_topic_counts(self, book: journal.Notebook) -> None:
        """A label entry gives an older entry the topic, and then it can be cited."""
        book.label("kinetics", ["M-0004"], author="J")
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0004"], author="A")
        assert claims.current(book, "kinetics")["C1"]["for"] == ["M-0004"]

    def test_evidence_against_is_kept(self, book: journal.Notebook) -> None:
        """Entries against a claim are listed beside the ones for it."""
        claims.add(book, "kinetics", "a", strength="consistent-with", supporting=["M-0002"],
                   against=["M-0003"], author="A")
        assert claims.current(book, "kinetics")["C1"]["against"] == ["M-0003"]


class TestBackground:
    """A background fact comes from outside the notebook and carries its citation."""

    def test_a_background_fact_has_its_own_ids_and_source(self, book: journal.Notebook) -> None:
        """B1, with the citation, and no strength or entries needed."""
        made = claims.add_background(book, "kinetics", "Catalase splits hydrogen peroxide.",
                                     source="Any biochemistry textbook, ch. 6", author="A")
        assert made["claim"] == "B1"
        assert claims.current(book, "kinetics")["B1"]["source"] == "Any biochemistry textbook, ch. 6"

    def test_a_background_fact_needs_a_source(self, book: journal.Notebook) -> None:
        """Without a citation there is nothing to check it against."""
        with pytest.raises(journal.JournalError, match="source"):
            claims.add_background(book, "kinetics", "a", source=" ", author="A")


class TestLifecycle:
    """Draft, adopted by the agent, reviewed by a person; revised or retired with a reason."""

    @pytest.fixture
    def drafted(self, book: journal.Notebook) -> journal.Notebook:
        claims.add(book, "kinetics", "Activity falls above 40 C.", strength="suggests",
                   supporting=["M-0002"], author="Agent")
        return book

    def test_adopt_then_review(self, drafted: journal.Notebook) -> None:
        """The agent adopts; the person reviews; the state says both."""
        claims.adopt(drafted, "kinetics", "C1", author="Agent")
        claims.review(drafted, "kinetics", "C1", author="Jane Doe", note="agreed")
        state = claims.current(drafted, "kinetics")["C1"]
        assert state["status"] == "adopted" and state["reviewed_by"] == "Jane Doe"

    def test_review_needs_an_adopted_claim(self, drafted: journal.Notebook) -> None:
        """A draft is not ready for review."""
        with pytest.raises(journal.JournalError, match="adopted"):
            claims.review(drafted, "kinetics", "C1", author="Jane Doe")

    def test_a_revision_needs_a_reason_and_clears_the_review(self, drafted: journal.Notebook) -> None:
        """Changing a reviewed claim sends it back for review, and the old wording stays in the log."""
        claims.adopt(drafted, "kinetics", "C1", author="Agent")
        claims.review(drafted, "kinetics", "C1", author="Jane Doe")
        with pytest.raises(journal.JournalError, match="reason"):
            claims.revise(drafted, "kinetics", "C1", author="Agent", why=" ", strength="indicates")
        claims.revise(drafted, "kinetics", "C1", author="Agent", why="second run agrees",
                      strength="indicates", supporting=["M-0002", "M-0003"])
        state = claims.current(drafted, "kinetics")["C1"]
        assert state["strength"] == "indicates" and state["reviewed_by"] is None
        assert [e["action"] for e in log(drafted)] == ["add", "adopt", "review", "revise"]

    def test_a_revision_must_change_something(self, drafted: journal.Notebook) -> None:
        """A revision with nothing new is refused."""
        with pytest.raises(journal.JournalError, match="nothing"):
            claims.revise(drafted, "kinetics", "C1", author="Agent", why="no reason")

    def test_retire_needs_a_reason_and_is_final(self, drafted: journal.Notebook) -> None:
        """A retired claim keeps its reason and can no longer change."""
        claims.retire(drafted, "kinetics", "C1", author="Agent", why="overstated; see M-0003")
        state = claims.current(drafted, "kinetics")["C1"]
        assert state["status"] == "retired" and state["retired_why"] == "overstated; see M-0003"
        with pytest.raises(journal.JournalError, match="retired"):
            claims.adopt(drafted, "kinetics", "C1", author="Agent")

    def test_an_unknown_claim_is_refused(self, drafted: journal.Notebook) -> None:
        """Commands name a claim the topic has."""
        with pytest.raises(journal.JournalError, match="C9"):
            claims.adopt(drafted, "kinetics", "C9", author="Agent")


class TestStale:
    """A claim is stale when the topic has moved on since it was last written or reviewed."""

    def test_a_newer_entry_on_the_topic_makes_a_claim_stale(self, book: journal.Notebook) -> None:
        """An entry on the topic added after the claim is listed against it."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        assert claims.stale(book, "kinetics") == {}
        book.add({"title": "Run at 45 C", "results": "r"}, author="J", topics=["kinetics"])
        assert claims.stale(book, "kinetics") == {"C1": ["M-0005"]}

    def test_a_correction_to_cited_evidence_makes_a_claim_stale(self, book: journal.Notebook) -> None:
        """Correcting an entry a claim rests on calls the claim into question, even off the topic."""
        book.add({"title": "Run at 60 C", "results": "12 of 10 rose"}, author="J", topics=["imaging"])
        book.label("kinetics", ["M-0005"], author="J")
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0005"], author="A")
        book.label("kinetics", ["M-0005"], author="J", remove=True)
        fix = book.correct("M-0005", "results", "12 of 10", "10 of 10", "typo", author="J")
        assert "kinetics" not in fix["topics"]
        assert fix["id"] in claims.stale(book, "kinetics")["C1"]

    def test_reviewing_clears_staleness(self, book: journal.Notebook) -> None:
        """Once a person has looked again, the claim is current."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        book.add({"title": "Run at 45 C", "results": "r"}, author="J", topics=["kinetics"])
        claims.adopt(book, "kinetics", "C1", author="A")
        claims.review(book, "kinetics", "C1", author="Jane Doe")
        assert claims.stale(book, "kinetics") == {}


class TestIntegrity:
    """The claims log is chained like the notebook, checked by verify, and pushed by publish."""

    def test_an_edited_claims_log_fails_verification(self, book: journal.Notebook) -> None:
        """Changing a word in the log breaks its chain."""
        claims.add(book, "kinetics", "Activity falls.", strength="may", supporting=["M-0002"], author="A")
        path = book.root / "claims" / "kinetics.jsonl"
        path.write_text(path.read_text().replace("Activity falls.", "Activity collapses."))
        assert any("claims/kinetics.jsonl" in p for p in book.verify())

    def test_a_removed_line_fails_verification(self, book: journal.Notebook) -> None:
        """Dropping an event breaks the numbering and the chain."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        claims.adopt(book, "kinetics", "C1", author="A")
        path = book.root / "claims" / "kinetics.jsonl"
        path.write_text(path.read_text().splitlines()[1] + "\n")
        assert any("claims/kinetics.jsonl" in p for p in book.verify())

    def test_a_renumbered_line_with_a_fresh_hash_fails_verification(self, book: journal.Notebook) -> None:
        """A line whose number was changed and hash recomputed is caught by its numbering."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        path = book.root / "claims" / "kinetics.jsonl"
        line = json.loads(path.read_text())
        line["seq"] = 2
        line["hash"] = journal.entry_hash(line)
        path.write_text(json.dumps(line) + "\n")
        assert any("numbering" in p for p in book.verify())

    def test_nothing_is_added_to_a_broken_log(self, book: journal.Notebook) -> None:
        """Maria refuses to write on top of a log that does not verify."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        path = book.root / "claims" / "kinetics.jsonl"
        path.write_text(path.read_text().replace('"a"', '"b"'))
        with pytest.raises(journal.JournalError, match="does not verify"):
            claims.adopt(book, "kinetics", "C1", author="A")

    def test_publish_pushes_the_claims_and_refuses_a_rewritten_one(self, book: journal.Notebook,
                                                                     tmp_path: Path) -> None:
        """Claims are part of the record: pushed, and append-only once pushed."""
        remote = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
        for args in (["init", "--quiet", "-b", "main"], ["config", "user.name", "T"],
                     ["config", "user.email", "t@example.invalid"], ["remote", "add", "origin", str(remote)]):
            subprocess.run(["git", "-C", str(book.root), *args], check=True)
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        publish.publish(book)
        pushed = subprocess.run(["git", "-C", str(remote), "show", "main:claims/kinetics.jsonl"],
                                capture_output=True, text=True, check=True).stdout
        assert '"C1"' in pushed
        path = book.root / "claims" / "kinetics.jsonl"
        first = json.loads(path.read_text())
        first["text"] = "b"
        first["hash"] = journal.entry_hash(first)
        path.write_text(json.dumps(first) + "\n")
        with pytest.raises(journal.JournalError, match=r"claims/kinetics\.jsonl"):
            publish.publish(book)


class TestCommandLine:
    """``maria claim ...`` and ``maria claims``."""

    def run(self, book: journal.Notebook, *args: str) -> int:
        return cli.main(["--notebook", str(book.root), *args])

    def test_the_whole_lifecycle_from_the_command_line(self, book: journal.Notebook,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
        """Add, adopt, review, list; then revise and see the review cleared."""
        assert self.run(book, "claim", "add", "kinetics", "Activity falls above 40 C.",
                        "--strength", "suggests", "--for", "M-0002", "M-0003",
                        "--role", "result", "--author", "Agent") == 0
        assert self.run(book, "claim", "adopt", "kinetics", "C1", "--author", "Agent") == 0
        assert self.run(book, "claim", "review", "kinetics", "C1", "--note", "agreed") == 0
        capsys.readouterr()
        assert self.run(book, "claims", "kinetics") == 0
        out = capsys.readouterr().out
        assert "C1" in out and "reviewed by Jane Doe" in out and "M-0002" in out

    def test_json_output_for_other_tools(self, book: journal.Notebook,
                                         capsys: pytest.CaptureFixture[str]) -> None:
        """``--json`` prints the current claims, so presentations and shorts can read them."""
        self.run(book, "claim", "add", "kinetics", "a", "--strength", "may", "--for", "M-0002")
        self.run(book, "claim", "add", "kinetics", "Catalase splits peroxide.", "--background",
                 "--source", "Textbook, ch. 6")
        capsys.readouterr()
        assert self.run(book, "claims", "kinetics", "--json") == 0
        data = json.loads(capsys.readouterr().out)
        assert set(data["claims"]) == {"C1", "B1"} and data["topic"] == "kinetics"

    def test_stale_listing(self, book: journal.Notebook, capsys: pytest.CaptureFixture[str]) -> None:
        """``--stale`` names each claim and the newer entries behind it."""
        self.run(book, "claim", "add", "kinetics", "a", "--strength", "may", "--for", "M-0002")
        book.add({"title": "Run at 45 C", "results": "r"}, author="J", topics=["kinetics"])
        capsys.readouterr()
        assert self.run(book, "claims", "kinetics", "--stale") == 0
        assert "C1" in capsys.readouterr().out

    def test_a_refusal_exits_2(self, book: journal.Notebook, capsys: pytest.CaptureFixture[str]) -> None:
        """A bad claim is refused with a message."""
        assert self.run(book, "claim", "add", "kinetics", "a", "--strength", "proves",
                        "--for", "M-0002") == 2
        assert "strength" in capsys.readouterr().err

    def test_retired_claims_show_only_with_all(self, book: journal.Notebook,
                                               capsys: pytest.CaptureFixture[str]) -> None:
        """The listing shows live claims; ``--all`` adds retired ones with their reasons."""
        self.run(book, "claim", "add", "kinetics", "a", "--strength", "may", "--for", "M-0002")
        self.run(book, "claim", "retire", "kinetics", "C1", "--why", "overstated")
        capsys.readouterr()
        self.run(book, "claims", "kinetics")
        assert "C1" not in capsys.readouterr().out
        self.run(book, "claims", "kinetics", "--all")
        assert "overstated" in capsys.readouterr().out


def forge(book: journal.Notebook, topic: str, event: dict[str, object], name: str | None = None) -> None:
    """Append a line with a correct number, chain and hash but contents the rules forbid."""
    path = book.root / "claims" / f"{name or topic}.jsonl"
    path.parent.mkdir(exist_ok=True)
    lines = path.read_text().splitlines() if path.exists() else []
    prev = json.loads(lines[-1])["hash"] if lines else journal.GENESIS
    full = {"seq": len(lines) + 1, "at": "2026-01-01T00:00:00+00:00", "topic": topic, **event,
            "entries": 4, "prev_hash": prev}
    full["hash"] = journal.entry_hash(full)
    with path.open("a") as sink:
        sink.write(json.dumps(full) + "\n")


class TestHardening:
    """What the independent review found: races, hand-written lines, stray files, dropped options."""

    def test_two_writers_cannot_both_retire_a_claim(self, book: journal.Notebook) -> None:
        """State is read under the lock, so the second of two waiting writers sees the first's work."""
        import threading
        import time

        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        results: list[str] = []

        def retire() -> None:
            try:
                claims.retire(journal.Notebook(book.root), "kinetics", "C1", author="A", why="w")
                results.append("ok")
            except journal.JournalError:
                results.append("refused")

        holder = journal.Notebook(book.root)
        with holder._locked():
            threads = [threading.Thread(target=retire) for _ in range(2)]
            for t in threads:
                t.start()
            time.sleep(0.3)
        for t in threads:
            t.join()
        assert sorted(results) == ["ok", "refused"]
        assert [e["action"] for e in log(book)] == ["add", "retire"]

    def test_a_line_that_is_not_an_object_is_reported_not_a_crash(self, book: journal.Notebook) -> None:
        """'[]' is JSON but not an event."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        with (book.root / "claims" / "kinetics.jsonl").open("a") as sink:
            sink.write("[]\n")
        assert any("not a JSON object" in p for p in book.verify())

    def test_a_forged_adoption_of_a_missing_claim_is_reported(self, book: journal.Notebook,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
        """A well-hashed line naming C9 is caught by replay, and commands refuse instead of crashing."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        forge(book, "kinetics", {"action": "adopt", "claim": "C9", "author": "X"})
        assert any("C9" in p for p in book.verify())
        assert cli.main(["--notebook", str(book.root), "claims", "kinetics"]) == 2
        assert "does not verify" in capsys.readouterr().err

    def test_a_forged_second_add_of_c1_is_reported(self, book: journal.Notebook) -> None:
        """Adding C1 again would silently replace it; replay names the next ID it should have been."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        forge(book, "kinetics", {"action": "add", "kind": "claim", "claim": "C1", "author": "X",
                                 "text": "b", "strength": "shows", "for": ["M-0002"], "against": []})
        assert any("next claim is C2" in p for p in book.verify())

    def test_a_renamed_log_is_reported(self, book: journal.Notebook) -> None:
        """Every line names its topic, so a log moved to another topic's file is caught."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        (book.root / "claims" / "kinetics.jsonl").rename(book.root / "claims" / "imaging.jsonl")
        assert any("belongs to the topic 'kinetics'" in p for p in book.verify())

    def test_a_log_for_a_topic_that_does_not_exist_is_reported(self, book: journal.Notebook) -> None:
        """claims/nosuch.jsonl is not the log of any topic."""
        forge(book, "nosuch", {"action": "add", "kind": "background", "claim": "B1", "author": "X",
                               "text": "t", "source": "s"})
        assert any("not a topic" in p for p in book.verify())

    @pytest.mark.parametrize("name", ["kinetics.jsonl.orig", "sub"])
    def test_anything_else_in_the_claims_folder_is_reported(self, book: journal.Notebook,
                                                            name: str) -> None:
        """Only <topic>.jsonl files belong there, so nothing unchecked can be published."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        stray = book.root / "claims" / name
        if name == "sub":
            stray.mkdir()
            (stray / "x.jsonl").write_text("not json\n")
        else:
            stray.write_text("old copy\n")
        assert any("not a claims log" in p for p in book.verify())

    @pytest.mark.parametrize("extra, match", [
        (["--strength", "may", "--for", "M-0002", "--source", "Nature 2020"], "--source is for"),
        (["--background", "--source", "s", "--doubt", "d"], "--doubt"),
        (["--background", "--source", "s", "--wording", "w"], "--wording"),
    ])
    def test_options_that_do_not_apply_are_refused(self, book: journal.Notebook, extra: list[str],
                                                   match: str, capsys: pytest.CaptureFixture[str]) -> None:
        """Nothing the user typed is silently dropped."""
        assert cli.main(["--notebook", str(book.root), "claim", "add", "kinetics", "t", *extra]) == 2
        assert match in capsys.readouterr().err

    def test_a_source_cannot_be_added_to_a_claim_by_revision(self, book: journal.Notebook) -> None:
        """A claim cites entries; only a background fact has a source."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        with pytest.raises(journal.JournalError, match="--source"):
            claims.revise(book, "kinetics", "C1", author="A", why="w", source="Nature")

    def test_each_line_names_its_topic(self, book: journal.Notebook) -> None:
        """The topic is part of what each line's hash seals."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        assert log(book)[0]["topic"] == "kinetics"


    def test_the_rules_are_checked_again_just_before_writing(self, book: journal.Notebook) -> None:
        """Even an event built wrongly inside Maria is refused before it reaches the log."""
        with pytest.raises(journal.JournalError, match="C9"):
            claims._write(book, "kinetics", lambda state: {"action": "adopt", "claim": "C9", "author": "X"})
        assert not (book.root / "claims" / "kinetics.jsonl").exists()

    def test_a_reviewed_claim_can_be_reviewed_again(self, book: journal.Notebook) -> None:
        """After new evidence, a person can confirm a claim still stands without changing it."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        claims.adopt(book, "kinetics", "C1", author="A")
        claims.review(book, "kinetics", "C1", author="Jane Doe")
        book.add({"title": "Run at 45 C", "results": "r"}, author="J", topics=["kinetics"])
        assert "C1" in claims.stale(book, "kinetics")
        claims.review(book, "kinetics", "C1", author="Jane Doe", note="still stands after M-0005")
        assert claims.stale(book, "kinetics") == {}

    def test_against_can_be_cleared(self, book: journal.Notebook) -> None:
        """``--against`` with no IDs empties the list of opposing entries."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], against=["M-0003"],
                   author="A")
        assert cli.main(["--notebook", str(book.root), "claim", "revise", "kinetics", "C1",
                         "--against", "--why", "M-0003 was cited by mistake"]) == 0
        assert claims.current(book, "kinetics")["C1"]["against"] == []

    def test_evidence_is_checked_under_the_lock(self, book: journal.Notebook,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
        """A label removed between the first look and the write is seen, and the claim refused."""
        real = claims._write

        def label_off_then_write(nb: journal.Notebook, topic: str, make: object) -> object:
            nb.label("kinetics", ["M-0003"], author="J", remove=True)
            return real(nb, topic, make)  # type: ignore[arg-type]

        book.label("kinetics", ["M-0004"], author="J")
        monkeypatch.setattr(claims, "_write", label_off_then_write)
        with pytest.raises(journal.JournalError, match="M-0003"):
            claims.add(book, "kinetics", "a", strength="may", supporting=["M-0003"], author="A")

    def test_a_hidden_log_is_reported_and_never_published(self, book: journal.Notebook,
                                                          tmp_path: Path) -> None:
        """claims/.x.jsonl is not a topic's log: verify reports it, so publish refuses until it goes."""
        remote = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
        for args in (["init", "--quiet", "-b", "main"], ["config", "user.name", "T"],
                     ["config", "user.email", "t@example.invalid"], ["remote", "add", "origin", str(remote)]):
            subprocess.run(["git", "-C", str(book.root), *args], check=True)
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        (book.root / "claims" / ".x.jsonl").write_text("not json\n")
        assert any(".x.jsonl" in p for p in book.verify())
        with pytest.raises(journal.JournalError, match="not a claims log"):
            publish.publish(book)
        (book.root / "claims" / ".x.jsonl").unlink()
        publish.publish(book)
        pushed = subprocess.run(["git", "-C", str(remote), "ls-tree", "-r", "--name-only", "main"],
                                capture_output=True, text=True, check=True).stdout.split()
        assert "claims/kinetics.jsonl" in pushed and "claims/.x.jsonl" not in pushed

    @pytest.mark.parametrize("damage", ["garbage", "renamed", "entries"])
    def test_the_listing_refuses_a_log_that_does_not_verify(self, book: journal.Notebook, damage: str,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
        """A broken, renamed or malformed log is refused by maria claims, never shown as sound."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        claims.retire(book, "kinetics", "C1", author="A", why="w")
        path = book.root / "claims" / "kinetics.jsonl"
        topic = "kinetics"
        if damage == "garbage":
            lines = path.read_text().splitlines()
            path.write_text(lines[0] + "\ngarbage\n")
        elif damage == "renamed":
            path.rename(book.root / "claims" / "imaging.jsonl")
            topic = "imaging"
        else:
            forge(book, "kinetics", {"action": "add", "kind": "background", "claim": "B1",
                                     "author": "X", "text": "t", "source": "s"})
            lines = path.read_text().splitlines()
            last = json.loads(lines[-1])
            last["entries"] = "x"
            last["hash"] = journal.entry_hash(last)
            path.write_text("\n".join([*lines[:-1], json.dumps(last)]) + "\n")
        assert book.verify()
        assert cli.main(["--notebook", str(book.root), "claims", topic]) == 2
        assert "does not verify" in capsys.readouterr().err

    def test_stale_json_holds_only_stale_claims(self, book: journal.Notebook,
                                                capsys: pytest.CaptureFixture[str]) -> None:
        """``--stale --json`` gives tools exactly the claims newer entries may change."""
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        book.add({"title": "Run at 45 C", "results": "r"}, author="J", topics=["kinetics"])
        claims.add(book, "kinetics", "b", strength="may", supporting=["M-0003"], author="A")
        capsys.readouterr()
        assert cli.main(["--notebook", str(book.root), "claims", "kinetics", "--stale", "--json"]) == 0
        assert set(json.loads(capsys.readouterr().out)["claims"]) == {"C1"}
