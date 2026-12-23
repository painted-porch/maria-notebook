"""
Sealing: a topic's adopted claims, snapshotted into the notebook when the topic is presented
or published.

``maria seal <topic> --for "<occasion>"`` writes one entry of the internal kind ``synthesis``.
It holds, in its ``seals`` record, every adopted claim on the topic exactly as it stands, the
seq and hash of the topic's claims-log line that was last when it was written, and the ID of
the topic's previous synthesis (``supersedes``). A seal is written only when every adopted
claim has been reviewed and no newer entry may change it.

A synthesis entry is sealed into the chain like any other, so it never changes. When the
claims move on (a new entry or a correction makes them stale, they are reviewed again or
revised), the topic is sealed again, and the new synthesis names the one it supersedes. The
viewer shows the newest. ``maria verify`` checks every synthesis against the claims log it
sealed: the line is still there with the same hash, it was the last line when the seal was
written, replaying the log up to it gives exactly the sealed claims, every sealed claim was
reviewed, and ``supersedes`` names the topic's previous synthesis.
"""

from __future__ import annotations

from typing import Any

from maria import claims
from maria.journal import TOPIC_NAME, JournalError, Notebook, add_topics, topic_title

#: The kind of entry a seal writes.
KIND = "synthesis"
#: The entry field holding what a synthesis seals.
FIELD = "seals"
#: The parts of each adopted claim a synthesis seals, in the order they are written.
CLAIM_FIELDS = ("id", "kind", "text", "strength", "for", "against", "source", "role", "doubt",
                "wording", "adopted_by", "reviewed_by", "review_note")


