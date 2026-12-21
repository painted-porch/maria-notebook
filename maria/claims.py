"""
Claims: what a topic's entries now mean, kept beside the notebook as an append-only log.

The notebook records what happened, entry by entry. A claim states what the entries on one
topic add up to: a sentence, a strength from the notebook's ladder, and the entries for and
against it. A background fact states something from outside the notebook, with its citation.

Each topic has its own log, ``claims/<topic>.jsonl``, one event a line: a claim is added,
revised, adopted, reviewed or retired, and nothing is ever rewritten. Every event carries the
hash of the one before it and its own hash, like an entry, so ``maria verify`` catches a
changed or removed line, and ``maria publish`` pushes the logs and refuses to push one whose
published lines were changed.

The intended division of labour (decided for the first notebook on 2026-12-21): an agent
drafts claims from the entries and adopts them; a person reviews them. Maria records who did
each step but has no user accounts, so it cannot prove who typed a name.

Claims are numbered per topic: ``C1``, ``C2`` for claims and ``B1``, ``B2`` for background
facts. A claim may also carry a story role, the doubt it answers and the wording its strength
allows, for anyone who later tells the story to an audience.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from maria.journal import GENESIS, JournalError, Notebook, _now, entry_hash

#: How strongly the entries support a claim, from weakest to strongest.
STRENGTHS = ("may", "consistent-with", "suggests", "indicates", "strongly-indicates", "confirms",
             "shows")
#: The part a claim can play when the story is told.
ROLES = ("hook", "context", "result", "control", "limit", "twist", "implication")
#: The events a log may hold.
ACTIONS = ("add", "revise", "adopt", "review", "retire")
#: The folder, inside the notebook, that holds one log per topic.
FOLDER = "claims"
#: Fields a revision may change.
REVISABLE = ("text", "strength", "for", "against", "role", "doubt", "wording", "source")


def log_path(book: Notebook, topic: str) -> Path:
    """Return the file holding a topic's claims log."""
    return book.root / FOLDER / f"{topic}.jsonl"


def events(book: Notebook, topic: str) -> list[dict[str, Any]]:
    """Return a topic's claims log, oldest first."""
    path = log_path(book, topic)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def current(book: Notebook, topic: str) -> dict[str, dict[str, Any]]:
    """
    Return every claim and background fact on a topic as it stands now.

    Returns
    -------
    dict[str, dict[str, Any]]
        Claim ID to its state: ``kind`` (claim or background), ``text``, ``strength``,
        ``for``, ``against``, ``source``, ``role``, ``doubt``, ``wording``, ``status``
        (draft, adopted or retired), ``adopted_by``, ``reviewed_by``, ``review_note``,
        ``retired_why`` and ``seen`` (how many notebook entries existed when the claim was
        last written or reviewed).
    """
    state: dict[str, dict[str, Any]] = {}
    for event in events(book, topic):
        cid, action = event["claim"], event["action"]
        if action == "add":
            state[cid] = {"id": cid, "kind": event["kind"], "text": event["text"],
                          "strength": event.get("strength"), "for": list(event.get("for") or []),
                          "against": list(event.get("against") or []), "source": event.get("source"),
                          "role": event.get("role"), "doubt": event.get("doubt"),
                          "wording": event.get("wording"), "status": "draft", "adopted_by": None,
                          "reviewed_by": None, "review_note": None, "retired_why": None,
                          "seen": event["entries"], "events": [event["seq"]]}
            continue
        claim = state[cid]
        claim["events"].append(event["seq"])
        if action == "revise":
            for field in REVISABLE:
                if field in event["changes"]:
                    claim[field] = event["changes"][field]
            claim["reviewed_by"], claim["review_note"], claim["seen"] = None, None, event["entries"]
        elif action == "adopt":
            claim["status"], claim["adopted_by"] = "adopted", event["author"]
        elif action == "review":
            claim["reviewed_by"], claim["review_note"] = event["author"], event.get("note")
            claim["seen"] = event["entries"]
        elif action == "retire":
            claim["status"], claim["retired_why"] = "retired", event["why"]
    return state


def _check_evidence(book: Notebook, topic: str, ids: list[str], label: str) -> None:
    """Refuse an entry that does not exist or is not on the topic."""
    topics = book.topics_of()
    for eid in ids:
        if eid not in topics:
            raise JournalError(f"{label} names {eid}, which is not an entry in this notebook")
        if topic not in topics[eid]:
            raise JournalError(f"{label} names {eid}, which is not on the topic {topic!r}; give it"
                               f" the topic first with `maria label {topic} {eid}`")


def _check_topic(book: Notebook, topic: str) -> None:
    if topic not in book.known_topics():
        raise JournalError(f"no such topic: {topic!r}; the notebook's topics are"
                           f" {book.known_topics()}")


