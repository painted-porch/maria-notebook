"""
Unit tests for sealing: a topic's adopted claims snapshotted into a synthesis entry when
the topic is presented or published.

A sealed entry never changes, so a later change is a supersession: new entries or
corrections make the claims stale, the claims are reviewed again, and the next seal names
the synthesis it supersedes. ``maria verify`` checks every synthesis against the claims log
it sealed, and the viewer shows each topic's claims with its newest seal.
"""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from maria import claims, cli, journal, seal, site

pytestmark = pytest.mark.unit


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with three entries on the topic kinetics and one on imaging."""
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    nb.add({"title": "Plan", "objective": "o"}, author="J", kind="plan", new_topics=["kinetics"])
    nb.add({"title": "Run at 25 C", "results": "r"}, author="J", topics=["kinetics"])
    nb.add({"title": "Run at 50 C", "results": "falls by half"}, author="J", topics=["kinetics"])
    nb.add({"title": "Scope", "observations": "o"}, author="J", new_topics=["imaging"])
    return nb


@pytest.fixture
def ready(book: journal.Notebook) -> journal.Notebook:
    """Kinetics with C1 and B1 adopted and reviewed, C2 a draft and C3 retired."""
    claims.add(book, "kinetics", "Activity falls above 40 C.", strength="suggests",
               supporting=["M-0002", "M-0003"], against=["M-0001"], author="Drafter",
               role="result", doubt="Is it the heat?", wording="falls above 40 C")
    claims.add_background(book, "kinetics", "Catalase splits peroxide.", source="Textbook, ch. 6",
                          author="Drafter")
    claims.add(book, "kinetics", "A draft.", strength="may", supporting=["M-0002"], author="Drafter")
    claims.add(book, "kinetics", "Gone.", strength="may", supporting=["M-0002"], author="Drafter")
    claims.retire(book, "kinetics", "C3", author="Drafter", why="the run was contaminated")
    for cid in ("C1", "B1"):
        claims.adopt(book, "kinetics", cid, author="Drafter")
        claims.review(book, "kinetics", cid, author="Reviewer", note=f"checked {cid}")
    return book


def log_lines(book: journal.Notebook, topic: str = "kinetics") -> list[dict[str, Any]]:
    """The claims log as written."""
    path = book.root / "claims" / f"{topic}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def rewrite(book: journal.Notebook, entry_id: str, change: Callable[[dict[str, Any]], None]) -> None:
    """Change one entry and re-hash it and every entry after it, so only the seal check can tell."""
    entries = book.entries()
    previous = journal.GENESIS
    for e in entries:
        if e["id"] == entry_id:
            change(e)
        e["prev_hash"] = previous
        e["hash"] = journal.entry_hash(e)
        previous = e["hash"]
    book.entries_path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))


def forge(book: journal.Notebook, entry: dict[str, Any] | None = None,
          **changes: Any) -> dict[str, Any]:
    """Write a kinetics synthesis by hand, past every refusal, as a well-hashed forgery would be.

    ``changes`` replace parts of the seals record and ``entry`` parts of the entry itself.
    """
    lines = log_lines(book)
    state, _ = claims.replay(lines)
    earlier = seal.syntheses(book.entries(), "kinetics")
    sealed: dict[str, Any] = {"topic": "kinetics", "occasion": "a forged talk",
                              "log_seq": lines[-1]["seq"], "log_hash": lines[-1]["hash"],
                              "claims": seal.snapshot(state),
                              "supersedes": earlier[-1]["id"] if earlier else None}
    sealed.update(changes)
    fields: dict[str, Any] = {"kind": "synthesis", "title": "Synthesis of Kinetics for a forged talk",
                              "seals": sealed, "data": [], "refs": [], "topics": ["kinetics"]}
    fields.update(entry or {})
    with book._locked():
        return book._append_locked(fields, "Forger", verified=True)


def problems_of(book: journal.Notebook, entry_id: str) -> list[str]:
    """The verify problems that name one entry."""
    return [p for p in book.verify() if p.startswith(f"{entry_id}:")]


class TestRefusals:
    """A seal is written only over a verified record and reviewed, current claims."""

    def test_a_record_that_does_not_verify_is_not_sealed(self, ready: journal.Notebook) -> None:
        """A changed entry stops the seal, and the message says to run maria verify."""
        text = ready.entries_path.read_text().replace("falls by half", "falls by a third")
        ready.entries_path.write_text(text)
        with pytest.raises(journal.JournalError, match=r"nothing is sealed.*maria verify"):
            seal.seal(ready, "kinetics", "Lab meeting", author="J")
        assert all(e["kind"] != "synthesis" for e in ready.entries())

    def test_an_unknown_topic_is_refused(self, ready: journal.Notebook) -> None:
        """Only a topic the notebook has can be sealed."""
        with pytest.raises(journal.JournalError, match="no such topic"):
            seal.seal(ready, "enzymes", "Lab meeting", author="J")

    def test_a_topic_with_no_adopted_claims_is_refused(self, ready: journal.Notebook) -> None:
        """Drafts alone are nothing to present, so imaging (one draft) is refused."""
        claims.add(ready, "imaging", "a", strength="may", supporting=["M-0004"], author="A")
        with pytest.raises(journal.JournalError, match=r"no adopted claims.*adopt"):
            seal.seal(ready, "imaging", "Lab meeting", author="J")

    def test_a_topic_with_no_claims_log_is_refused(self, ready: journal.Notebook) -> None:
        """A topic nobody has distilled has nothing to seal."""
        with pytest.raises(journal.JournalError, match="no adopted claims"):
            seal.seal(ready, "imaging", "Lab meeting", author="J")

    def test_every_unreviewed_claim_is_named(self, ready: journal.Notebook) -> None:
        """Two adopted, unreviewed claims are both named, with what to do."""
        claims.add(ready, "kinetics", "d", strength="may", supporting=["M-0003"], author="A")
        for cid in ("C2", "C4"):
            claims.adopt(ready, "kinetics", cid, author="A")
        with pytest.raises(journal.JournalError) as refused:
            seal.seal(ready, "kinetics", "Lab meeting", author="J")
        message = str(refused.value)
        assert "C2" in message and "C4" in message and "review them first" in message

    def test_a_stale_claim_is_named_with_its_newer_entries(self, ready: journal.Notebook) -> None:
        """An entry on the topic written after the review stops the seal and is named."""
        ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        with pytest.raises(journal.JournalError, match=r"C1 has newer entries.*M-0005"):
            seal.seal(ready, "kinetics", "Lab meeting", author="J")

    def test_an_empty_occasion_is_refused(self, ready: journal.Notebook) -> None:
        """A seal says what it was for."""
        with pytest.raises(journal.JournalError, match="occasion"):
            seal.seal(ready, "kinetics", "  ", author="J")

    def test_a_notebook_whose_section_is_called_seals_is_refused(self, ready: journal.Notebook) -> None:
        """An older notebook with a 'Seals' section would show the seal as that section."""
        header = json.loads(ready.header_path.read_text())
        header["sections"] = {"seals": "Seals", "results": "Results"}
        ready.header_path.write_text(json.dumps(header))
        with pytest.raises(journal.JournalError, match="Seals"):
            seal.seal(journal.Notebook(ready.root), "kinetics", "Lab meeting", author="J")

    def test_a_new_notebook_cannot_have_a_section_called_seals(self, tmp_path: Path) -> None:
        """The field a synthesis uses is reserved, like corrects and labels."""
        with pytest.raises(journal.JournalError, match="reserved"):
            journal.Notebook.create(tmp_path / "nb", owner="J", lab="L", project="P",
                                    sections=["Seals", "Results"])

    def test_maria_add_cannot_write_a_synthesis(self, book: journal.Notebook) -> None:
        """Like correction and label, synthesis is written only by its own command."""
        with pytest.raises(journal.JournalError, match="kind must be one of"):
            book.add({"title": "t"}, author="J", kind="synthesis")

    def test_two_seals_at_once_take_turns(self, ready: journal.Notebook) -> None:
        """The claims and the last seal are read under the lock, so the second supersedes the first."""
        def run() -> None:
            seal.seal(journal.Notebook(ready.root), "kinetics", "Talk", author="J")

        with ready._locked():
            threads = [threading.Thread(target=run) for _ in range(2)]
            for t in threads:
                t.start()
            time.sleep(0.3)
        for t in threads:
            t.join(10)
        first, second = (e for e in ready.entries() if e["kind"] == "synthesis")
        assert (first["seals"]["supersedes"], second["seals"]["supersedes"]) == (None, first["id"])


class TestSnapshot:
    """The synthesis entry holds the topic's adopted claims exactly as they stand."""

    def test_the_entry_names_its_topic_occasion_and_log_line(self, ready: journal.Notebook) -> None:
        """Kind, title, topics, and the seq and hash of the log's last line."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="Jane Doe")
        last = log_lines(ready)[-1]
        assert (entry["kind"], entry["title"], entry["topics"], entry["author"]) == (
            "synthesis", "Synthesis of Kinetics for AAMAS 2027", ["kinetics"], "Jane Doe")
        assert {k: entry["seals"][k] for k in ("topic", "occasion", "log_seq", "log_hash",
                                               "supersedes")} == {
            "topic": "kinetics", "occasion": "AAMAS 2027", "log_seq": last["seq"],
            "log_hash": last["hash"], "supersedes": None}

    def test_every_adopted_claim_is_sealed_in_full(self, ready: journal.Notebook) -> None:
        """C1 and B1, every field; the draft C2 and the retired C3 are left out."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert entry["seals"]["claims"] == [
            {"id": "C1", "kind": "claim", "text": "Activity falls above 40 C.", "strength": "suggests",
             "for": ["M-0002", "M-0003"], "against": ["M-0001"], "source": None, "role": "result",
             "doubt": "Is it the heat?", "wording": "falls above 40 C", "adopted_by": "Drafter",
             "reviewed_by": "Reviewer", "review_note": "checked C1"},
            {"id": "B1", "kind": "background", "text": "Catalase splits peroxide.", "strength": None,
             "for": [], "against": [], "source": "Textbook, ch. 6", "role": None, "doubt": None,
             "wording": None, "adopted_by": "Drafter", "reviewed_by": "Reviewer",
             "review_note": "checked B1"}]

    def test_a_fresh_seal_verifies(self, ready: journal.Notebook) -> None:
        """The record verifies after a seal."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert ready.verify() == []

    def test_a_synthesis_cannot_be_corrected(self, ready: journal.Notebook) -> None:
        """A seal is changed only by sealing again, never by a correction of its words."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        with pytest.raises(journal.JournalError, match="seal again"):
            ready.correct(entry["id"], "title", "AAMAS", "ICML", why="wrong venue", author="J")

    def test_a_synthesis_is_not_evidence_for_a_claim(self, ready: journal.Notebook) -> None:
        """A claim citing the seal of the claims would be citing itself."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        with pytest.raises(journal.JournalError, match="synthesis"):
            claims.add(ready, "kinetics", "x", strength="may", supporting=[entry["id"]], author="A")


class TestLabels:
    """A seal belongs to exactly the topic it sealed, so no label may add or remove a topic."""

    @pytest.mark.parametrize("topic, new, remove", [
        ("imaging", False, False), ("enzymes", True, False), ("kinetics", False, True)])
    def test_label_refuses_a_synthesis(self, ready: journal.Notebook, topic: str, new: bool,
                                       remove: bool) -> None:
        """Adding a topic, starting one, or taking the sealed topic off are all refused."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        with pytest.raises(journal.JournalError, match="belongs to exactly the topic it sealed"):
            ready.label(topic, ["M-0002", entry["id"]], author="J", new=new, remove=remove)
        assert ready.entries()[-1]["id"] == entry["id"]

    def test_a_hand_written_label_of_a_synthesis_is_reported(self, ready: journal.Notebook) -> None:
        """A well-hashed label written around the command is caught by verify, naming both."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        with ready._locked():
            label = ready._append_locked(
                {"kind": "label", "title": "Forged", "labels": {"topic": "kinetics",
                                                                "entries": [entry["id"]],
                                                                "remove": True},
                 "data": [], "refs": [], "topics": []}, "Forger", verified=True)
        assert any(entry["id"] in p and "belongs to exactly the topic it sealed" in p
                   for p in problems_of(ready, label["id"]))


class TestSupersedes:
    """Each seal names the topic's previous synthesis; topics chain separately."""

    def test_a_second_seal_supersedes_the_first(self, ready: journal.Notebook) -> None:
        """The second synthesis on a topic names the first."""
        first = seal.seal(ready, "kinetics", "Lab meeting", author="J")
        second = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert second["seals"]["supersedes"] == first["id"] and ready.verify() == []

    def test_each_topic_chains_its_own_seals(self, ready: journal.Notebook) -> None:
        """A seal on imaging does not supersede a seal on kinetics."""
        first = seal.seal(ready, "kinetics", "Lab meeting", author="J")
        claims.add(ready, "imaging", "a", strength="may", supporting=["M-0004"], author="A")
        claims.adopt(ready, "imaging", "C1", author="A")
        claims.review(ready, "imaging", "C1", author="R")
        other = seal.seal(ready, "imaging", "Lab meeting", author="J")
        again = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert (other["seals"]["supersedes"], again["seals"]["supersedes"]) == (None, first["id"])