def snapshot(state: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Return the adopted claims of a topic, as a synthesis seals them.

    Parameters
    ----------
    state : dict[str, dict[str, Any]]
        A topic's claims, as :func:`maria.claims.replay` rebuilds them.

    Returns
    -------
    list[dict[str, Any]]
        Each adopted claim or background fact, in the order it was added, with the fields
        in :data:`CLAIM_FIELDS`; drafts and retired claims are left out.
    """
    return [{field: claim[field] for field in CLAIM_FIELDS}
            for claim in state.values() if claim["status"] == "adopted"]


def syntheses(entries: list[dict[str, Any]], topic: str | None = None) -> list[dict[str, Any]]:
    """
    Return the synthesis entries, oldest first.

    Parameters
    ----------
    entries : list[dict[str, Any]]
        The notebook's entries, in the order written.
    topic : str | None
        When given, only the syntheses of this topic.

    Returns
    -------
    list[dict[str, Any]]
        The synthesis entries whose ``seals`` record names the topic (or all of them).
    """
    return [e for e in entries if e.get("kind") == KIND
            and (topic is None or _sealed_topic(e) == topic)]


def _sealed_topic(entry: dict[str, Any]) -> str | None:
    """Return the topic a synthesis entry seals, or None when its record does not say."""
    sealed = entry.get(FIELD)
    topic = sealed.get("topic") if isinstance(sealed, dict) else None
    return topic if isinstance(topic, str) else None


def seal(book: Notebook, topic: str, occasion: str, author: str) -> dict[str, Any]:
    """
    Seal a topic's adopted claims into a synthesis entry, for an occasion.

    Everything happens under the notebook's write lock: the record is verified, the claims
    and the topic's previous synthesis are read, and the entry is written, so no claim can
    change, and no other seal can be written, in between.

    Parameters
    ----------
    book : Notebook
        The notebook.
    topic : str
        A topic the notebook has, with at least one adopted claim.
    occasion : str
        Where the topic is presented or published, such as ``"Lab meeting, 2027-01-12"``.
    author : str
        Who seals it.

    Returns
    -------
    dict[str, Any]
        The synthesis entry as written.

    Raises
    ------
    JournalError
        When the record does not verify, the topic does not exist, it has no adopted claims,
        an adopted claim is waiting for review or has newer entries beside it, the occasion
        is empty, or the notebook has a section whose key is ``seals``.
    """
    occasion = occasion.strip()
    if not occasion:
        raise JournalError('a seal names the occasion: --for "<where the topic is presented'
                           ' or published>"')
    if not author.strip():
        raise JournalError("a seal names who seals it: give --author, or leave it out for the"
                           " notebook's owner")
    with book._locked():
        problems = book.verify()
        if problems:
            raise JournalError("the record does not verify, so nothing is sealed: "
                               + "; ".join(problems)
                               + "; run maria verify, fix what it names, then seal again")
        if FIELD in book.sections:
            raise JournalError(f"this notebook has a section called {book.sections[FIELD]!r},"
                               f" whose field a synthesis uses for what it seals, so its topics"
                               " cannot be sealed")
        entries = book.entries()
        known = book.known_topics(entries)
        if topic not in known:
            raise JournalError(f"no such topic: {topic!r}; the notebook's topics are {known}")
        past = claims.events(book, topic)
        state = claims.current(book, topic)
        sealed = snapshot(state)
        if not sealed:
            raise JournalError(f"{topic} has no adopted claims to seal; adopt the claims that"
                               f" stand (maria claim adopt {topic} C1), have them reviewed, and"
                               " seal again")
        newer = claims._stale(book, topic, state, entries)
        blocked = []
        for claim in sealed:
            if claim["reviewed_by"] is None:
                blocked.append(f"{topic} {claim['id']} is waiting for review")
            elif claim["id"] in newer:
                blocked.append(f"{topic} {claim['id']} has newer entries on the topic"
                               f" ({' '.join(newer[claim['id']])})")
        if blocked:
            raise JournalError("not sealed: " + "; ".join(blocked) + "; review them first"
                               f" (maria review {topic}), then seal again")
        previous = syntheses(entries, topic)
        record = {"topic": topic, "occasion": occasion, "log_seq": past[-1]["seq"],
                  "log_hash": past[-1]["hash"], "claims": sealed,
                  "supersedes": previous[-1]["id"] if previous else None}
        return book._append_locked({"kind": KIND, "title": title(topic, occasion),
                                    FIELD: record, "data": [], "refs": [], "topics": [topic]},
                                   author, verified=True)


#: Every field of a synthesis entry, each required, and nothing else.
ENTRY_FIELDS = ("number", "id", "recorded_at", "author", "kind", "title", FIELD, "data", "refs",
                "topics", "prev_hash", "hash")
#: Every field of a synthesis entry's seals record, each required, and nothing else.
RECORD_FIELDS = ("topic", "occasion", "log_seq", "log_hash", "claims", "supersedes")


def title(topic: str, occasion: str) -> str:
    """Return the title ``seal`` gives a synthesis of ``topic`` for ``occasion``."""
    return f"Synthesis of {topic_title(topic)} for {occasion}"


def _fields(held: dict[str, Any], wanted: tuple[str, ...], what: str) -> str | None:
    """Say which required fields ``held`` lacks, or which it has beyond them, or None."""
    missing = [f for f in wanted if f not in held]
    if missing:
        return f"{what} lacks {', '.join(missing)}"
    extra = sorted(set(held) - set(wanted))
    if extra:
        return f"{what} has fields a seal does not write: {', '.join(extra)}"
    return None


def _malformed(entry: dict[str, Any]) -> str | None:
    """Return how a synthesis entry differs from what ``seal`` writes, or None when it does not."""
    wrong = _fields(entry, ENTRY_FIELDS, "it")
    if wrong:
        return wrong
    for field in ("data", "refs"):
        if entry[field] != []:
            return f"its {field} is not empty"
    if not isinstance(entry["author"], str) or not entry["author"].strip():
        return "it names no author"
    sealed = entry[FIELD]
    if not isinstance(sealed, dict):
        return "it has no seals record"
    wrong = _fields(sealed, RECORD_FIELDS, "its seals record")
    if wrong:
        return wrong
    topic = sealed["topic"]
    if not isinstance(topic, str) or not TOPIC_NAME.fullmatch(topic):
        return f"its topic {topic!r} is not a topic name"
    if entry["topics"] != [topic]:
        return f"its topics are {entry['topics']!r}, not [{topic!r}]"
    occasion = sealed["occasion"]
    if not isinstance(occasion, str) or not occasion.strip():
        return "it names no occasion"
    if occasion != occasion.strip():
        return "its occasion has spaces around it, which seal strips"
    if entry["title"] != title(topic, occasion):
        return f"its title is not {title(topic, occasion)!r}"
    seq = sealed["log_seq"]
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        return "log_seq is not a line number"
    if not isinstance(sealed["log_hash"], str):
        return "log_hash is not a hash"
    held = sealed["claims"]
    if not isinstance(held, list) or not all(isinstance(c, dict) for c in held):
        return "claims is not a list of claims"
    for n, claim in enumerate(held, start=1):
        wrong = _fields(claim, CLAIM_FIELDS, f"sealed claim {n} ({claim.get('id')})")
        if wrong:
            return wrong
    ids = [c["id"] for c in held]
    twice = sorted({str(i) for i in ids if ids.count(i) > 1})
    if twice:
        return f"{', '.join(twice)} is sealed twice"
    supersedes = sealed["supersedes"]
    if supersedes is not None and not isinstance(supersedes, str):
        return "supersedes is neither an entry ID nor null"
    return None


def _differences(sealed: list[dict[str, Any]], expected: list[dict[str, Any]]) -> list[str]:
    """Say how the sealed claims differ from the claims the log gives, claim by claim."""
    held = {str(c["id"]): c for c in sealed}
    wanted = {c["id"]: c for c in expected}
    found = [f"{cid} is sealed but was not adopted" for cid in held if cid not in wanted]
    found += [f"{cid} was adopted but is not sealed" for cid in wanted if cid not in held]
    for cid in held.keys() & wanted.keys():
        changed = [f for f in CLAIM_FIELDS if held[cid][f] != wanted[cid][f]]
        if changed:
            found.append(f"{cid}'s {', '.join(changed)} differ")
    if not found and [c["id"] for c in sealed] != [c["id"] for c in expected]:
        found.append("the claims are out of order")
    return found


class _Replay:
    """
    A topic's claims log replayed forward once, so every seal on the topic costs one pass.

    Seals name lines in the order they were written, so each asks for a line at or after the
    one before; a seal naming an earlier line (only a hand-written one can) starts again.
    """

    def __init__(self, lines: list[dict[str, Any]], problems: list[str]) -> None:
        self.lines = lines
        self.unreadable = problems[0] if problems else None
        self.state: dict[str, dict[str, Any]] = {}
        self.done = 0
        self.trouble: str | None = None

    def upto(self, seq: int) -> tuple[dict[str, dict[str, Any]], str | None]:
        """Return the claims after line ``seq``, or why the log cannot be replayed that far."""
        if seq < self.done:
            self.state, self.done, self.trouble = {}, 0, None
        while self.done < seq and self.trouble is None:
            problem = claims._apply(self.state, self.lines[self.done])
            self.done += 1
            if problem:
                self.trouble = f"line {self.done}: {problem}"
        return self.state, self.trouble


def _named(entries: list[dict[str, Any]], sealed_ids: set[Any]) -> list[str]:
    """Report every label or correction that names a synthesis entry."""
    problems = []
    for entry in entries:
        lab = entry.get("labels") if entry.get("kind") == "label" else None
        named = lab.get("entries") if isinstance(lab, dict) else None
        for target in named if isinstance(named, list) else []:
            if target in sealed_ids:
                problems.append(f"{entry.get('id')}: labels {target}, a synthesis, but a seal belongs"
                                " to exactly the topic it sealed")
        fix = entry.get("corrects") if entry.get("kind") == "correction" else None
        target = fix.get("id") if isinstance(fix, dict) else None
        if target in sealed_ids:
            problems.append(f"{entry.get('id')}: corrects {target}, a synthesis, but a seal is never"
                            " corrected; the claims are sealed again instead")
    return problems


def verify(book: Notebook, entries: list[dict[str, Any]]) -> list[str]:
    """
    Check every synthesis entry against the claims log it sealed, and against the rules of seal.

    Only a synthesis may carry a seals record (unless ``seals`` is one of the notebook's own
    sections, as an older notebook may have), and no label or correction may name one.
    Each synthesis holds exactly the fields seal
    writes, each present, and its title matches its topic and occasion; the topic's claims log
    has a line at ``log_seq`` with exactly ``log_hash``; that line was the last when the
    synthesis was written (its entry count is below the synthesis's number, and the next
    line's is not); replaying the log up to it gives exactly the sealed claims, every field;
    every sealed claim had been reviewed, and none was stale as of the synthesis (no entry
    before it, written since the claim was last reviewed, may change it); and ``supersedes``
    names the topic's previous synthesis, or is null for the first. Each log is replayed once
    however many seals it has. A notebook with no synthesis entries has nothing to check.

    Parameters
    ----------
    book : Notebook
        The notebook.
    entries : list[dict[str, Any]]
        Its entries, in the order written.

    Returns
    -------
    list[str]
        One sentence per problem, naming the entry.
    """
    # A notebook made before seals existed may have a section called Seals, whose entries
    # hold their text under this same field; there it is a section, never a seals record.
    own_section = FIELD in book.sections
    problems = [] if own_section else [
        f"{e.get('id')}: carries a seals record but is a {e.get('kind')}, not a synthesis"
        for e in entries if FIELD in e and e.get("kind") != KIND]
    found = syntheses(entries)
    if not found:
        return problems
    problems += _named(entries, {e.get("id") for e in found})
    topics: dict[str, list[str]] = {}
    last: dict[str, str] = {}
    logs: dict[str, _Replay] = {}
    for index, entry in enumerate(entries):
        if entry.get("kind") == KIND:
            problems.extend(_check(book, entry, index, entries, topics, last, logs))
        add_topics(topics, entry)
    return problems


def _check(book: Notebook, entry: dict[str, Any], index: int, entries: list[dict[str, Any]],
           topics: dict[str, list[str]], last: dict[str, str],
           logs: dict[str, _Replay]) -> list[str]:
    """
    Check one synthesis entry, the ``index``-th, given the topics of the entries before it.

    ``last`` maps each topic to its latest synthesis so far, and ``logs`` holds each topic's
    replay; both are updated.
    """
    eid = str(entry.get("id"))
    topic = _sealed_topic(entry)
    before = last.get(topic) if topic else None
    if topic:
        last[topic] = eid
    wrong = _malformed(entry)
    if wrong or topic is None:
        return [f"{eid}: the synthesis is malformed ({wrong})"]
    problems: list[str] = []
    sealed = entry[FIELD]
    if sealed["supersedes"] != before:
        problems.append(f"{eid}: the synthesis supersedes {sealed['supersedes'] or 'nothing'},"
                        f" but the previous synthesis of {topic} is {before or 'none'}")
    if topic not in logs:
        logs[topic] = _Replay(*claims.read_log(claims.log_path(book, topic), topic))
    log = logs[topic]
    seq, name = sealed["log_seq"], f"{claims.FOLDER}/{topic}.jsonl"
    if log.unreadable:
        return [*problems, f"{eid}: the synthesis cannot be checked, because {name} does not"
                           f" verify ({log.unreadable})"]
    if seq > len(log.lines):
        return [*problems, f"{eid}: the synthesis seals line {seq} of {name}, which the log does"
                           " not have (a line was removed)"]
    line = log.lines[seq - 1]
    if line.get("hash") != sealed["log_hash"]:
        return [*problems, f"{eid}: line {seq} of {name} is not the line the synthesis sealed"
                           " (its hash differs)"]
    number = entry["number"]
    follows = log.lines[seq] if seq < len(log.lines) else None
    if not isinstance(number, int) or line.get("entries", 0) >= number \
            or (follows is not None and follows.get("entries", 0) < number):
        problems.append(f"{eid}: line {seq} of {name} was not the last line of the log when"
                        " the synthesis was written")
    state, trouble = log.upto(seq)
    if trouble:
        return [*problems, f"{eid}: {name} does not replay up to line {seq} ({trouble})"]
    problems.extend(f"{eid}: the sealed claims do not match {name} up to line {seq}: {d}"
                    for d in _differences(sealed["claims"], snapshot(state)))
    problems.extend(f"{eid}: the synthesis seals {c['id']}, which had not been reviewed"
                    for c in sealed["claims"] if c["reviewed_by"] is None)
    for cid, claim in state.items():
        if claim["status"] != "adopted":
            continue
        cited = set(claim["for"]) | set(claim["against"])
        newer = next((entries[i]["id"] for i in range(claim["seen"], index)
                      if claims.touches(entries[i], topic, cited, topics)), None)
        if newer:
            problems.append(f"{eid}: the synthesis seals {cid}, which was stale when sealed"
                            f" ({newer} was written after it was last reviewed)")
    return problems