def _check_fields(strength: str | None, role: str | None) -> None:
    if strength is not None and strength not in STRENGTHS:
        raise JournalError(f"strength must be one of {list(STRENGTHS)}, not {strength!r}")
    if role is not None and role not in ROLES:
        raise JournalError(f"role must be one of {list(ROLES)}, not {role!r}")


def _write(book: Notebook, topic: str, event: dict[str, Any]) -> dict[str, Any]:
    """Append one event to a topic's log, under the notebook's write lock, after verifying."""
    with book._locked():
        problems = book.verify()
        if problems:
            raise JournalError("the record does not verify, so nothing is written: "
                               + "; ".join(problems))
        if topic not in book.known_topics():
            raise JournalError(f"no such topic: {topic!r}; the notebook's topics are"
                               f" {book.known_topics()}")
        past = events(book, topic)
        if event["action"] == "add":
            prefix = "B" if event["kind"] == "background" else "C"
            taken = sum(1 for e in past if e["action"] == "add" and e["kind"] == event["kind"])
            event["claim"] = f"{prefix}{taken + 1}"
        full = {"seq": len(past) + 1, "at": _now(), **event, "entries": len(book.entries()),
                "prev_hash": past[-1]["hash"] if past else GENESIS}
        full["hash"] = entry_hash(full)
        path = log_path(book, topic)
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as sink:
            sink.write(json.dumps(full, ensure_ascii=False) + "\n")
        return full


def _existing(book: Notebook, topic: str, cid: str) -> dict[str, Any]:
    _check_topic(book, topic)
    claim = current(book, topic).get(cid)
    if claim is None:
        raise JournalError(f"the topic {topic!r} has no claim {cid}")
    if claim["status"] == "retired":
        raise JournalError(f"{topic} {cid} is retired ({claim['retired_why']}); add a new claim"
                           " instead")
    return claim


def add(book: Notebook, topic: str, text: str, strength: str, supporting: list[str],
        author: str, against: list[str] | None = None, role: str | None = None,
        doubt: str | None = None, wording: str | None = None) -> dict[str, Any]:
    """
    Add a claim to a topic, as a draft.

    Parameters
    ----------
    book : Notebook
        The notebook.
    topic : str
        A topic the notebook has.
    text : str
        The claim, one sentence.
    strength : str
        One of :data:`STRENGTHS`.
    supporting : list[str]
        The entries that support it, each on the topic; at least one.
    author : str
        Who writes it.
    against : list[str] | None
        Entries that count against it.
    role, doubt, wording : str | None
        Optional story fields: one of :data:`ROLES`, the doubt the claim answers, and the
        wording its strength allows when it is told.

    Returns
    -------
    dict[str, Any]
        The event written; ``claim`` is the new ID.
    """
    _check_topic(book, topic)
    if not text.strip():
        raise JournalError("a claim needs text: one sentence saying what the entries show")
    _check_fields(strength, role)
    if not supporting:
        raise JournalError("a claim needs evidence: name at least one supporting entry with --for")
    _check_evidence(book, topic, supporting, "--for")
    _check_evidence(book, topic, list(against or []), "--against")
    event: dict[str, Any] = {"action": "add", "kind": "claim", "author": author,
                             "text": text.strip(), "strength": strength, "for": list(supporting),
                             "against": list(against or [])}
    for name, value in (("role", role), ("doubt", doubt), ("wording", wording)):
        if value:
            event[name] = value
    return _write(book, topic, event)


def add_background(book: Notebook, topic: str, text: str, source: str, author: str,
                   role: str | None = None) -> dict[str, Any]:
    """
    Add a background fact from outside the notebook, with its citation.

    Returns
    -------
    dict[str, Any]
        The event written; ``claim`` is the new ID (``B1``, ``B2``...).
    """
    _check_topic(book, topic)
    if not text.strip():
        raise JournalError("a background fact needs text")
    if not source.strip():
        raise JournalError("a background fact needs a source: cite where it comes from")
    _check_fields(None, role)
    event: dict[str, Any] = {"action": "add", "kind": "background", "author": author,
                             "text": text.strip(), "source": source.strip()}
    if role:
        event["role"] = role
    return _write(book, topic, event)


def revise(book: Notebook, topic: str, cid: str, author: str, why: str,
           **changes: Any) -> dict[str, Any]:
    """
    Change a claim, keeping the old version in the log; any review is cleared.

    Parameters
    ----------
    changes
        Any of ``text``, ``strength``, ``supporting`` (the entries for it), ``against``,
        ``role``, ``doubt``, ``wording`` and ``source``; None leaves a field as it is.
    """
    if not why.strip():
        raise JournalError("a revision needs a reason (--why)")
    claim = _existing(book, topic, cid)
    if "supporting" in changes:
        changes["for"] = changes.pop("supporting")
    wanted = {k: v for k, v in changes.items() if v is not None and k in REVISABLE}
    _check_fields(wanted.get("strength"), wanted.get("role"))
    if claim["kind"] == "background" and set(wanted) & {"strength", "for", "against"}:
        raise JournalError(f"{cid} is a background fact: it has a source, not strength or entries")
    if "for" in wanted:
        if not wanted["for"]:
            raise JournalError("a claim needs evidence: name at least one supporting entry")
        _check_evidence(book, topic, wanted["for"], "--for")
    if "against" in wanted:
        _check_evidence(book, topic, wanted["against"], "--against")
    if "text" in wanted and not str(wanted["text"]).strip():
        raise JournalError("a claim needs text")
    really = {k: v for k, v in wanted.items() if claim.get(k) != v}
    if not really:
        raise JournalError(f"the revision changes nothing in {cid}")
    return _write(book, topic, {"action": "revise", "claim": cid, "author": author,
                                "changes": really, "why": why.strip()})