class TestVerify:
    """verify checks every synthesis against the claims log it sealed."""

    def test_a_changed_sealed_claim_is_reported(self, ready: journal.Notebook) -> None:
        """A stronger strength written into the seal afterwards is caught."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"]["claims"][0].update(strength="shows"))
        assert any("C1" in p and "strength" in p for p in problems_of(ready, entry["id"]))

    def test_a_claim_slipped_into_the_seal_is_reported(self, ready: journal.Notebook) -> None:
        """A sealed claim the log never adopted is caught."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        extra = dict(entry["seals"]["claims"][0], id="C9")
        rewrite(ready, entry["id"], lambda e: e["seals"]["claims"].append(extra))
        assert any("C9" in p for p in problems_of(ready, entry["id"]))

    def test_a_claim_dropped_from_the_seal_is_reported(self, ready: journal.Notebook) -> None:
        """An awkward claim quietly left out of the seal is caught."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"]["claims"].pop(1))
        assert any("B1" in p for p in problems_of(ready, entry["id"]))

    def test_a_wrong_log_hash_is_reported(self, ready: journal.Notebook) -> None:
        """The seal names the exact line it sealed."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"].update(log_hash="0" * 64))
        assert any("hash" in p for p in problems_of(ready, entry["id"]))

    def test_a_wrong_supersedes_is_reported(self, ready: journal.Notebook) -> None:
        """A second seal that claims to be the first is caught."""
        seal.seal(ready, "kinetics", "Lab meeting", author="J")
        second = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, second["id"], lambda e: e["seals"].update(supersedes=None))
        assert any("supersedes" in p for p in problems_of(ready, second["id"]))

    def test_a_first_seal_that_names_a_predecessor_is_reported(self, ready: journal.Notebook) -> None:
        """The first synthesis on a topic supersedes nothing."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"].update(supersedes="M-0001"))
        assert any("supersedes" in p for p in problems_of(ready, entry["id"]))

    def test_a_removed_claims_log_line_is_reported(self, ready: journal.Notebook) -> None:
        """Cutting the sealed line off the end of the log leaves a chain that checks out alone."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        path = ready.root / "claims" / "kinetics.jsonl"
        path.write_text("".join(line + "\n" for line in path.read_text().splitlines()[:-1]))
        assert any("does not have" in p for p in problems_of(ready, entry["id"]))

    def test_a_seal_of_an_older_line_is_reported(self, ready: journal.Notebook) -> None:
        """A seal must name the line that was last when it was written, not an earlier one."""
        claims.add(ready, "kinetics", "late draft", strength="may", supporting=["M-0002"], author="A")
        lines = log_lines(ready)
        entry = forge(ready, log_seq=lines[-2]["seq"], log_hash=lines[-2]["hash"])
        assert any("not the last line" in p for p in problems_of(ready, entry["id"]))

    def test_a_seal_naming_a_line_written_after_it_is_reported(self, ready: journal.Notebook) -> None:
        """A seal moved forward onto a later line of the log is caught by that line's entry count."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        claims.add(ready, "kinetics", "late draft", strength="may", supporting=["M-0002"], author="A")
        later = log_lines(ready)[-1]
        rewrite(ready, entry["id"], lambda e: e["seals"].update(log_seq=later["seq"],
                                                                log_hash=later["hash"]))
        assert any("not the last line" in p for p in problems_of(ready, entry["id"]))

    def test_a_log_that_does_not_replay_is_reported_for_the_seal(self, ready: journal.Notebook) -> None:
        """A well-hashed log line the rules refuse means the seal cannot be checked, and says so."""
        last = log_lines(ready)[-1]
        forged = {"seq": last["seq"] + 1, "at": "x", "topic": "kinetics", "action": "adopt",
                  "claim": "C9", "author": "A", "entries": 4, "prev_hash": last["hash"]}
        forged["hash"] = journal.entry_hash(forged)
        with (ready.root / "claims" / "kinetics.jsonl").open("a") as sink:
            sink.write(json.dumps(forged) + "\n")
        entry = forge(ready)
        assert any("does not replay" in p for p in problems_of(ready, entry["id"]))

    def test_a_field_added_to_a_sealed_claim_is_reported(self, ready: journal.Notebook) -> None:
        """Nothing can ride along in a sealed claim unchecked."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"]["claims"][0].update(endorsed_by="Nobel"))
        assert any("endorsed_by" in p for p in problems_of(ready, entry["id"]))

    def test_sealed_claims_out_of_order_are_reported(self, ready: journal.Notebook) -> None:
        """The seal lists the claims in the order the log added them."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e["seals"]["claims"].reverse())
        assert any("out of order" in p for p in problems_of(ready, entry["id"]))

    def test_a_seal_of_unreviewed_claims_is_reported(self, ready: journal.Notebook) -> None:
        """A hand-written seal of claims nobody reviewed is caught, even when it matches the log."""
        claims.adopt(ready, "kinetics", "C2", author="A")
        entry = forge(ready)
        assert any("C2" in p and "reviewed" in p for p in problems_of(ready, entry["id"]))

    @pytest.mark.parametrize("changes, fragment", [
        ({"topic": "../entries"}, "is not a topic name"),
        ({"topic": "enzymes"}, "malformed (its topics are"),
        ({"occasion": " "}, "malformed (it names no occasion"),
        ({"log_seq": "5"}, "malformed (log_seq"),
        ({"log_hash": None}, "malformed (log_hash"),
        ({"claims": "C1"}, "malformed (claims"),
        ({"claims": ["C1"]}, "malformed (claims"),
        ({"supersedes": 7}, "malformed (supersedes"),
    ])
    def test_a_malformed_synthesis_is_reported(self, ready: journal.Notebook,
                                               changes: dict[str, Any], fragment: str) -> None:
        """A hand-written synthesis missing what a seal holds is reported, not a crash."""
        entry = forge(ready, **changes)
        assert any(fragment in p for p in problems_of(ready, entry["id"]))

    def test_a_synthesis_whose_seals_are_not_an_object_is_reported(self, ready: journal.Notebook) -> None:
        """A synthesis with no seals record at all is reported."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e.update(seals=[]))
        assert any("malformed (it has no seals record" in p for p in problems_of(ready, entry["id"]))

    def test_a_synthesis_on_the_wrong_topic_is_reported(self, ready: journal.Notebook) -> None:
        """Its sealed topics are the topic it seals."""
        entry = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, entry["id"], lambda e: e.update(topics=["imaging"]))
        assert any("malformed (its topics" in p for p in problems_of(ready, entry["id"]))

    def test_a_forged_seal_of_stale_claims_is_reported(self, ready: journal.Notebook) -> None:
        """A seal written by hand over claims that a newer entry made stale is caught."""
        ready.add({"title": "Contrary run", "results": "r"}, author="J", topics=["kinetics"])
        entry = forge(ready)
        assert any("C1" in p and "stale" in p for p in problems_of(ready, entry["id"]))

    def test_an_honest_seal_after_a_fresh_review_is_not_called_stale(
            self, ready: journal.Notebook) -> None:
        """Staleness is judged as of the seal, so later entries do not taint an earlier seal."""
        seal.seal(ready, "kinetics", "Lab meeting", author="J")
        ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        for cid in ("C1", "B1"):
            claims.review(ready, "kinetics", cid, author="Reviewer")
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        ready.add({"title": "Fourth run", "results": "r"}, author="J", topics=["kinetics"])
        assert ready.verify() == []

    @pytest.mark.parametrize("entry, fragment", [
        ({"results": "We cured it."}, "results"),
        ({"refs": ["M-0001"]}, "refs"),
        ({"data": [{"path": "/x", "bytes": 1, "sha256": "0" * 64}]}, "data"),
        ({"figures": []}, "figures"),
        ({"title": "Synthesis of Imaging for a Nobel lecture"}, "title"),
        ({"topics": ["kinetics", "imaging"]}, "topics"),
    ])
    def test_a_seal_with_more_than_a_seal_holds_is_reported(
            self, ready: journal.Notebook, entry: dict[str, Any], fragment: str) -> None:
        """No section text, references, data or wrong title can ride in a synthesis entry."""
        made = forge(ready, entry=entry)
        assert any("malformed" in p and fragment in p for p in problems_of(ready, made["id"]))

    def test_an_extra_field_in_the_seals_record_is_reported(self, ready: journal.Notebook) -> None:
        """The seals record holds exactly what seal writes."""
        made = forge(ready, note="ignore the claims")
        assert any("malformed" in p and "note" in p for p in problems_of(ready, made["id"]))

    def test_an_occasion_with_spaces_around_it_is_reported(self, ready: journal.Notebook) -> None:
        """seal strips the occasion, so a padded one was not written by seal."""
        made = forge(ready, entry={"title": "Synthesis of Kinetics for  talk "}, occasion=" talk ")
        assert any("occasion" in p for p in problems_of(ready, made["id"]))

    def test_a_seal_with_no_author_is_reported(self, ready: journal.Notebook) -> None:
        """A seal names who sealed it."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e.update(author=""))
        assert any("author" in p for p in problems_of(ready, made["id"]))

    def test_seal_refuses_an_empty_author(self, ready: journal.Notebook) -> None:
        """The command names who seals; an empty name is refused, as verify would report it."""
        with pytest.raises(journal.JournalError, match="who"):
            seal.seal(ready, "kinetics", "AAMAS 2027", author=" ")

    @pytest.mark.parametrize("field", seal.CLAIM_FIELDS)
    def test_a_sealed_claim_missing_a_field_is_reported(self, ready: journal.Notebook,
                                                        field: str) -> None:
        """Every sealed claim field is present, even when its value is None."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e["seals"]["claims"][1].pop(field))
        assert any(field in p for p in problems_of(ready, made["id"]))

    def test_a_claim_sealed_twice_is_reported(self, ready: journal.Notebook) -> None:
        """A duplicated claim is named as such."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e["seals"]["claims"].append(dict(e["seals"]["claims"][0])))
        assert any("twice" in p for p in problems_of(ready, made["id"]))

    @pytest.mark.parametrize("field", ["topic", "occasion", "log_seq", "log_hash", "claims",
                                       "supersedes"])
    def test_a_seals_record_missing_a_field_is_reported_not_a_crash(
            self, ready: journal.Notebook, field: str) -> None:
        """Deleting any required field of the record gives problems, never an exception."""
        seal.seal(ready, "kinetics", "Lab meeting", author="J")
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e["seals"].pop(field))
        assert any("malformed" in p and field in p for p in problems_of(ready, made["id"]))

    @pytest.mark.parametrize("field", ["title", "seals", "data", "refs", "topics", "author"])
    def test_a_synthesis_missing_an_entry_field_is_reported_not_a_crash(
            self, ready: journal.Notebook, field: str) -> None:
        """Deleting any field of the entry seal writes gives problems, never an exception."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e.pop(field))
        assert any(field in p for p in problems_of(ready, made["id"]))

    def test_verify_replays_each_claims_log_once(self, ready: journal.Notebook,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
        """Many seals cost one replay of the log, not one replay each."""
        for n in range(5):
            claims.add(ready, "kinetics", f"draft {n}", strength="may", supporting=["M-0002"],
                       author="A")
            seal.seal(ready, "kinetics", f"talk {n}", author="J")
        calls = {"n": 0}
        real = claims._apply

        def counted(state: dict[str, dict[str, Any]], event: dict[str, Any]) -> str | None:
            calls["n"] += 1
            return real(state, event)

        monkeypatch.setattr(claims, "_apply", counted)
        assert seal.verify(ready, ready.entries()) == [] and calls["n"] == len(log_lines(ready))

    def test_a_hand_written_correction_of_a_synthesis_is_reported(
            self, ready: journal.Notebook) -> None:
        """Like a label, a correction written around the command may not name a seal."""
        made = seal.seal(ready, "kinetics", "talk", author="J")
        with ready._locked():
            fix = ready._append_locked(
                {"kind": "correction", "title": f"Correction to {made['id']}",
                 "corrects": {"id": made["id"], "field": "title", "was": "talk", "now": "keynote",
                              "why": "w"},
                 "data": [], "refs": [made["id"]], "topics": ["kinetics"]}, "Forger", verified=True)
        assert any(made["id"] in p and "correct" in p for p in problems_of(ready, fix["id"]))

    def test_a_seal_rewritten_as_another_kind_is_reported(self, ready: journal.Notebook) -> None:
        """Only a synthesis may carry a seals record; a seal turned into a note is caught."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        rewrite(ready, made["id"], lambda e: e.update(kind="note"))
        assert any("seals" in p for p in problems_of(ready, made["id"]))

    def test_an_old_notebook_with_a_seals_section_keeps_working(self, tmp_path: Path) -> None:
        """A notebook an older release made with a 'Seals' section verifies, adds and builds; seal refuses."""
        nb = journal.Notebook.create(tmp_path / "old", owner="J", lab="L", project="P",
                                     sections=["Objective", "Results"])
        header = json.loads(nb.header_path.read_text())
        header["sections"] = {"objective": "Objective", "seals": "Seals", "results": "Results"}
        nb.header_path.write_text(json.dumps(header))  # as releases before seal allowed
        nb = journal.Notebook(nb.root)
        nb.add({"title": "t", "seals": "O-rings checked", "objective": "o"}, author="J",
               new_topics=["kinetics"])
        nb.correct("M-0001", "seals", "O-rings", "Gaskets", why="w", author="J")
        claims.add(nb, "kinetics", "A claim.", strength="suggests", supporting=["M-0001"], author="D")
        claims.adopt(nb, "kinetics", "C1", author="D")
        claims.review(nb, "kinetics", "C1", author="R")
        assert nb.verify() == []
        nb.add({"title": "t2", "seals": "s"}, author="J", topics=["kinetics"])
        assert nb.verify() == []
        page = (site.build(nb, tmp_path / "out") / "M-0001.html").read_text()
        assert "<h2>Seals</h2>" in page and "Gaskets" in page and "seals" in nb.render().lower()
        with pytest.raises(journal.JournalError, match="section called 'Seals'"):
            seal.seal(nb, "kinetics", "talk", author="J")

    def test_an_old_notebook_still_verifies(self, tmp_path: Path) -> None:
        """A notebook written before seals (entries without topics or code, a claims log) verifies."""
        nb = journal.Notebook.create(tmp_path / "old", owner="Jane Doe", lab="Example Lab", project="P")
        old = {"number": 1, "id": "M-0001", "recorded_at": "2026-01-01T00:00:00+00:00", "author": "J",
               "kind": "experiment", "title": "Old run", "data": [], "figures": [], "refs": [],
               "prev_hash": journal.GENESIS}
        old["hash"] = journal.entry_hash(old)
        nb.entries_path.write_text(json.dumps(old) + "\n")
        nb.add({"title": "Newer run", "results": "r"}, author="J", new_topics=["kinetics"])
        claims.add(nb, "kinetics", "a", strength="may", supporting=["M-0002"], author="A")
        claims.adopt(nb, "kinetics", "C1", author="A")
        assert nb.verify() == []


class TestStale:
    """A seal does not make claims stale; what comes after it does."""

    def test_a_seal_does_not_make_the_claims_stale(self, ready: journal.Notebook) -> None:
        """The synthesis entry is on the topic but is not new evidence."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert claims.stale(ready, "kinetics") == {}

    def test_a_new_entry_after_a_seal_makes_the_claims_stale(self, ready: journal.Notebook) -> None:
        """The newer entry is listed, and the synthesis before it is not."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        later = ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        assert claims.stale(ready, "kinetics") == {"C1": [later["id"]], "B1": [later["id"]],
                                                   "C2": [later["id"]]}

    def test_a_correction_after_a_seal_makes_the_claim_stale(self, ready: journal.Notebook) -> None:
        """Correcting an entry a sealed claim cites sends the claim back for review."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        fix = ready.correct("M-0003", "results", "half", "a third", why="misread", author="J")
        assert fix["id"] in claims.stale(ready, "kinetics")["C1"]

    def test_reviewing_again_allows_a_seal_that_supersedes(self, ready: journal.Notebook) -> None:
        """New entry, stale claims, a fresh review, then a second seal superseding the first."""
        first = seal.seal(ready, "kinetics", "Lab meeting", author="J")
        ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        with pytest.raises(journal.JournalError, match="newer entries"):
            seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        for cid in ("C1", "B1"):
            claims.review(ready, "kinetics", cid, author="Reviewer", note="still stands")
        second = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        assert second["seals"]["supersedes"] == first["id"] and ready.verify() == []


class TestCommand:
    """maria seal writes the entry and says what it sealed; a refusal exits 2."""

    def test_maria_seal_writes_and_reports(self, ready: journal.Notebook,
                                           capsys: pytest.CaptureFixture[str]) -> None:
        """The message names the entry, the claims sealed and the log line."""
        status = cli.main(["--notebook", str(ready.root), "seal", "kinetics", "--for", "AAMAS 2027",
                           "--author", "Jane Doe"])
        out = capsys.readouterr().out
        assert status == 0 and "M-0005" in out and "2 claims" in out and "kinetics.jsonl" in out

    def test_a_refused_seal_exits_2(self, book: journal.Notebook,
                                    capsys: pytest.CaptureFixture[str]) -> None:
        """No adopted claims: refused, with the reason."""
        status = cli.main(["--notebook", str(book.root), "seal", "kinetics", "--for", "Talk"])
        assert status == 2 and "no adopted claims" in capsys.readouterr().err

    def test_render_shows_the_sealed_claims(self, ready: journal.Notebook) -> None:
        """The Markdown page lists what a synthesis sealed."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        page = ready.render()
        assert "for AAMAS 2027" in page and "C1 (suggests): Activity falls above 40 C." in page


EVIL = '<script>alert("x")</script>'


class TestViewer:
    """Topic pages show the claims and the newest seal; entry pages show what cites them."""

    def build(self, book: journal.Notebook, tmp_path: Path) -> Path:
        """Build the pages."""
        return site.build(book, tmp_path / "out")

    def test_the_topic_page_lists_claims_adopted_then_drafts_then_retired(
            self, ready: journal.Notebook, tmp_path: Path) -> None:
        """Adopted C1 and B1 come first, the draft next, the retired claim collapsed with its reason."""
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        claims_part = page[page.index("<h2>Claims</h2>"):]
        c1, c2, details = (claims_part.index(s) for s in ('id="claim-C1"', 'id="claim-C2"', "<details"))
        assert c1 < c2 < details and "the run was contaminated" in claims_part[details:]

    def test_an_adopted_claim_shows_its_parts(self, ready: journal.Notebook, tmp_path: Path) -> None:
        """Strength, text, role, linked evidence for and against, and who reviewed it."""
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        row = page[page.index('id="claim-C1"'):page.index('id="claim-B1"')]
        for part in ("suggests", "Activity falls above 40 C.", "result", '<a href="M-0002.html">',
                     '<a href="M-0001.html">', "Reviewer"):
            assert part in row

    def test_a_stale_claim_is_marked_with_its_newer_entries(self, ready: journal.Notebook,
                                                            tmp_path: Path) -> None:
        """New evidence is shown beside the claim it may change."""
        ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        row = page[page.index('id="claim-C1"'):page.index('id="claim-B1"')]
        assert "stale" in row and '<a href="M-0005.html">' in row

    def test_the_topic_page_names_its_newest_seal(self, ready: journal.Notebook, tmp_path: Path) -> None:
        """Sealed: the date, the occasion, and a link to the newest synthesis."""
        seal.seal(ready, "kinetics", "Lab meeting", author="J")
        newest = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        sealed = page[page.index("Sealed:"):]
        sealed = sealed[:sealed.index("</p>")]
        assert (f"Sealed: {newest['recorded_at'][:10]}, for AAMAS 2027" in sealed
                and f'<a href="{newest["id"]}.html">' in sealed and "Lab meeting" not in sealed)

    def sealed_line(self, book: journal.Notebook, tmp_path: Path) -> str:
        """The topic page's Sealed paragraph."""
        page = (self.build(book, tmp_path) / "topic-kinetics.html").read_text()
        line = page[page.index("Sealed:"):]
        return line[:line.index("</p>")]

    def test_a_new_draft_does_not_say_the_sealed_claims_changed(
            self, ready: journal.Notebook, tmp_path: Path) -> None:
        """A draft is not sealed, so adding one leaves the seal current."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        claims.add(ready, "kinetics", "new draft", strength="may", supporting=["M-0002"], author="A")
        line = self.sealed_line(ready, tmp_path)
        assert "changed since" not in line and "stale" not in line

    def test_a_revised_adopted_claim_says_the_claims_changed(
            self, ready: journal.Notebook, tmp_path: Path) -> None:
        """The adopted claims now differ from the sealed ones."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        claims.revise(ready, "kinetics", "C1", author="A", why="w", strength="indicates")
        assert "changed since" in self.sealed_line(ready, tmp_path)

    def test_a_new_entry_says_the_sealed_claims_may_be_stale(
            self, ready: journal.Notebook, tmp_path: Path) -> None:
        """A newer entry on the topic may change the sealed claims, though no line was written."""
        seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        ready.add({"title": "Third run", "results": "r"}, author="J", topics=["kinetics"])
        assert "stale" in self.sealed_line(ready, tmp_path)

    def test_doubt_wording_and_adopter_are_shown(self, ready: journal.Notebook,
                                                 tmp_path: Path) -> None:
        """Every sealed field is shown on the topic page and on the seal's page."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        out = self.build(ready, tmp_path)
        for name in ("topic-kinetics.html", f"{made['id']}.html"):
            page = (out / name).read_text()
            row = page[page.index('id="claim-C1"'):page.index('id="claim-B1"')]
            assert "Is it the heat?" in row and "falls above 40 C" in row and "Drafter" in row, name

    def test_narrow_screens_stack_each_claim(self, ready: journal.Notebook, tmp_path: Path) -> None:
        """Below 860 px a claim is a labelled block, wording before doubt, not a clipped table row."""
        made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        out = self.build(ready, tmp_path)
        for name in ("topic-kinetics.html", f"{made['id']}.html"):
            page = (out / name).read_text()
            row = page[page.index('id="claim-C1"'):page.index('id="claim-B1"')]
            assert '<td class="lvl">' in row and 'data-label="Role"' in row, name
            assert 'data-label="Reviewed by"' in row, name
            assert row.index("Wording:") < row.index("Doubt it answers:"), name
            narrow = page[page.index("@media (max-width:860px)"):]
            narrow = narrow[:narrow.index("}}")]
            assert "table.claims" in narrow and "display:block" in narrow, name
            assert "min-width:820px" not in page, name

    def test_narrow_screens_fold_the_entries_table(self, ready: journal.Notebook,
                                                   tmp_path: Path) -> None:
        """The date stays on one line and the other topics fold under the title on a phone."""
        page = (self.build(ready, tmp_path) / "index.html").read_text()
        row = page[page.index('<td class="id"><a href="M-0001.html">'):]
        row = row[:row.index("</tr>")]
        assert '<td class="meta when">' in row and '<td class="title">' in row and '<td class="also">' in row
        narrow = page[page.index("@media (max-width:640px)"):]
        assert "td.when{white-space:nowrap" in page and "table.contents" in narrow
        assert "table.contents th{white-space:nowrap" in page

    def test_the_claims_come_before_the_entries(self, ready: journal.Notebook,
                                                tmp_path: Path) -> None:
        """What a topic adds up to comes first, then the entries under their own heading."""
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        assert page.index("<h2>Claims</h2>") < page.index("<h2>Entries</h2>") < page.index("Written (UTC)")

    def test_forged_ids_never_become_links(self, ready: journal.Notebook, tmp_path: Path) -> None:
        """On a record that fails verify, an ID that is not M-NNNN is shown as text, not linked."""
        evil = "javascript:alert(1)//"
        forge(ready, supersedes=evil, claims=[{"id": "C1", "for": [evil], "against": [evil],
                                               "reviewed_by": None}])
        with ready._locked():
            ready._append_locked({"kind": "note", "title": "n", "data": [], "refs": [evil],
                                  "topics": []}, "Forger", verified=True)
        out = self.build(ready, tmp_path)
        pages = "".join(f.read_text() for f in out.glob("*.html"))
        assert 'href="javascript' not in pages and "javascript:alert(1)//" in pages

    def test_an_entry_whose_id_is_a_path_gets_no_page(self, ready: journal.Notebook,
                                                      tmp_path: Path) -> None:
        """A hand-written ID such as ../x never names a file outside the viewer's folder."""
        bad = {"number": 5, "id": "../escaped", "recorded_at": "2026-01-01T00:00:00+00:00",
               "author": "X", "kind": "note", "title": "t", "data": [], "refs": [], "topics": [],
               "prev_hash": ready.entries()[-1]["hash"]}
        bad["hash"] = journal.entry_hash(bad)
        with ready.entries_path.open("a") as sink:
            sink.write(json.dumps(bad) + "\n")
        self.build(ready, tmp_path)
        assert not (tmp_path / "escaped.html").exists()

    def test_an_entry_page_lists_the_claims_that_cite_it(self, ready: journal.Notebook,
                                                         tmp_path: Path) -> None:
        """M-0001 counts against kinetics C1; M-0002 is for C1, C2 and the retired C3."""
        out = self.build(ready, tmp_path)
        first, second = (out / "M-0001.html").read_text(), (out / "M-0002.html").read_text()
        assert "Evidence against kinetics" in first and "#claim-C1" in first
        evidence_for = second[second.index("Evidence for kinetics"):]
        evidence_for = evidence_for[:evidence_for.index("</div>")]
        assert ">C1</a>, " in evidence_for and ">C3</a> (retired)" in evidence_for

    def test_a_synthesis_page_shows_its_claims_and_what_superseded_it(
            self, ready: journal.Notebook, tmp_path: Path) -> None:
        """The sealed claims are listed, and the older seal links to the newer one."""
        first = seal.seal(ready, "kinetics", "Lab meeting", author="J")
        second = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
        out = self.build(ready, tmp_path)
        old, new = (out / f"{first['id']}.html").read_text(), (out / f"{second['id']}.html").read_text()
        assert "Activity falls above 40 C." in old and "Catalase splits peroxide." in old
        assert f'Superseded by <a href="{second["id"]}.html">' in old
        assert "Superseded by" not in new and f'Supersedes <a href="{first["id"]}.html">' in new

    def test_claim_words_are_escaped_everywhere(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Claim text, review notes and the occasion cannot add markup to any page."""
        claims.add(book, "kinetics", EVIL, strength="may", supporting=["M-0002"], author="A",
                   role="result")
        claims.adopt(book, "kinetics", "C1", author=EVIL)
        claims.review(book, "kinetics", "C1", author=EVIL, note=EVIL)
        entry = seal.seal(book, "kinetics", EVIL, author="J")
        out = self.build(book, tmp_path)
        for name in ("topic-kinetics.html", f"{entry['id']}.html", "M-0002.html", "index.html"):
            assert "<script>" not in (out / name).read_text(), name

    def test_a_broken_claims_log_is_said_not_crashed_on(self, ready: journal.Notebook,
                                                        tmp_path: Path) -> None:
        """The pages still build, and the topic page says the log does not verify."""
        with (ready.root / "claims" / "kinetics.jsonl").open("a") as sink:
            sink.write("[]\n")
        page = (self.build(ready, tmp_path) / "topic-kinetics.html").read_text()
        assert "does not verify" in page[page.index("<h2>Claims</h2>"):]

    def test_a_topic_without_claims_has_no_claims_section(self, ready: journal.Notebook,
                                                          tmp_path: Path) -> None:
        """Imaging has no log, so its page is as before."""
        page = (self.build(ready, tmp_path) / "topic-imaging.html").read_text()
        assert "<h2>Claims</h2>" not in page


MISSING = object()
#: The values every field is set to in turn: missing, None, a string, an int, a list, a dict.
ODD_VALUES = [MISSING, None, "one", 7, [], {}]


def rewrite_log_line(book: journal.Notebook, seq: int, field: str, value: Any) -> None:
    """Set one field of one claims-log line, re-hash it (unless the field is its hash) and re-chain."""
    path = book.root / "claims" / "kinetics.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    target = lines[seq - 1]
    if value is MISSING:
        target.pop(field, None)
    else:
        target[field] = value
    if field != "hash":
        target["hash"] = journal.entry_hash(target)
    for before, after in zip(lines[seq - 1:], lines[seq:], strict=False):
        after["prev_hash"] = before.get("hash")
        after["hash"] = journal.entry_hash(after)
    path.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines))


def _targets() -> list[tuple[str, int, str]]:
    """Every field of the seals record, of each of the two sealed claims, and of the sealed log line."""
    found = [("record", 0, f) for f in seal.RECORD_FIELDS]
    found += [("claim", n, f) for n in (0, 1) for f in seal.CLAIM_FIELDS]
    fields = ("seq", "at", "topic", "action", "claim", "author", "note", "entries", "prev_hash",
              "hash")
    found += [("log", 0, f) for f in fields]  # the sealed line, with the seal's log_hash following it
    found += [("log", 1, f) for f in fields]  # the line written after the seal
    return found


@pytest.mark.slow
@pytest.mark.parametrize("value", ODD_VALUES, ids=["missing", "none", "str", "int", "list", "dict"])
@pytest.mark.parametrize("where, n, field", _targets())
def test_no_odd_value_crashes_verify_or_the_viewer(ready: journal.Notebook, tmp_path: Path,
                                                   where: str, n: int, field: str,
                                                   value: Any) -> None:
    """Any field of a seal, its claims or its log line, set to any type, is reported, never a crash."""
    made = seal.seal(ready, "kinetics", "AAMAS 2027", author="J")
    claims.add(ready, "kinetics", "after the seal", strength="may", supporting=["M-0002"], author="A")
    if where == "log":
        seq = made["seals"]["log_seq"] + n
        original = log_lines(ready)[seq - 1].get(field, MISSING)
        rewrite_log_line(ready, seq, field, value)
        if n == 0:
            moved = log_lines(ready)[seq - 1].get("hash")
            rewrite(ready, made["id"], lambda e: e["seals"].update(log_hash=moved))
    else:
        held = made["seals"] if where == "record" else made["seals"]["claims"][n]
        original = held.get(field, MISSING)

        def change(e: dict[str, Any]) -> None:
            part = e["seals"] if where == "record" else e["seals"]["claims"][n]
            if value is MISSING:
                part.pop(field)
            else:
                part[field] = value

        rewrite(ready, made["id"], change)
    problems = ready.verify()
    site.build(ready, tmp_path / "out")
    ready.render()
    unchanged = value is not MISSING and type(value) is type(original) and value == original
    if not unchanged and (where, n, field, type(value)) not in UNDETECTABLE:
        assert problems


#: Changes that keep a re-chained claims log valid, so nothing can tell them from honest lines:
#: free text that stays text, an optional note left out, and a later line's entry count that
#: stays a plausible number. A claims log is protected against such a rewrite by its pushed
#: history, not by verify (see docs/integrity.md).
UNDETECTABLE = {("log", 0, "at", str), ("log", 1, "at", str), ("log", 1, "author", str),
                ("log", 1, "note", str), ("log", 1, "note", object), ("log", 1, "entries", int)}
