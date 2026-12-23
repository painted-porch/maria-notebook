"""
Claims: what a topic's entries now mean, kept beside the notebook as an append-only log.

The notebook records what happened, entry by entry. A claim states what the entries on one
topic add up to: a sentence, a strength from the notebook's ladder, and the entries for and
against it. A background fact states something from outside the notebook, with its citation.

Each topic has its own log, ``claims/<topic>.jsonl``, one event a line: a claim is added,
revised, adopted, reviewed or retired, and nothing is ever rewritten. Every event names its
topic and carries the hash of the line before it and its own hash, like an entry. ``maria
verify`` checks the chain and replays every event against the rules (an adoption must name a
drafted claim, a review an adopted one, and so on), so a log that was edited, cut, renamed or
written by hand is reported, never silently believed. ``maria publish`` pushes the logs and
refuses to push one whose published lines were changed.

The intended division of labour: an agent drafts claims from the entries and adopts them,
and someone else reviews them, a separate agent that has not seen the drafter's reasoning or
a person. Maria records who did each step but has no user accounts, so it cannot prove who
typed a name.

Claims are numbered per topic: ``C1``, ``C2`` for claims and ``B1``, ``B2`` for background
facts. A claim may also carry a story role, the doubt it answers and the wording its strength
allows, for anyone who later tells the story to an audience.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from maria.journal import GENESIS, TOPIC_NAME, JournalError, Notebook, _now, entry_hash

#: How strongly the entries support a claim, from weakest to strongest.
STRENGTHS = ("may", "consistent-with", "suggests", "indicates", "strongly-indicates", "confirms",
             "shows")
#: The part a claim can play when the story is told.
ROLES = ("hook", "context", "result", "control", "limit", "twist", "implication")
#: The events a log may hold.
ACTIONS = ("add", "revise", "adopt", "review", "retire")
#: The folder, inside the notebook, that holds one log per topic.
FOLDER = "claims"
#: Fields a revision may change, for each kind.
REVISABLE = {"claim": ("text", "strength", "for", "against", "role", "doubt", "wording"),
             "background": ("text", "source", "role")}


def log_path(book: Notebook, topic: str) -> Path:
    """Return the file holding a topic's claims log."""
    return book.root / FOLDER / f"{topic}.jsonl"


def is_log(path: Path) -> bool:
    """True when ``path`` is a claims log Maria checks and publishes: ``<topic>.jsonl``."""
    return path.is_file() and path.suffix == ".jsonl" and bool(TOPIC_NAME.fullmatch(path.stem))


