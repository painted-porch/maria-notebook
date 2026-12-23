"""
The Maria journal: a lab notebook kept as an append-only chain of entries.

A notebook is a folder:

``notebook.json``
    Who keeps it, for which lab and project, and when it was started.
``entries.jsonl``
    One entry a line, in the order written. Every entry carries the hash of
    the one before it (``prev_hash``) and its own hash over everything it says
    (``hash``), so changing, removing or reordering an entry after the fact
    breaks the chain, and ``verify`` names where.
``anchors.jsonl``
    The head of the chain written down at chosen moments. A chain rebuilt from
    scratch can be internally consistent, so the anchors, kept or published
    somewhere the notebook's keeper cannot quietly change, are what make a
    wholesale rewrite detectable.

The rules of a paper lab notebook are kept in code: entries are numbered and
dated by the tool, not by the writer; nothing is edited or removed; a mistake
is corrected by a new entry that quotes the old words, which the rendered page
shows struck through; an entry's topics (the lines of work it belongs to) are
sealed into it, and an older entry is given a topic only by a label entry
written at the end of the chain; raw data is referenced by its size and SHA-256 so a
file changed afterwards is caught; and an entry that records data names the code that
made it, by repository and commit, or says why there is none.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

#: The ``prev_hash`` of the first entry of every notebook.
GENESIS = "0" * 64

#: The file in a notebook's folder that writers lock while they write, so two at once take turns.
LOCK_NAME = ".maria.lock"
#: Seconds a writer waits for another to finish before giving up.
LOCK_SECONDS = 60.0

#: The sections an entry may hold, in the order a page shows them, and their headings.
SECTIONS: dict[str, str] = {
    "objective": "Objective",
    "materials_methods": "Materials and methods",
    "deviations": "Deviations",
    "observations": "Observations",
    "results": "Results",
    "conclusion": "Conclusion",
    "next_steps": "Next steps",
}
#: Field names an entry already uses, which a notebook's own sections may not take.
RESERVED = ("number", "id", "recorded_at", "author", "kind", "title", "data", "figures", "refs",
            "topics", "code", "no_code", "work_date", "prev_hash", "hash", "corrects", "labels",
            "seals")


def section_keys(headings: list[str]) -> dict[str, str]:
    """
    Turn a notebook's chosen section headings into field keys.

    ``Materials and methods`` becomes ``materials_and_methods``; ``Yield (%)``
    becomes ``yield``.

    Raises
    ------
    JournalError
        When there are no headings, a heading has no letter or digit, two
        headings give the same key, or a key is one an entry already uses.
    """
    if not headings:
        raise JournalError("a notebook needs at least one section")
    keys: dict[str, str] = {}
    for heading in headings:
        name = re.sub(r"[^a-z0-9]+", "_", heading.strip().lower()).strip("_")
        if not name:
            raise JournalError(f"a section heading needs a letter or digit: {heading!r}")
        if name == "title":
            raise JournalError("every entry has a title already; it cannot also be a section")
        if name in RESERVED:
            raise JournalError(f"{heading!r} is reserved: entries already use the field {name!r}")
        if name in keys:
            raise JournalError(f"two sections would both be called {name!r}: {keys[name]!r}"
                               f" and {heading!r} appear twice")
        keys[name] = heading.strip()
    return keys


#: The kinds of entry. ``correction``, ``label`` and ``synthesis`` are written by their own commands.
KINDS = ("experiment", "observation", "plan", "note", "correction", "label", "synthesis")
#: Kinds written with ``add``.
ADD_KINDS = ("experiment", "observation", "plan", "note")
#: The start of a fenced code block, as Markdown (CommonMark) defines it: at most three spaces,
#: then three or more backticks or tildes; a backtick fence's info string has no backtick, so
#: "```x``` is the command" is inline code. It closes on a line of at least as many of the same.
FENCE_OPEN = re.compile(r" {0,3}(`{3,}(?![^`]*`)|~{3,})")
#: A heading line, as Markdown (CommonMark) defines it: at most three spaces, one to six #
#: characters, then a space (or the end of the line). Group 1 is the #s, group 2 the text.
HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
#: A topic's name: lowercase words joined by hyphens, such as ``cell-culture``.
TOPIC_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def topic_title(topic: str) -> str:
    """Return a topic's name as a page shows it: ``cell-culture`` reads ``Cell culture``."""
    return topic.replace("-", " ").capitalize()