def adopt(book: Notebook, topic: str, cid: str, author: str) -> dict[str, Any]:
    """Adopt a drafted claim, so it can be reviewed, presented and told."""
    claim = _existing(book, topic, cid)
    if claim["status"] == "adopted":
        raise JournalError(f"{topic} {cid} is already adopted")
    return _write(book, topic, {"action": "adopt", "claim": cid, "author": author})


def review(book: Notebook, topic: str, cid: str, author: str, note: str | None = None) -> dict[str, Any]:
    """Record that a person has reviewed an adopted claim as it now stands."""
    claim = _existing(book, topic, cid)
    if claim["status"] != "adopted":
        raise JournalError(f"{topic} {cid} is a draft; it is reviewed once it has been adopted")
    if claim["reviewed_by"]:
        raise JournalError(f"{topic} {cid} was already reviewed by {claim['reviewed_by']} since its"
                           " last change")
    event: dict[str, Any] = {"action": "review", "claim": cid, "author": author}
    if note:
        event["note"] = note
    return _write(book, topic, event)


def retire(book: Notebook, topic: str, cid: str, author: str, why: str) -> dict[str, Any]:
    """Retire a claim for good, with the reason; it stays in the log and the listing's history."""
    if not why.strip():
        raise JournalError("retiring a claim needs a reason (--why)")
    _existing(book, topic, cid)
    return _write(book, topic, {"action": "retire", "claim": cid, "author": author, "why": why.strip()})


def stale(book: Notebook, topic: str) -> dict[str, list[str]]:
    """
    Return the live claims a newer entry may change, each with those entries.

    An entry is newer than a claim when it was written after the claim was last added,
    revised or reviewed, and it is on the topic, labels an entry onto the topic, or corrects
    an entry the claim cites.
    """
    entries = book.entries()
    topics = book.topics_of(entries)
    found: dict[str, list[str]] = {}
    for cid, claim in current(book, topic).items():
        if claim["status"] == "retired":
            continue
        cited = set(claim["for"]) | set(claim["against"])
        newer = []
        for entry in entries[claim["seen"]:]:
            corrects = (entry.get("corrects") or {}).get("id")
            labels = entry.get("labels") or {}
            if (topic in topics[entry["id"]] or corrects in cited
                    or (entry["kind"] == "label" and labels.get("topic") == topic)):
                newer.append(entry["id"])
        if newer:
            found[cid] = newer
    return found


def verify(book: Notebook) -> list[str]:
    """
    Check every topic's claims log: numbering, chain, hashes, and the entries it cites.

    Returns
    -------
    list[str]
        One sentence per problem, naming the file and the line.
    """
    folder = book.root / FOLDER
    if not folder.is_dir():
        return []
    problems: list[str] = []
    known = {e["id"] for e in book.entries()}
    for path in sorted(folder.glob("*.jsonl")):
        name = f"{FOLDER}/{path.name}"
        previous = GENESIS
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                problems.append(f"{name}: line {n} is not JSON")
                break
            if event.get("seq") != n:
                problems.append(f"{name}: numbering broken at line {n}")
            if event.get("prev_hash") != previous:
                problems.append(f"{name}: line {n} does not follow the line before it (chain broken)")
            if entry_hash(event) != event.get("hash"):
                problems.append(f"{name}: line {n} does not match its hash (changed after writing)")
            if event.get("action") not in ACTIONS:
                problems.append(f"{name}: line {n} has an unknown action")
            cited = list(event.get("for") or []) + list(event.get("against") or [])
            changes = event.get("changes") or {}
            cited += list(changes.get("for") or []) + list(changes.get("against") or [])
            for eid in cited:
                if eid not in known:
                    problems.append(f"{name}: line {n} cites {eid}, which is not in the notebook")
            previous = str(event.get("hash"))
    return problems


def as_json(book: Notebook, topic: str, include_retired: bool = False) -> dict[str, Any]:
    """Return a topic's claims for other tools: presentations, study pages and shorts."""
    state = current(book, topic)
    return {"topic": topic, "notebook": book.header.get("project"),
            "claims": {cid: {k: v for k, v in c.items() if k != "events"}
                       for cid, c in state.items() if include_retired or c["status"] != "retired"},
            "stale": stale(book, topic)}
