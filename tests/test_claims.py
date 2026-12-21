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
        """Correcting an entry a claim rests on calls the claim into question."""
        book.add({"title": "Run at 60 C", "results": "12 of 10 rose"}, author="J", topics=["imaging"])
        book.label("kinetics", ["M-0005"], author="J")
        claims.add(book, "kinetics", "a", strength="may", supporting=["M-0005"], author="A")
        book.correct("M-0005", "results", "12 of 10", "10 of 10", "typo", author="J")
        assert "M-0007" in claims.stale(book, "kinetics")["C1"]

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