class JournalError(ValueError):
    """A request the journal refuses, because it would break the record."""


def _now() -> str:
    """Return the current time in UTC, to the microsecond."""
    return datetime.now(UTC).isoformat()


def _canonical(value: Any) -> bytes:
    """Serialise a value the same way every time, for hashing."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def entry_hash(entry: dict[str, Any]) -> str:
    """
    Return the hash of an entry over every field except ``hash`` itself.

    Parameters
    ----------
    entry : dict[str, Any]
        One entry.

    Returns
    -------
    str
        SHA-256 in hex.
    """
    body = {key: value for key, value in entry.items() if key != "hash"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def file_print(path: Path) -> dict[str, Any]:
    """
    Return a data file's fingerprint: where it is, its size and its SHA-256.

    Parameters
    ----------
    path : Path
        The file.

    Returns
    -------
    dict[str, Any]
        ``path`` (absolute), ``bytes`` and ``sha256``.

    Raises
    ------
    JournalError
        When the file does not exist.
    """
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise JournalError(f"no such data file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def parse_markdown(text: str, sections: dict[str, str] | None = None) -> dict[str, str]:
    """
    Read an entry written as Markdown: a ``#`` title, then ``##`` sections.

    Parameters
    ----------
    text : str
        The entry.
    sections : dict[str, str] | None
        The notebook's sections (key to heading); :data:`SECTIONS` when None.

    Returns
    -------
    dict[str, str]
        ``title`` and each section given.

    Raises
    ------
    JournalError
        When there is no title, a heading the journal does not know, or
        text between the title and the first section (it would be lost).
    """
    known = SECTIONS if sections is None else sections
    by_heading = {heading.lower(): key for key, heading in known.items()}
    fields: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []

    def close() -> None:
        if current is not None:
            fields[current] = "\n".join(lines).strip()

    fence = ""
    for line in text.splitlines():
        opening = FENCE_OPEN.match(line)
        if fence or opening:
            # Inside a fenced code block every line is text, even one that looks like a heading.
            if not fence:
                fence = opening.group(1) if opening else ""
            elif re.fullmatch(rf" {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}\s*", line):
                fence = ""
            if current is None:
                raise JournalError("text before the first section would be lost: a code block;"
                                   " put it under a '## ' heading, one of"
                                   f" {list(known.values())}")
            lines.append(line)
        elif (head := HEADING.match(line)) and len(head.group(1)) == 1 and current is None \
                and "title" not in fields:
            fields["title"] = (head.group(2) or "").strip()
        elif head and len(head.group(1)) == 2:
            name = (head.group(2) or "").strip()
            if "title" not in fields:
                raise JournalError("an entry needs a '# Title' line before its first section")
            if name.lower() not in by_heading:
                raise JournalError(f"unknown section heading: {name!r};"
                                   f" use one of {list(known.values())}")
            close()
            key = by_heading[name.lower()]
            if key in fields:
                raise JournalError(f"the section {name!r} is written twice; the second would replace"
                                   " the first, so put everything under one heading")
            current, lines = key, []
        elif head and (head.group(2) or "").strip().lower() in by_heading:
            raise JournalError(f"{line.strip()!r} uses the wrong heading level for a section:"
                               f" write it as '## {(head.group(2) or '').strip()}'")
        elif current is not None:
            lines.append(line)
        elif line.strip():
            raise JournalError(f"text before the first section would be lost: {line.strip()!r};"
                               " put it under a '## ' heading, one of"
                               f" {list(known.values())}")
    if fence:
        raise JournalError(f"a code block opened with {fence} was never closed, so every section"
                           " after it would be swallowed; close it with a matching line")
    close()
    if not fields.get("title"):
        raise JournalError("an entry needs a '# Title' line")
    return fields


class Notebook:
    """
    One lab notebook in a folder.

    Parameters
    ----------
    root : Path
        The notebook's folder, which must already hold ``notebook.json``.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.header_path = self.root / "notebook.json"
        self.entries_path = self.root / "entries.jsonl"
        self.anchors_path = self.root / "anchors.jsonl"
        if not self.header_path.is_file():
            raise JournalError(f"no notebook in {self.root}")
        self.header: dict[str, Any] = json.loads(self.header_path.read_text())

    @classmethod
    def create(cls, root: Path, owner: str, lab: str, project: str,
               sections: list[str] | None = None) -> Notebook:
        """
        Start a new notebook.

        Parameters
        ----------
        root : Path
            An empty or new folder.
        owner, lab, project : str
            Who keeps it, where, and for what.
        sections : list[str] | None
            The headings an entry may have, in the order pages show them;
            the standard seven (:data:`SECTIONS`) when None. They are fixed
            for the life of the notebook.

        Returns
        -------
        Notebook

        Raises
        ------
        JournalError
            When the folder already holds a notebook, or the sections are not
            usable (see :func:`section_keys`).
        """
        root = Path(root)
        chosen = section_keys(sections) if sections is not None else None
        if (root / "notebook.json").exists():
            raise JournalError(f"{root} already holds a notebook")
        root.mkdir(parents=True, exist_ok=True)
        header: dict[str, Any] = {"owner": owner, "lab": lab, "project": project,
                                  "started": _now(), "format": "maria/1"}
        if chosen is not None:
            header["sections"] = chosen
        (root / "notebook.json").write_text(json.dumps(header, indent=1) + "\n")
        (root / "entries.jsonl").touch()
        return cls(root)

    @property
    def sections(self) -> dict[str, str]:
        """The notebook's sections, key to heading, in the order pages show them."""
        chosen = self.header.get("sections")
        return dict(chosen) if chosen else dict(SECTIONS)

    # -- reading ---------------------------------------------------------------

    def entries(self) -> list[dict[str, Any]]:
        """Return every entry in the order written."""
        return [json.loads(line) for line in self.entries_path.read_text().splitlines()
                if line.strip()]

    def anchors(self) -> list[dict[str, Any]]:
        """Return every anchor written so far."""
        if not self.anchors_path.is_file():
            return []
        return [json.loads(line) for line in self.anchors_path.read_text().splitlines()
                if line.strip()]

    def missing_data(self) -> list[str]:
        """Return the raw data files the entries name that are not on this machine."""
        return [d["path"] for e in self.entries() for d in e.get("data") or []
                if not Path(d["path"]).is_file()]

    def verify(self, require_data: bool = True) -> list[str]:
        """
        Check the whole record.

        Parameters
        ----------
        require_data : bool
            When False, a raw data file that is not on this machine is passed
            over instead of reported (as on a copy of the notebook that left the
            keeper's machine without its data); :meth:`missing_data` lists them.
            A data file that is present and changed is reported either way.

        Returns
        -------
        list[str]
            One sentence for each problem found; empty when the chain is whole,
            every entry's hash matches its words, numbering has no gap, every
            attached file is unchanged, and every anchor still matches.
        """
        problems: list[str] = []
        entries = self.entries()
        previous = GENESIS
        for n, entry in enumerate(entries, start=1):
            label = entry.get("id", f"line {n}")
            if entry.get("number") != n or entry.get("id") != f"M-{n:04d}":
                problems.append(f"{label}: numbering broken at line {n}")
            if entry.get("prev_hash") != previous:
                problems.append(f"{label}: does not follow the entry before it (chain broken)")
            if entry_hash(entry) != entry.get("hash"):
                problems.append(f"{label}: its words do not match its hash (changed after writing)")
            for fig in entry.get("figures") or []:
                held = self.root / fig["file"]
                if not held.is_file():
                    problems.append(f"{label}: figure missing: {fig['file']}")
                elif file_print(held)["sha256"] != fig["sha256"]:
                    problems.append(f"{label}: figure changed since it was recorded: {fig['file']}")
            for data in entry.get("data") or []:
                path = Path(data["path"])
                if not path.is_file():
                    if require_data:
                        problems.append(f"{label}: data file missing: {path}")
                elif file_print(path)["sha256"] != data["sha256"]:
                    problems.append(f"{label}: data file changed since it was recorded: {path}")
            previous = str(entry.get("hash"))
        by_number = {entry.get("number"): entry for entry in entries}
        for anchor in self.anchors():
            held = by_number.get(anchor["entries"])
            if held is None or held.get("hash") != anchor["head"]:
                problems.append(f"anchor of {anchor['at']} no longer matches entry"
                                f" {anchor['entries']} (the chain was rewritten)")
        from maria.claims import verify as verify_claims  # maria.claims imports this module
        from maria.seal import verify as verify_seals  # so does maria.seal

        return problems + verify_claims(self) + verify_seals(self, entries)

    def topics_of(self, entries: list[dict[str, Any]] | None = None) -> dict[str, list[str]]:
        """
        Return every entry's topics: those sealed into it, with the labels written since applied.

        Parameters
        ----------
        entries : list[dict[str, Any]] | None
            The entries to read, in the order written; the notebook's when None.

        Returns
        -------
        dict[str, list[str]]
            Entry id to its topics, in the order each was given.
        """
        topics: dict[str, list[str]] = {}
        for e in self.entries() if entries is None else entries:
            add_topics(topics, e)
        return topics

    def known_topics(self, entries: list[dict[str, Any]] | None = None) -> list[str]:
        """Return every topic ever started in the notebook, in the order they were started."""
        seen: list[str] = []
        for e in self.entries() if entries is None else entries:
            named = list(e.get("topics") or []) + ([e["labels"]["topic"]] if e["kind"] == "label" else [])
            seen += [t for t in named if t not in seen]
        return seen

    def contents(self, topic: str | None = None) -> list[dict[str, Any]]:
        """
        Return the table of contents: number, id, date, kind, title and topics of every entry.

        Parameters
        ----------
        topic : str | None
            When given, only the entries that have this topic.
        """
        entries = self.entries()
        topics = self.topics_of(entries)
        return [{"id": e["id"], "number": e["number"], "recorded_at": e["recorded_at"],
                 "kind": e["kind"], "title": e["title"], "topics": topics[e["id"]]}
                for e in entries if topic is None or topic in topics[e["id"]]]

    # -- writing ---------------------------------------------------------------

    @contextmanager
    def _locked(self, wait_seconds: float = LOCK_SECONDS) -> Iterator[None]:
        """
        Hold the notebook's write lock: no other writer, in this process or another, writes meanwhile.

        Every write reads the end of the chain and then adds to it; two writers doing that at the
        same moment would both chain onto the same entry. Holding this lock from the read to the
        write makes the second writer wait and then chain onto the first one's entry.

        Raises
        ------
        JournalError
            When another writer has held the lock for longer than ``wait_seconds``.
        """
        with (self.root / LOCK_NAME).open("a") as handle:
            give_up = time.monotonic() + wait_seconds
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > give_up:
                        raise JournalError(f"another writer has held {self.root / LOCK_NAME} for over "
                                           f"{wait_seconds:g} seconds; nothing was written") from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _append(self, fields: dict[str, Any], author: str) -> dict[str, Any]:
        with self._locked():
            return self._append_locked(fields, author)

    def _append_locked(self, fields: dict[str, Any], author: str,
                       verified: bool = False) -> dict[str, Any]:
        """
        Write one entry at the end of the chain; the caller holds the write lock.

        Parameters
        ----------
        fields : dict[str, Any]
            Everything the entry says except its number, ID, time, author and hashes.
        author : str
            Who writes it.
        verified : bool
            True when the caller has verified the record under the same lock, so it is not
            verified twice.
        """
        problems = [] if verified else self.verify()
        if problems:
            raise JournalError("the record does not verify, so nothing is added: "
                               + "; ".join(problems))
        entries = self.entries()
        number = len(entries) + 1
        entry = {"number": number, "id": f"M-{number:04d}", "recorded_at": _now(),
                 "author": author, **fields,
                 "prev_hash": entries[-1]["hash"] if entries else GENESIS}
        entry["hash"] = entry_hash(entry)
        with self.entries_path.open("a") as sink:
            sink.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def add(self, fields: dict[str, Any], author: str, kind: str = "experiment",
            data: list[Path] | None = None, refs: list[str] | None = None,
            work_date: str | None = None,
            figures: list[tuple[Path, str]] | None = None,
            topics: list[str] | None = None,
            new_topics: list[str] | None = None,
            code: list[Path] | None = None,
            no_code: str | None = None) -> dict[str, Any]:
        """
        Write a new entry at the end of the notebook.

        Parameters
        ----------
        fields : dict[str, Any]
            ``title`` and any of the notebook's :attr:`sections`.
        author : str
            Who writes it.
        kind : str
            One of :data:`KINDS` other than ``correction``.
        data : list[Path] | None
            Raw data files to record by fingerprint.
        refs : list[str] | None
            Ids of earlier entries this one builds on.
        work_date : str | None
            When the work itself was done, if not now. The tool still stamps
            when the entry was written.
        figures : list[tuple[Path, str]] | None
            Files to show with the entry (a page such as an interactive plot, a picture,
            a film, a data file), each with a caption. They are copied into
            the notebook's ``figures/`` folder under their hash, so the record
            holds them and a later change is caught.
        topics : list[str] | None
            Topics already in the notebook that this entry belongs to.
        new_topics : list[str] | None
            Topics this entry starts. When neither is given, the entry takes
            the topics of the entries it refers to.
        code : list[Path] | None
            Files or folders of the code that made the data, each recorded by
            its repository, commit and path (see :func:`maria.code.code_print`).
        no_code : str | None
            Why no code made the data, such as a file downloaded by hand. An
            entry with ``data`` needs ``code`` or this, not both.

        Returns
        -------
        dict[str, Any]
            The entry as written.

        Raises
        ------
        JournalError
            When the title is missing, a field or kind is unknown, a reference
            names no earlier entry, a topic is unknown or starts twice or is
            badly named, data comes with neither code nor a reason for none,
            the code is not committed, or the record does not verify.
        """
        if not str(fields.get("title") or "").strip():
            raise JournalError("an entry needs a title")
        unknown = set(fields) - {"title", *self.sections}
        if unknown:
            raise JournalError(f"unknown fields: {sorted(unknown)}")
        if kind not in ADD_KINDS:
            raise JournalError(f"kind must be one of {list(ADD_KINDS)}")
        entries = self.entries()
        known = {e["id"] for e in entries}
        missing = [ref for ref in refs or [] if ref not in known]
        if missing:
            raise JournalError(f"references to entries that do not exist: {missing}")
        chosen = self._check_topics(entries, list(topics or []), list(new_topics or []))
        made = self._code_records(list(data or []), list(code or []), no_code)
        if not topics and not new_topics:
            held = self.topics_of(entries)
            chosen = list(dict.fromkeys(t for ref in refs or [] for t in held[ref]))
        record: dict[str, Any] = {"kind": kind, **fields,
                                  "data": [file_print(p) for p in data or []],
                                  "figures": [self._keep(path, caption)
                                              for path, caption in figures or []],
                                  "refs": list(refs or []), "topics": chosen, "code": made}
        if no_code is not None:
            record["no_code"] = no_code.strip()
        if work_date:
            record["work_date"] = work_date
        return self._append(record, author)

    @staticmethod
    def _code_records(data: list[Path], code: list[Path], no_code: str | None) -> list[dict[str, Any]]:
        """Refuse data without its code or a reason for none; return the code's records."""
        from maria.code import code_print  # maria.code raises this module's JournalError

        if code and no_code is not None:
            raise JournalError("give the code (--code) or a reason there is none (--no-code), not both")
        if no_code is not None and not no_code.strip():
            raise JournalError("--no-code needs a reason, such as 'downloaded from the vendor by hand'")
        if data and not code and no_code is None:
            raise JournalError("an entry that records data names the code that made it: give --code"
                               " with the script or folder (committed and pushed), or --no-code and"
                               " the reason no code made it")
        return [code_print(p) for p in code]

    def _check_topics(self, entries: list[dict[str, Any]], topics: list[str],
                      new_topics: list[str], start_hint: str = "--new-topic") -> list[str]:
        """Refuse an unknown topic, a topic started twice, or a badly named new one; return them all."""
        known = self.known_topics(entries)
        unknown = [t for t in topics if t not in known]
        if unknown:
            raise JournalError(f"no such topic: {unknown}; the notebook's topics are {known}"
                               f" (start a new one with {start_hint})")
        started = [t for t in new_topics if t in known]
        if started:
            raise JournalError(f"topic already started: {started}; name it with --topic")
        bad = [t for t in new_topics if not TOPIC_NAME.fullmatch(t)]
        if bad:
            raise JournalError(f"a topic name is lowercase words joined by hyphens, such as"
                               f" 'cell-culture'; not {bad}")
        return list(dict.fromkeys(topics + new_topics))

    def label(self, topic: str, ids: list[str], author: str, new: bool = False,
              remove: bool = False) -> dict[str, Any]:
        """
        Give earlier entries a topic, or take one off, by writing a label entry at the end.

        The labelled entries are not touched: a label is a new sealed entry that
        names them, so who labelled what, and when, stays in the record.

        Parameters
        ----------
        topic : str
            The topic.
        ids : list[str]
            The entries it is given to or taken from.
        author : str
            Who labels them.
        new : bool
            True when this label starts the topic.
        remove : bool
            True to take the topic off instead.

        Returns
        -------
        dict[str, Any]
            The label entry.

        Raises
        ------
        JournalError
            When an entry does not exist or is a synthesis, the topic is unknown
            (or already started, with ``new``), or a removal names an entry without it.
        """
        with self._locked():
            entries = self.entries()
            if not ids:
                raise JournalError("a label names at least one entry")
            known = {e["id"] for e in entries}
            missing = [i for i in ids if i not in known]
            if missing:
                raise JournalError(f"no such entries: {missing}")
            sealed = [e["id"] for e in entries if e["id"] in ids and e["kind"] == "synthesis"]
            if sealed:
                raise JournalError(f"{', '.join(sealed)} {'is a synthesis' if len(sealed) == 1 else 'are syntheses'},"
                                   " and a seal belongs to exactly the topic it sealed: the chain"
                                   " of seals that supersede each other depends on it, so its"
                                   " topics are never added or taken off. Label the other entries"
                                   " without it")
            self._check_topics(entries, [] if new else [topic], [topic] if new else [],
                               start_hint="--new")
            held = self.topics_of(entries)
            if remove:
                without = [i for i in ids if topic not in held[i]]
                if without:
                    raise JournalError(f"{without} do not have the topic {topic!r}")
            ids = list(dict.fromkeys(ids))
            n = len(ids)
            title = (f"Topic {topic!r} {'taken off' if remove else 'given to'} {n} earlier"
                     f" entr{'y' if n == 1 else 'ies'}")
            return self._append_locked({"kind": "label", "title": title,
                                        "labels": {"topic": topic, "entries": ids, "remove": remove},
                                        "data": [], "refs": [], "topics": []}, author)

    def _keep(self, path: Path, caption: str) -> dict[str, Any]:
        """Copy a figure into the notebook under its hash and return its record."""
        printed = file_print(path)
        folder = self.root / "figures"
        folder.mkdir(exist_ok=True)
        name = f"{printed['sha256'][:12]}-{Path(printed['path']).name}"
        target = folder / name
        if not target.exists():
            shutil.copyfile(printed["path"], target)
        return {"file": f"figures/{name}", "name": Path(printed["path"]).name,
                "bytes": printed["bytes"], "sha256": printed["sha256"], "caption": caption}

    def correct(self, target: str, field: str, was: str, now: str, why: str,
                author: str) -> dict[str, Any]:
        """
        Correct an earlier entry without touching it.

        Parameters
        ----------
        target : str
            The id of the entry corrected.
        field : str
            Which of its fields.
        was : str
            The words being corrected, exactly as they stand.
        now : str
            What they should say.
        why : str
            The reason, in a sentence.
        author : str
            Who corrects it.

        Returns
        -------
        dict[str, Any]
            The correction entry.

        Raises
        ------
        JournalError
            When the entry or field does not exist, ``was`` is empty, not in it,
            in it more than once, or overlaps words an earlier correction changed.
        """
        if not was:
            raise JournalError("--was is empty: quote the exact words being corrected")
        if not why.strip():
            raise JournalError("a correction needs a reason")
        with self._locked():
            entries = self.entries()
            found = next((e for e in entries if e["id"] == target), None)
            if found is None:
                raise JournalError(f"no entry {target}")
            if found["kind"] == "synthesis":
                raise JournalError(f"{target} is a synthesis, a seal of the claims as they stood,"
                                   " and is never corrected; revise or review the claims and seal"
                                   " again (maria seal), and the new synthesis supersedes it")
            text = str(found.get(field) or "")
            times = text.count(was)
            if times == 0:
                raise JournalError(f"{target}'s {field} does not contain {was!r}")
            if times > 1:
                raise JournalError(f"{was!r} appears {times} times in {target}'s {field}: quote"
                                   " enough of the surrounding words to pick out the one being"
                                   " corrected")
            start = text.index(was)
            for earlier in entries:
                c = earlier.get("corrects") or {}
                if earlier["kind"] != "correction" or c.get("id") != target or c.get("field") != field:
                    continue
                spans = [(i, i + len(c["was"])) for i in range(len(text)) if text.startswith(c["was"], i)]
                if any(a < start + len(was) and start < b for a, b in spans):
                    raise JournalError(f"{target}'s {field} is already corrected there by"
                                       f" {earlier['id']} ({c['was']!r} to {c['now']!r}); a second"
                                       " correction of the same words is refused. If that"
                                       f" correction is wrong, add a note with --ref {earlier['id']}")
            return self._append_locked({"kind": "correction", "title": f"Correction to {target}",
                                        "corrects": {"id": target, "field": field, "was": was,
                                                     "now": now, "why": why},
                                        "data": [], "refs": [target],
                                        "topics": self.topics_of(entries)[target]}, author)

    def anchor(self) -> dict[str, Any]:
        """
        Write down the head of the chain, to be kept or published outside the notebook.

        Returns
        -------
        dict[str, Any]
            ``at``, ``entries`` (how many) and ``head`` (the last entry's hash).
        """
        with self._locked():
            problems = self.verify()
            if problems:
                raise JournalError("the record does not verify: " + "; ".join(problems))
            entries = self.entries()
            mark = {"at": _now(), "entries": len(entries),
                    "head": entries[-1]["hash"] if entries else GENESIS}
            with self.anchors_path.open("a") as sink:
                sink.write(json.dumps(mark) + "\n")
            return mark

    # -- reading as a person ---------------------------------------------------

    def render(self) -> str:
        """
        Return the notebook as one Markdown page: identification, contents, then every entry.

        Corrected words are shown struck through, with the correction beside them.
        """
        entries = self.entries()
        fixes: dict[str, list[dict[str, Any]]] = {}
        for e in entries:
            if e["kind"] == "correction":
                fixes.setdefault(e["corrects"]["id"], []).append(e)
        h = self.header
        out = [f"# Lab notebook: {h['project']}", "",
               f"Kept by {h['owner']}, {h['lab']}. Started {h['started'][:10]}.", ""]
        if entries:
            out.append(f"Entries M-0001 to {entries[-1]['id']}, {entries[0]['recorded_at'][:10]}"
                       f" to {entries[-1]['recorded_at'][:10]}.")
        problems = self.verify()
        out += ["", "**Integrity:** " + ("the chain verifies." if not problems
                                          else "DOES NOT VERIFY: " + "; ".join(problems)), "",
                "## Contents", "", "| Entry | Written | Kind | Title |", "| --- | --- | --- | --- |"]
        out += [f"| {e['id']} | {e['recorded_at'][:16].replace('T', ' ')} UTC | {e['kind']} |"
                f" {e['title']} |" for e in entries]
        topics = self.topics_of(entries)
        for e in entries:
            out += ["", f"## {e['id']}: {e['title']}", "",
                    f"Written {e['recorded_at'][:19].replace('T', ' ')} UTC by {e['author']}."
                    + (f" Work done {e['work_date']}." if e.get("work_date") else "")
                    + f" Kind: {e['kind']}."
                    + (f" Topics: {', '.join(topics[e['id']])}." if topics[e["id"]] else "")
                    + (f" Builds on {', '.join(e['refs'])}." if e.get("refs") and e["kind"] != "correction" else "")]
            if e["kind"] == "label":
                lab = e["labels"]
                out += ["", f"Topic {lab['topic']} {'taken off' if lab['remove'] else 'given to'}:"
                        f" {', '.join(lab['entries'])}."]
            if e["kind"] == "synthesis":
                out += _render_synthesis(e)
            if e["kind"] == "correction":
                c = e["corrects"]
                out += ["", f"In {c['id']}, {self.sections.get(c['field'], c['field']).lower()}:"
                        f" ~~{c['was']}~~ {c['now']}. Reason: {c['why']}"]
            for key, heading in self.sections.items():
                if e.get(key):
                    # Each correction marks the original words with a placeholder first, so a later
                    # correction can never match words an earlier one put in (as the viewer does).
                    text = str(e[key])
                    marks: dict[str, str] = {}
                    for fix in fixes.get(e["id"], []):
                        c = fix["corrects"]
                        if c["field"] == key and c["was"] in text:
                            mark = chr(0xE100 + len(marks))  # one private-use character: no digit or letter to match
                            marks[mark] = (f"~~{c['was']}~~ {c['now']}"
                                           f" (corrected in {fix['id']})")
                            text = text.replace(c["was"], mark)
                    for mark, shown in marks.items():
                        text = text.replace(mark, shown)
                    out += ["", f"### {heading}", "", text]
            if e.get("code") or e.get("no_code"):
                out += ["", "### Code", ""] + [
                    f"- {c['repo']} at commit `{c['commit']}`, `{c['path']}`" for c in e.get("code") or []
                ] + ([f"- No code: {e['no_code']}"] if e.get("no_code") else [])
            if e.get("data"):
                out += ["", "### Data", ""] + [
                    f"- `{d['path']}`: {d['bytes']:,} bytes, SHA-256 `{d['sha256'][:16]}...`"
                    for d in e["data"]]
            out += ["", f"<sub>hash {e['hash'][:16]}... follows {e['prev_hash'][:16]}...</sub>"]
        return "\n".join(out) + "\n"