def read_log(path: Path, topic: str, known: set[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Read one claims log and check its lines: JSON objects, numbered, chained, hashed, on topic.

    Parameters
    ----------
    path : Path
        The log.
    topic : str
        The topic it must belong to.
    known : set[str] | None
        The notebook's entry IDs; when given, every cited entry must be one of them.

    Returns
    -------
    tuple
        The events read (up to the first line that is not a JSON object), and one sentence
        per problem, naming the line.
    """
    name = f"{FOLDER}/{path.name}"
    if not path.is_file():
        return [], []
    found: list[dict[str, Any]] = []
    problems: list[str] = []
    previous = GENESIS
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"{name}: line {n} is not JSON")
            break
        if not isinstance(event, dict):
            problems.append(f"{name}: line {n} is not a JSON object")
            break
        if event.get("seq") != n:
            problems.append(f"{name}: numbering broken at line {n}")
        if event.get("prev_hash") != previous:
            problems.append(f"{name}: line {n} does not follow the line before it (chain broken)")
        if entry_hash(event) != event.get("hash"):
            problems.append(f"{name}: line {n} does not match its hash (changed after writing)")
        if event.get("topic") != topic:
            problems.append(f"{name}: line {n} belongs to the topic {event.get('topic')!r}")
        if not isinstance(event.get("entries"), int) or isinstance(event.get("entries"), bool) \
                or event["entries"] < 0:
            problems.append(f"{name}: line {n} has no valid entry count")
        if not isinstance(event.get("at"), str) or not isinstance(event.get("author"), str) \
                or not isinstance(event.get("note", ""), str):
            problems.append(f"{name}: line {n} has a time, author or note that is not text")
        if known is not None:
            raw = event.get("changes")
            changes: dict[str, Any] = raw if isinstance(raw, dict) else {}
            for field in ("for", "against"):
                for value in (event.get(field), changes.get(field)):
                    for eid in value if isinstance(value, list) else []:
                        if eid not in known:
                            problems.append(f"{name}: line {n} cites {eid}, which is not in the notebook")
        previous = str(event.get("hash"))
        found.append(event)
    return found, problems


def events(book: Notebook, topic: str) -> list[dict[str, Any]]:
    """Return a topic's claims log, oldest first, refusing a log that does not check out."""
    found, problems = read_log(log_path(book, topic), topic)
    if problems:
        raise JournalError(f"the claims log does not verify ({problems[0]}); run maria verify")
    return found


def _texts(value: Any) -> bool:
    """True when ``value`` is a list of non-empty strings."""
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _apply(state: dict[str, dict[str, Any]], event: dict[str, Any]) -> str | None:
    """
    Check one event against the claims as they stand and, if it is allowed, apply it.

    Returns
    -------
    str or None
        Why the event is not allowed, or None when it was applied.
    """
    action, cid = event.get("action"), event.get("claim")
    if action not in ACTIONS:
        return f"unknown action {action!r}"
    if not isinstance(cid, str):
        return "no claim ID"
    if action == "add":
        kind = event.get("kind")
        if kind not in REVISABLE:
            return f"unknown kind {kind!r}"
        prefix = "B" if kind == "background" else "C"
        expected = f"{prefix}{sum(1 for c in state.values() if c['kind'] == kind) + 1}"
        if cid != expected:
            return f"adds {cid}, but the next {kind} is {expected}"
        if not isinstance(event.get("text"), str) or not event["text"].strip():
            return f"{cid} has no text"
        if event.get("role") is not None and event["role"] not in ROLES:
            return f"{cid} has an unknown role"
        if kind == "claim":
            if event.get("strength") not in STRENGTHS:
                return f"{cid} has an unknown strength"
            if not _texts(event.get("for")) or not event["for"]:
                return f"{cid} cites no supporting entries"
            if not _texts(event.get("against", [])):
                return f"{cid} has a malformed against list"
            if "source" in event:
                return f"{cid} is a claim but has a source"
        else:
            if not isinstance(event.get("source"), str) or not event["source"].strip():
                return f"{cid} is a background fact without a source"
            if set(event) & {"strength", "for", "against", "doubt", "wording"}:
                return f"{cid} is a background fact but has a claim's fields"
        state[cid] = {"id": cid, "kind": kind, "text": event["text"],
                      "strength": event.get("strength"), "for": list(event.get("for") or []),
                      "against": list(event.get("against") or []), "source": event.get("source"),
                      "role": event.get("role"), "doubt": event.get("doubt"),
                      "wording": event.get("wording"), "status": "draft", "adopted_by": None,
                      "reviewed_by": None, "review_note": None, "retired_why": None,
                      "seen": event.get("entries", 0), "events": [event.get("seq")]}
        return None
    claim = state.get(cid)
    if claim is None:
        return f"{action} names {cid}, which was never added"
    if claim["status"] == "retired":
        return f"{action} names {cid}, which is retired"
    if action == "revise":
        changes = event.get("changes")
        if not isinstance(changes, dict) or not changes:
            return f"the revision of {cid} changes nothing"
        if set(changes) - set(REVISABLE[claim["kind"]]):
            return f"the revision of {cid} changes fields a {claim['kind']} cannot have"
        if not isinstance(event.get("why"), str) or not event["why"].strip():
            return f"the revision of {cid} gives no reason"
        if "strength" in changes and changes["strength"] not in STRENGTHS:
            return f"the revision of {cid} sets an unknown strength"
        if "role" in changes and changes["role"] is not None and changes["role"] not in ROLES:
            return f"the revision of {cid} sets an unknown role"
        if "for" in changes and (not _texts(changes["for"]) or not changes["for"]):
            return f"the revision of {cid} leaves it no supporting entries"
        if "against" in changes and not _texts(changes["against"]):
            return f"the revision of {cid} has a malformed against list"
        if "text" in changes and (not isinstance(changes["text"], str) or not changes["text"].strip()):
            return f"the revision of {cid} leaves it no text"
        if "source" in changes and (not isinstance(changes["source"], str)
                                    or not changes["source"].strip()):
            return f"the revision of {cid} leaves it no source"
        claim.update(changes)
        claim["reviewed_by"], claim["review_note"] = None, None
        claim["seen"] = event.get("entries", claim["seen"])
    elif action == "adopt":
        if claim["status"] != "draft":
            return f"adopts {cid}, which is already adopted"
        claim["status"], claim["adopted_by"] = "adopted", event.get("author")
    elif action == "review":
        if claim["status"] != "adopted":
            return f"reviews {cid}, which is not adopted"
        claim["reviewed_by"], claim["review_note"] = event.get("author"), event.get("note")
        claim["seen"] = event.get("entries", claim["seen"])
    else:
        if not isinstance(event.get("why"), str) or not event["why"].strip():
            return f"retires {cid} with no reason"
        claim["status"], claim["retired_why"] = "retired", event["why"]
    claim["events"].append(event.get("seq"))
    return None


def replay(evs: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """
    Rebuild a topic's claims from its events, stopping at the first event the rules refuse.

    Returns
    -------
    tuple
        The claims by ID, and the problems found (at most one, naming the line).
    """
    state: dict[str, dict[str, Any]] = {}
    for n, event in enumerate(evs, start=1):
        problem = _apply(state, event)
        if problem:
            return state, [f"line {n}: {problem}"]
    return state, []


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

    Raises
    ------
    JournalError
        When the topic's log breaks the rules; ``maria verify`` names the line.
    """
    state, problems = replay(events(book, topic))
    if problems:
        raise JournalError(f"{FOLDER}/{topic}.jsonl does not verify ({problems[0]}); run maria verify")
    return state


def _check_topic(book: Notebook, topic: str) -> None:
    if topic not in book.known_topics():
        raise JournalError(f"no such topic: {topic!r}; the notebook's topics are"
                           f" {book.known_topics()}")


def _check_evidence(book: Notebook, topic: str, ids: list[str], label: str) -> None:
    """Refuse an entry that does not exist, is not on the topic, or is a synthesis (checked when written)."""
    entries = book.entries()
    topics = book.topics_of(entries)
    kinds = {e["id"]: e["kind"] for e in entries}
    for eid in ids:
        if eid not in topics:
            raise JournalError(f"{label} names {eid}, which is not an entry in this notebook")
        if kinds.get(eid) == "synthesis":
            raise JournalError(f"{label} names {eid}, a synthesis of the claims themselves, which"
                               " is not evidence for them; cite the entries it rests on")
        if topic not in topics[eid]:
            raise JournalError(f"{label} names {eid}, which is not on the topic {topic!r}; give it"
                               f" the topic first with `maria label {topic} {eid}`")


def _check_fields(strength: str | None, role: str | None) -> None:
    if strength is not None and strength not in STRENGTHS:
        raise JournalError(f"strength must be one of {list(STRENGTHS)}, not {strength!r}")
    if role is not None and role not in ROLES:
        raise JournalError(f"role must be one of {list(ROLES)}, not {role!r}")


def _write(book: Notebook, topic: str,
           make: Callable[[dict[str, dict[str, Any]]], dict[str, Any]]) -> dict[str, Any]:
    """
    Append one event to a topic's log.

    Everything happens under the notebook's write lock: the record is verified, the claims
    are read as they stand, ``make`` builds the event from them (refusing if it is not
    allowed), and the event is checked against the rules once more before it is written, so
    two writers at once can never both act on the same state.
    """
    with book._locked():
        problems = book.verify()
        if problems:
            raise JournalError("the record does not verify, so nothing is written: "
                               + "; ".join(problems))
        _check_topic(book, topic)
        past = events(book, topic)
        state = current(book, topic)
        event = make(state)
        full = {"seq": len(past) + 1, "at": _now(), "topic": topic, **event,
                "entries": len(book.entries()), "prev_hash": past[-1]["hash"] if past else GENESIS}
        problem = _apply(copy.deepcopy(state), full)
        if problem:
            raise JournalError(problem)
        full["hash"] = entry_hash(full)
        path = log_path(book, topic)
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as sink:
            sink.write(json.dumps(full, ensure_ascii=False) + "\n")
        return full


class ClaimChanged(JournalError):
    """A claim changed after it was shown to the person answering, so the answer is not recorded."""


Shown = tuple[int, tuple[str, ...]]


def version(claim: dict[str, Any], newer: list[str] | tuple[str, ...] = ()) -> Shown:
    """
    Return what a person was shown of a claim, for checking an answer against.

    It is the number of the last event in the topic's log that touched the claim, with the
    newer entries on the topic (``stale``) shown beside it: a revision, or new evidence the
    person has not seen, changes it.
    """
    return int(claim["events"][-1]), tuple(newer)


def view(book: Notebook, topic: str) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]],
                                              list[dict[str, Any]]]:
    """Return the claims, their stale lists and the entries, all from one reading."""
    entries = book.entries()
    state = current(book, topic)
    return state, _stale(book, topic, state, entries), entries


def _check_shown(book: Notebook, state: dict[str, dict[str, Any]], topic: str, cid: str,
                 shown: Shown | None) -> None:
    """Refuse with ClaimChanged if the claim, or the evidence beside it, moved on since shown."""
    if shown is None:
        return
    claim = state.get(cid)
    if claim is None or version(claim, _stale(book, topic, state, book.entries()).get(cid, [])) != shown:
        raise ClaimChanged(f"{topic} {cid} changed, or new entries arrived for it, after it was"
                           " shown, so the answer was not recorded")


def _live(state: dict[str, dict[str, Any]], topic: str, cid: str) -> dict[str, Any]:
    """Return a claim that can still be acted on, refusing a missing or retired one."""
    claim = state.get(cid)
    if claim is None:
        raise JournalError(f"the topic {topic!r} has no claim {cid}")
    if claim["status"] == "retired":
        raise JournalError(f"{topic} {cid} is retired ({claim['retired_why']}); add a new claim"
                           " instead")
    return claim


def _next_id(state: dict[str, dict[str, Any]], kind: str) -> str:
    prefix = "B" if kind == "background" else "C"
    return f"{prefix}{sum(1 for c in state.values() if c['kind'] == kind) + 1}"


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
        Entries that count against it, each on the topic.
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

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        _check_evidence(book, topic, supporting, "--for")
        _check_evidence(book, topic, list(against or []), "--against")
        event: dict[str, Any] = {"action": "add", "kind": "claim", "claim": _next_id(state, "claim"),
                                 "author": author, "text": text.strip(), "strength": strength,
                                 "for": list(supporting), "against": list(against or [])}
        for name, value in (("role", role), ("doubt", doubt), ("wording", wording)):
            if value:
                event[name] = value
        return event

    return _write(book, topic, make)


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

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        event: dict[str, Any] = {"action": "add", "kind": "background",
                                 "claim": _next_id(state, "background"), "author": author,
                                 "text": text.strip(), "source": source.strip()}
        if role:
            event["role"] = role
        return event

    return _write(book, topic, make)


def revise(book: Notebook, topic: str, cid: str, author: str, why: str,
           shown: Shown | None = None, **changes: Any) -> dict[str, Any]:
    """
    Change a claim, keeping the old version in the log; any review is cleared.

    Parameters
    ----------
    changes
        Any of ``text``, ``strength``, ``supporting`` (the entries for it), ``against``,
        ``role``, ``doubt`` and ``wording`` for a claim, or ``text``, ``source`` and ``role``
        for a background fact; None leaves a field as it is.
    shown : Shown, optional
        What the person asking for this change was shown (``version``); if the claim, or the
        new evidence beside it, has changed since, the revision is refused with ClaimChanged.
    """
    _check_topic(book, topic)
    if not why.strip():
        raise JournalError("a revision needs a reason (--why)")
    if "supporting" in changes:
        changes["for"] = changes.pop("supporting")
    wanted = {k: v for k, v in changes.items() if v is not None}
    _check_fields(wanted.get("strength"), wanted.get("role"))
    if "for" in wanted and not wanted["for"]:
        raise JournalError("a claim needs evidence: name at least one supporting entry")
    for field in ("text", "source"):
        if field in wanted and not str(wanted[field]).strip():
            raise JournalError(f"--{field} cannot be empty")

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if "for" in wanted:
            _check_evidence(book, topic, wanted["for"], "--for")
        if "against" in wanted:
            _check_evidence(book, topic, wanted["against"], "--against")
        _check_shown(book, state, topic, cid, shown)
        claim = _live(state, topic, cid)
        wrong = set(wanted) - set(REVISABLE[claim["kind"]])
        if wrong:
            raise JournalError(f"{cid} is a {claim['kind']}, which has no "
                               + ", ".join(sorted(f"--{w}" for w in wrong)))
        really = {k: v for k, v in wanted.items() if claim.get(k) != v}
        if not really:
            raise JournalError(f"the revision changes nothing in {cid}")
        return {"action": "revise", "claim": cid, "author": author, "changes": really,
                "why": why.strip()}

    return _write(book, topic, make)


def adopt(book: Notebook, topic: str, cid: str, author: str) -> dict[str, Any]:
    """Adopt a drafted claim, so it can be reviewed, presented and told."""
    _check_topic(book, topic)

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if _live(state, topic, cid)["status"] == "adopted":
            raise JournalError(f"{topic} {cid} is already adopted")
        return {"action": "adopt", "claim": cid, "author": author}

    return _write(book, topic, make)


def review(book: Notebook, topic: str, cid: str, author: str, note: str | None = None,
           shown: Shown | None = None) -> dict[str, Any]:
    """
    Record that a reviewer (a person, or an agent other than the drafter) has reviewed an
    adopted claim as it now stands.

    With ``shown``, what the person was shown (``version``), a claim that has changed since,
    or has new evidence beside it, is refused with ClaimChanged rather than recorded as agreed.
    """
    _check_topic(book, topic)

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        _check_shown(book, state, topic, cid, shown)
        claim = _live(state, topic, cid)
        if claim["status"] != "adopted":
            raise JournalError(f"{topic} {cid} is a draft; it is reviewed once it has been adopted")
        event: dict[str, Any] = {"action": "review", "claim": cid, "author": author}
        if note:
            event["note"] = note
        return event

    return _write(book, topic, make)


def retire(book: Notebook, topic: str, cid: str, author: str, why: str,
           shown: Shown | None = None) -> dict[str, Any]:
    """
    Retire a claim for good, with the reason; it stays in the log and the listing's history.

    With ``shown``, what the person was shown (``version``), a claim that has changed since,
    or has new evidence beside it, is refused with ClaimChanged.
    """
    _check_topic(book, topic)
    if not why.strip():
        raise JournalError("retiring a claim needs a reason (--why)")

    def make(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
        _check_shown(book, state, topic, cid, shown)
        _live(state, topic, cid)
        return {"action": "retire", "claim": cid, "author": author, "why": why.strip()}

    return _write(book, topic, make)


def stale(book: Notebook, topic: str) -> dict[str, list[str]]:
    """
    Return the live claims a newer entry may change, each with those entries.

    An entry is newer than a claim when it was written after the claim was last added,
    revised or reviewed, and it is on the topic, labels an entry onto or off the topic, or
    corrects an entry the claim cites. A synthesis entry (``maria seal``) is never newer: it
    records the claims, it is not evidence about them.
    """
    return _stale(book, topic, current(book, topic), book.entries())


def _stale(book: Notebook, topic: str, state: dict[str, dict[str, Any]],
           entries: list[dict[str, Any]]) -> dict[str, list[str]]:
    """``stale`` for claims and entries already read, so one snapshot gives both."""
    topics = book.topics_of(entries)
    found: dict[str, list[str]] = {}
    for cid, claim in state.items():
        if claim["status"] == "retired":
            continue
        cited = set(claim["for"]) | set(claim["against"])
        newer = [e["id"] for e in entries[claim["seen"]:] if touches(e, topic, cited, topics)]
        if newer:
            found[cid] = newer
    return found


def touches(entry: dict[str, Any], topic: str, cited: set[str],
            topics: dict[str, list[str]]) -> bool:
    """
    True when a newer entry may change a claim on ``topic`` that cites ``cited``.

    It is on the topic, labels an entry onto or off the topic, or corrects a cited entry;
    a synthesis entry never is, since it records the claims rather than adding evidence.

    Parameters
    ----------
    entry : dict[str, Any]
        An entry written after the claim was last added, revised or reviewed.
    topic : str
        The claim's topic.
    cited : set[str]
        The entries the claim cites, for and against.
    topics : dict[str, list[str]]
        Entry ID to topics, as :meth:`maria.journal.Notebook.topics_of` gives them.
    """
    if entry["kind"] == "synthesis":
        return False
    corrects = (entry.get("corrects") or {}).get("id")
    labels = entry.get("labels") or {}
    return (topic in topics[entry["id"]] or corrects in cited
            or (entry["kind"] == "label" and labels.get("topic") == topic))


def verify(book: Notebook) -> list[str]:
    """
    Check every topic's claims log.

    For each file: it is a ``.jsonl`` log named after a topic the notebook has; every line is
    a JSON object naming that topic; the lines are numbered from 1 with no gap, each follows
    the one before it and matches its own hash; every event is allowed by the rules when
    replayed in order; and every entry it cites exists. Anything else in the folder is
    reported, so nothing unchecked is published.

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
    topics = book.known_topics()
    for path in sorted(folder.iterdir()):
        name = f"{FOLDER}/{path.name}"
        if path.name.startswith(".") and path.suffix != ".jsonl":
            continue  # a system file such as .DS_Store; never published either
        if not is_log(path):
            problems.append(f"{name} is not a claims log; {FOLDER}/ holds only <topic>.jsonl files")
            continue
        if path.stem not in topics:
            problems.append(f"{name} is the log of {path.stem!r}, which is not a topic of this notebook")
        found, trouble = read_log(path, path.stem, known)
        problems.extend(trouble)
        if not trouble:
            problems.extend(f"{name}: {p}" for p in replay(found)[1])
    return problems


def as_json(book: Notebook, topic: str, include_retired: bool = False,
            only_stale: bool = False) -> dict[str, Any]:
    """Return a topic's claims for other tools: presentations, study pages and shorts."""
    state = current(book, topic)
    newer = stale(book, topic)
    return {"topic": topic, "notebook": book.header.get("project"),
            "claims": {cid: {k: v for k, v in c.items() if k != "events"}
                       for cid, c in state.items()
                       if (include_retired or c["status"] != "retired")
                       and (not only_stale or cid in newer)},
            "stale": newer}