def add_topics(topics: dict[str, list[str]], entry: dict[str, Any]) -> None:
    """
    Record one more entry's topics, and apply it if it is a label, as :meth:`Notebook.topics_of` does.

    Parameters
    ----------
    topics : dict[str, list[str]]
        Entry ID to topics for the entries before ``entry``; updated in place.
    entry : dict[str, Any]
        The next entry in the order written.
    """
    topics[entry["id"]] = list(entry.get("topics") or [])
    if entry["kind"] == "label":
        lab = entry["labels"]
        for target in lab["entries"]:
            held = topics.setdefault(target, [])
            if lab["remove"]:
                topics[target] = [t for t in held if t != lab["topic"]]
            elif lab["topic"] not in held:
                held.append(lab["topic"])


def _ids(value: Any) -> str:
    """Show a sealed list of entry IDs, or whatever a malformed record holds instead."""
    return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def _render_synthesis(entry: dict[str, Any]) -> list[str]:
    """Return the Markdown lines that show what a synthesis entry sealed."""
    sealed = entry.get("seals")
    if not isinstance(sealed, dict) or not isinstance(sealed.get("claims"), list):
        return ["", "This synthesis has no readable seal; run maria verify."]
    out = ["", f"Seals the adopted claims on {sealed.get('topic')} as they stood at line"
               f" {sealed.get('log_seq')} of claims/{sealed.get('topic')}.jsonl, for"
               f" {sealed.get('occasion')}."
               + (f" Supersedes {sealed['supersedes']}." if sealed.get("supersedes") else ""), ""]
    for c in sealed["claims"]:
        if not isinstance(c, dict):
            continue
        if c.get("kind") == "background":
            level, evidence = "background", f"source: {c.get('source')}"
        else:
            level = str(c.get("strength"))
            evidence = "for " + _ids(c.get("for")) + (
                "; against " + _ids(c["against"]) if c.get("against") else "")
        out.append(f"- {c.get('id')} ({level}): {c.get('text')} ({evidence}; reviewed by"
                   f" {c.get('reviewed_by')})")
    return out


def find_notebook(start: Path) -> Notebook:
    """Return the notebook in ``start`` or the nearest folder above it."""
    for folder in [Path(start).resolve(), *Path(start).resolve().parents]:
        if (folder / "notebook.json").is_file():
            return Notebook(folder)
    raise JournalError(f"no notebook in {start} or above it")

