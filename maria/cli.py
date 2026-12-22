"""
The ``maria`` command line.

Usage::

    maria init <folder> --owner NAME --lab LAB --project PROJECT [--sections HEADING ...]
    maria [--notebook FOLDER] add ENTRY.md [--kind plan] [--data FILE ...] [--ref M-0001 ...]
          [--work-date 2026-12-07] [--author NAME] [--figure FILE "caption" ...]
          [--topic TOPIC ...] [--new-topic TOPIC ...]
    maria [--notebook FOLDER] label TOPIC M-0001..M-0012 M-0020 ... [--new] [--remove]
    maria [--notebook FOLDER] topics
    maria [--notebook FOLDER] correct M-0003 --field observations --was "..." --now "..." --why "..."
    maria [--notebook FOLDER] verify [--without-data] [--bucket]
    maria [--notebook FOLDER] toc [--topic TOPIC]
    maria [--notebook FOLDER] render [--out notebook.md]
    maria [--notebook FOLDER] anchor
    maria [--notebook FOLDER] seal TOPIC --for "OCCASION" [--author NAME]
    maria [--notebook FOLDER] site [--out FOLDER] [--without-data]
    maria [--notebook FOLDER] serve [--port 8792]
    maria [--notebook FOLDER] publish [--anchor] [--no-deploy]
    maria [--notebook FOLDER] deploy
    maria [--notebook FOLDER] store

``--without-data`` is for a copy of the notebook away from the keeper's machine
(a clone, a hosting service's build): raw data files that are not there are
counted and reported as not checked instead of failing verification.

An entry added without ``--topic`` or ``--new-topic`` takes the topics of the
entries it refers to. ``label`` gives earlier entries a topic (or, with
``--remove``, takes it off) by writing a label entry; ``M-0001..M-0012`` names
a run of entries.

Without ``--notebook`` the notebook is the one in the current folder or above it.
``publish`` also uploads the viewer when the notebook's ``hosting.json`` names a ``worker``
(see :mod:`maria.deploy`); ``deploy`` uploads it alone. The first upload
creates the Cloudflare Worker that serves it. When ``hosting.json`` names
``storage``, ``publish`` also copies the raw data files the storage lacks
(see :mod:`maria.store`); ``store`` copies them alone, and ``verify --bucket``
reads every copy back and checks it against the record.

Exit status: 0 done, 1 the record (or, with ``--bucket``, a stored copy) does
not verify, 2 the request was refused, 3 the record was pushed but the viewer
was not uploaded (run ``deploy`` again), 4 the record was pushed and the viewer
uploaded but the data was not all copied (run ``store`` again), 5 the record was pushed
but neither the viewer was uploaded nor the data all copied (run ``deploy`` and ``store``).
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import sys
from pathlib import Path
from typing import Any

from maria import __version__, claims, deploy, publish, review, seal, site, store
from maria.journal import ADD_KINDS, JournalError, Notebook, find_notebook, parse_markdown


def entry_ids(items: list[str]) -> list[str]:
    """
    Read entry ids, where ``M-0001..M-0012`` names every entry from the first to the last.

    Raises
    ------
    JournalError
        When an item is not an id or a run of ids.
    """
    ids: list[str] = []
    for item in items:
        first, _, last = item.partition("..")
        try:
            lo = int(first.removeprefix("M-"))
            hi = int(last.removeprefix("M-")) if last else lo
        except ValueError:
            raise JournalError(f"not an entry or a run of entries: {item!r}") from None
        if not first.startswith("M-") or (last and not last.startswith("M-")) or hi < lo:
            raise JournalError(f"not an entry or a run of entries: {item!r}")
        ids += [f"M-{n:04d}" for n in range(lo, hi + 1)]
    return ids


def _storage(book: Notebook) -> tuple[dict[str, Any], store.Storage]:
    """Return the notebook's hosting settings and its data storage, or refuse when it has none."""
    config = deploy.settings(book)
    if config is None or not config["storage"]:
        raise JournalError(f"{book.root / deploy.HOSTING} names no storage: add for example"
                           ' "storage": {"type": "folder", "path": "/Volumes/LabShare/notebook-data"}'
                           " to copy the raw data there")
    return config, store.open_storage(config, lambda: deploy.token(config))


def _read_draft(path: Path) -> str:
    """Read an entry's Markdown draft, refusing a missing or unreadable file by name."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise JournalError(f"no such draft: {path}") from None
    except UnicodeDecodeError:
        raise JournalError(f"{path} is not UTF-8 text; save the draft as UTF-8") from None
    except OSError as exc:
        raise JournalError(f"cannot read the draft {path}: {exc.strerror}") from None


def _claim(book: Notebook, args: argparse.Namespace, author: str) -> None:
    """Run one ``maria claim`` command and say what was written."""
    action = args.claim_command
    if action == "add" and args.background:
        extra = [o for o, v in (("--strength", args.strength), ("--for", args.supporting),
                                ("--against", args.against), ("--doubt", args.doubt),
                                ("--wording", args.wording)) if v]
        if extra:
            raise JournalError("a background fact takes --source and optionally --role, not "
                               + ", ".join(extra))
        done = claims.add_background(book, args.topic, args.text, source=args.source or "",
                                     author=author, role=args.role)
    elif action == "add":
        if args.source:
            raise JournalError("--source is for a background fact; add --background, or cite"
                               " entries with --for")
        if not args.strength:
            raise JournalError("a claim needs --strength, one of " + ", ".join(claims.STRENGTHS))
        done = claims.add(book, args.topic, args.text, strength=args.strength,
                          supporting=args.supporting, against=args.against, author=author,
                          role=args.role, doubt=args.doubt, wording=args.wording)
    elif action == "revise":
        done = claims.revise(book, args.topic, args.id, author=author, why=args.why,
                             text=args.text, strength=args.strength, supporting=args.supporting,
                             against=args.against, source=args.source, role=args.role,
                             doubt=args.doubt, wording=args.wording)
    elif action == "adopt":
        done = claims.adopt(book, args.topic, args.id, author=author)
    elif action == "review":
        done = claims.review(book, args.topic, args.id, author=author, note=args.note)
    else:
        done = claims.retire(book, args.topic, args.id, author=author, why=args.why)
    print(f"{args.topic} {done['claim']}: {action} written (line {done['seq']} of claims/{args.topic}.jsonl)")


def _claims(book: Notebook, args: argparse.Namespace) -> None:
    """Print a topic's claims, the stale ones only, or all of them as JSON."""
    if args.topic not in book.known_topics():
        raise JournalError(f"no such topic: {args.topic!r}; the notebook's topics are {book.known_topics()}")
    if args.json:
        print(json.dumps(claims.as_json(book, args.topic, include_retired=args.all,
                                        only_stale=args.stale), indent=1, ensure_ascii=False))
        return
    state = claims.current(book, args.topic)
    stale = claims.stale(book, args.topic)
    shown = 0
    for cid, c in state.items():
        if (c["status"] == "retired" and not args.all) or (args.stale and cid not in stale):
            continue
        shown += 1
        if c["status"] == "retired":
            status = f"retired: {c['retired_why']}"
        elif c["status"] == "draft":
            status = "draft"
        else:
            status = "adopted, " + (f"reviewed by {c['reviewed_by']}" if c["reviewed_by"]
                                    else "waiting for review")
        level = "background" if c["kind"] == "background" else c["strength"].replace("-", " ")
        print(f"{cid:<4} {level:<19} {status}")
        print(f"     {c['text']}")
        detail = [f"source: {c['source']}"] if c["kind"] == "background" else [
            "for " + " ".join(c["for"])] + (["against " + " ".join(c["against"])] if c["against"] else [])
        detail += [f"{k}: {c[k]}" for k in ("role", "doubt", "wording") if c.get(k)]
        print("     " + " · ".join(detail))
        if cid in stale:
            print("     newer on the topic: " + " ".join(stale[cid]))
    if not shown:
        print(f"no {'stale ' if args.stale else ''}claims on {args.topic}")


def _count(n: int, one: str, many: str | None = None) -> str:
    """Say a number with its noun: 1 entry, 2 entries."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _report_store(done: dict[str, int], name: str) -> None:
    """Say what ``store`` copied."""
    print(f"stored {_count(done['stored'], 'data file')} ({done['bytes'] / 1e6:.1f} MB) in {name};"
          f" {_count(done['already'], 'file')} already there"
          + (f"; {_count(done['kept_local'], 'file')} kept on this machine" if done["kept_local"] else ""))


def build_parser() -> argparse.ArgumentParser:
    """Return the parser for the ``maria`` command and all its subcommands."""
    parser = argparse.ArgumentParser(
        prog="maria", description="A laboratory notebook kept as plain files, its entries chained by hash.",
        epilog="Documentation: https://github.com/painted-porch/maria-notebook/tree/main/docs")
    parser.add_argument("--version", action="version", version=f"maria-notebook {__version__}")
    parser.add_argument("--notebook", help="the notebook's folder (default: this folder or the nearest above it)")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="start a notebook")
    init.add_argument("folder")
    init.add_argument("--owner", required=True)
    init.add_argument("--lab", required=True)
    init.add_argument("--project", required=True)
    init.add_argument("--sections", nargs="+", metavar="HEADING",
                      help="the headings an entry may have (default: Objective, Materials and"
                           " methods, Deviations, Observations, Results, Conclusion, Next steps)")
    add = sub.add_parser("add", help="write an entry from a Markdown file")
    add.add_argument("file", help="the entry, written as Markdown: a # title, then ## sections")
    add.add_argument("--kind", default="experiment", choices=list(ADD_KINDS),
                     help="what the entry is (default: experiment)")
    add.add_argument("--data", nargs="*", default=[], metavar="FILE",
                     help="raw data files the entry rests on, recorded by size and SHA-256")
    add.add_argument("--ref", nargs="*", default=[], metavar="ID",
                     help="earlier entries this one builds on, such as M-0003")
    add.add_argument("--work-date", metavar="DATE", help="when the work was done, if not today")
    add.add_argument("--author", help="who writes it (default: the notebook's owner)")
    add.add_argument("--figure", nargs=2, action="append", default=[], metavar=("FILE", "CAPTION"),
                     help="a file to show with the entry (a page, a picture, a film or data)")
    add.add_argument("--topic", action="append", default=[], help="a topic the notebook already has")
    add.add_argument("--new-topic", action="append", default=[], help="a topic this entry starts")
    add.add_argument("--code", nargs="*", default=[],
                     help="the committed, pushed script or folder that made the data")
    add.add_argument("--no-code", metavar="REASON", help="why no code made the data")
    lab = sub.add_parser("label", help="give earlier entries a topic, by a new entry")
    lab.add_argument("topic")
    lab.add_argument("entries", nargs="+", help="ids, or runs such as M-0001..M-0012")
    lab.add_argument("--new", action="store_true", help="this label starts the topic")
    lab.add_argument("--remove", action="store_true", help="take the topic off instead")
    lab.add_argument("--author", help="who writes it (default: the notebook's owner)")
    sub.add_parser("topics", help="list the topics and how many entries each holds")
    fix = sub.add_parser("correct", help="correct an earlier entry without changing it")
    fix.add_argument("target", help="the entry corrected, such as M-0003")
    fix.add_argument("--field", required=True, help="the section corrected, such as observations")
    fix.add_argument("--was", required=True, help="the words being corrected, exactly as written")
    fix.add_argument("--now", required=True, help="what they should say")
    fix.add_argument("--why", required=True, help="the reason for the correction")
    fix.add_argument("--author", help="who writes it (default: the notebook's owner)")
    check = sub.add_parser("verify", help="check the chain, the numbering, the data files and the anchors")
    check.add_argument("--without-data", action="store_true",
                       help="pass over raw data files that are not on this machine")
    check.add_argument("--bucket", action="store_true",
                       help="also read back every copy in the notebook's storage and check it")
    toc = sub.add_parser("toc", help="print the table of contents")
    toc.add_argument("--topic", help="only the entries on this topic")
    render = sub.add_parser("render", help="print the notebook as one Markdown page")
    render.add_argument("--out", help="write to this file instead of printing")
    sub.add_parser("anchor", help="write down the head of the chain")
    pages = sub.add_parser("site", help="build the viewer's pages")
    pages.add_argument("--out", help="the folder to build into (default: site/ in the notebook)")
    pages.add_argument("--without-data", action="store_true",
                       help="pass over raw data files that are not on this machine")
    serve = sub.add_parser("serve", help="build the viewer and serve it on this machine")
    serve.add_argument("--port", type=int, default=8792, help="the port (default: 8792)")
    push = sub.add_parser("publish", help="commit the record to git and push it")
    push.add_argument("--anchor", action="store_true", help="write an anchor first and push it too")
    push.add_argument("--no-deploy", action="store_true",
                      help="push the record but do not upload the viewer")
    sub.add_parser("deploy", help="build the viewer and upload it to Cloudflare")
    sub.add_parser("store", help="copy the raw data files to the notebook's storage")
    claim = sub.add_parser("claim", help="add, revise, adopt, review or retire a claim on a topic")
    csub = claim.add_subparsers(dest="claim_command", required=True)
    who = "who does it (default: the notebook's owner)"
    c_add = csub.add_parser("add", help="add a claim (or, with --background, a background fact)")
    c_add.add_argument("topic", help="a topic the notebook has")
    c_add.add_argument("text", help="the claim, one sentence")
    c_add.add_argument("--strength", help="how strongly the entries support it: "
                       + ", ".join(claims.STRENGTHS))
    c_add.add_argument("--for", dest="supporting", nargs="+", default=[], metavar="ID",
                       help="entries on the topic that support it")
    c_add.add_argument("--against", nargs="+", default=[], metavar="ID",
                       help="entries on the topic that count against it")
    c_add.add_argument("--background", action="store_true",
                       help="a fact from outside the notebook; needs --source, not --strength or --for")
    c_add.add_argument("--source", help="the citation for a background fact")
    c_add.add_argument("--role", help="its part in the story, if told: " + ", ".join(claims.ROLES))
    c_add.add_argument("--doubt", help="the doubt it answers, if it is a control")
    c_add.add_argument("--wording", help="how it may be said, given its strength")
    c_add.add_argument("--author", help=who)
    c_rev = csub.add_parser("revise", help="change a claim; the old version stays in the log")
    c_rev.add_argument("topic")
    c_rev.add_argument("id", help="the claim, such as C1")
    c_rev.add_argument("--why", required=True, help="the reason for the change")
    c_rev.add_argument("--text")
    c_rev.add_argument("--strength", help=", ".join(claims.STRENGTHS))
    c_rev.add_argument("--for", dest="supporting", nargs="+", metavar="ID")
    c_rev.add_argument("--against", nargs="*", metavar="ID",
                       help="the entries against it; give none to clear the list")
    c_rev.add_argument("--source")
    c_rev.add_argument("--role", help=", ".join(claims.ROLES))
    c_rev.add_argument("--doubt")
    c_rev.add_argument("--wording")
    c_rev.add_argument("--author", help=who)
    for name, text in (("adopt", "adopt a drafted claim"), ("review", "record that you reviewed an adopted claim"),
                       ("retire", "retire a claim for good, with the reason")):
        c = csub.add_parser(name, help=text)
        c.add_argument("topic")
        c.add_argument("id", help="the claim, such as C1")
        if name == "review":
            c.add_argument("--note", help="what you think of it")
        if name == "retire":
            c.add_argument("--why", required=True, help="why it no longer stands")
        c.add_argument("--author", help=who)
    ask = sub.add_parser("review", help="be asked, claim by claim, whether you agree")
    ask.add_argument("topic")
    ask.add_argument("--author", help="who is reviewing (default: the notebook's owner)")
    back = sub.add_parser("restore", help="bring entries' sealed data files back from storage")
    back.add_argument("entries", nargs="*", metavar="ID", help="the entries (default: every entry)")
    back.add_argument("--aside", metavar="DIR",
                      help="move files changed since they were recorded into this folder first")
    sealing = sub.add_parser("seal", help="seal a topic's reviewed claims before presenting or"
                                          " publishing it")
    sealing.add_argument("topic")
    sealing.add_argument("--for", dest="occasion", required=True, metavar="OCCASION",
                         help="where the topic is presented or published")
    sealing.add_argument("--author", help="who seals it (default: the notebook's owner)")
    listing = sub.add_parser("claims", help="list a topic's claims as they stand")
    listing.add_argument("topic")
    listing.add_argument("--all", action="store_true", help="include retired claims")
    listing.add_argument("--stale", action="store_true",
                         help="only claims that newer entries on the topic may change")
    listing.add_argument("--json", action="store_true", help="print them as JSON for other tools")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command; return the exit status."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            book = Notebook.create(Path(args.folder), args.owner, args.lab, args.project,
                                   sections=args.sections)
            print(f"started notebook in {book.root}")
            return 0
        book = Notebook(Path(args.notebook)) if args.notebook else find_notebook(Path.cwd())
        author = getattr(args, "author", None) or book.header["owner"]
        if args.command == "add":
            entry = book.add(parse_markdown(_read_draft(Path(args.file)), book.sections), author=author,
                             kind=args.kind, data=[Path(p) for p in args.data],
                             refs=args.ref, work_date=args.work_date,
                             figures=[(Path(f), c) for f, c in args.figure],
                             topics=args.topic, new_topics=args.new_topic,
                             code=[Path(p) for p in args.code], no_code=args.no_code)
            print(f"{entry['id']} written, hash {entry['hash'][:16]}"
                  + (f", topics: {', '.join(entry['topics'])}" if entry["topics"] else ", no topic"))
        elif args.command == "label":
            entry = book.label(args.topic, entry_ids(args.entries), author, new=args.new,
                               remove=args.remove)
            print(f"{entry['id']} written: {entry['title']}")
        elif args.command == "topics":
            held = book.topics_of()
            for topic in book.known_topics():
                print(f"{topic:<20} {sum(topic in t for t in held.values())} entries")
            print(f"{'(none)':<20} {sum(not t for t in held.values())} entries")
        elif args.command == "correct":
            entry = book.correct(args.target, args.field, args.was, args.now, args.why, author)
            print(f"{entry['id']} corrects {args.target}")
        elif args.command == "verify":
            problems = book.verify(require_data=not args.without_data)
            if args.bucket:
                hosting, storage = _storage(book)
                problems += store.check(book, storage, hosting["keep_local"])
            for problem in problems:
                print(problem)
            if problems:
                return 1
            absent = len(book.missing_data()) if args.without_data else 0
            print(f"verified: {_count(len(book.entries()), 'entry', 'entries')},"
                  f" {_count(len(book.anchors()), 'anchor')}"
                  + (f" ({absent} data file{'' if absent == 1 else 's'} not on this machine,"
                     " not checked)" if absent else ""))
        elif args.command == "toc":
            if args.topic and args.topic not in book.known_topics():
                raise JournalError(f"no such topic: {args.topic!r}; the notebook's topics are"
                                   f" {book.known_topics()}")
            for row in book.contents(topic=args.topic):
                print(f"{row['id']}  {row['recorded_at'][:16]}  {row['kind']:<11} {row['title']}"
                      + (f"  [{', '.join(row['topics'])}]" if row["topics"] and not args.topic else ""))
        elif args.command == "render":
            page = book.render()
            if args.out:
                Path(args.out).write_text(page)
                print(f"wrote {args.out}")
            else:
                print(page)
        elif args.command == "publish":
            problems = book.verify()
            for problem in problems:
                print(problem)
            if problems:
                print("not published: the record does not verify", file=sys.stderr)
                return 1
            done = publish.publish(book, anchor=args.anchor)
            if done["anchor"]:
                print(json.dumps(done["anchor"]))
            print(f"{'committed and pushed' if done['committed'] else 'nothing new; pushed'}"
                  f" {done['commit'][:12]}: {_count(done['entries'], 'entry', 'entries')},"
                  f" {_count(done['anchors'], 'anchor')}")
            config = None if args.no_deploy else deploy.settings(book)
            if config is None:
                return 0
            copied = True
            if config["storage"]:
                try:
                    storage = store.open_storage(config, lambda: deploy.token(config))
                    _report_store(store.store(book, storage, config["keep_local"]), storage.name)
                except JournalError as exc:
                    copied = False
                    print(f"pushed, but the data was not all copied: {exc}\n"
                          "run `maria store` to copy the rest", file=sys.stderr)
            if config["worker"]:
                try:
                    up = deploy.deploy(book)
                except JournalError as exc:
                    print(f"pushed, but the viewer was not uploaded: {exc}\n"
                          "run `maria deploy` to try the upload again", file=sys.stderr)
                    return 3 if copied else 5
                print(f"uploaded the viewer to the Worker {up['worker']}"
                      + (f": {up['url']}" if up['url'] else " (its workers.dev address is off)"))
            if not copied:
                return 4
        elif args.command == "deploy":
            problems = book.verify()
            for problem in problems:
                print(problem)
            if problems:
                print("not uploaded: the record does not verify", file=sys.stderr)
                return 1
            up = deploy.deploy(book)
            print(f"uploaded the viewer to the Worker {up['worker']}"
                      + (f": {up['url']}" if up['url'] else " (its workers.dev address is off)"))
        elif args.command == "claim":
            _claim(book, args, author)
        elif args.command == "review":
            if args.topic not in book.known_topics():
                raise JournalError(f"no such topic: {args.topic!r}; the notebook's topics are"
                                   f" {book.known_topics()}")
            done = review.session(book, args.topic, author=author)
            print(", ".join(f"{n} {what}" for what, n in done.items()))
        elif args.command == "restore":
            fixable = re.compile(r"M-\d{4,}: data file (changed since it was recorded|missing): ")
            problems = [p for p in book.verify() if not fixable.match(p)]
            for problem in problems:
                print(problem)
            if problems:
                print("not restored: the record does not verify", file=sys.stderr)
                return 1
            hosting, storage = _storage(book)
            done = store.restore(book, storage, args.entries or None,
                                 aside=Path(args.aside) if args.aside else None,
                                 keep_local=hosting["keep_local"])
            print(f"restored {_count(done['restored'], 'data file')}; {done['intact']} intact"
                  + (f"; {done['moved_aside']} changed moved to {args.aside}" if done["moved_aside"] else "")
                  + (f"; {done['kept_local']} kept on this machine only, not in storage"
                     if done["kept_local"] else ""))
            remaining = book.verify()
            if remaining:
                for problem in remaining:
                    print(problem)
                print("the record still does not verify; storage cannot restore what is listed"
                      " above", file=sys.stderr)
                return 1
        elif args.command == "claims":
            _claims(book, args)
        elif args.command == "seal":
            entry = seal.seal(book, args.topic, args.occasion, author=author)
            sealed = entry["seals"]
            print(f"{entry['id']} written: {entry['title']}; seals"
                  f" {_count(len(sealed['claims']), 'claim')} (line {sealed['log_seq']} of"
                  f" claims/{args.topic}.jsonl)"
                  + (f", supersedes {sealed['supersedes']}" if sealed["supersedes"] else ""))
        elif args.command == "store":
            problems = book.verify()
            for problem in problems:
                print(problem)
            if problems:
                print("not copied: the record does not verify", file=sys.stderr)
                return 1
            hosting, storage = _storage(book)
            _report_store(store.store(book, storage, hosting["keep_local"]), storage.name)
        elif args.command == "anchor":
            print(json.dumps(book.anchor()))
        elif args.command in ("site", "serve"):
            out = site.build(book, Path(getattr(args, "out", None) or book.root / "site"),
                             require_data=not getattr(args, "without_data", False))
            print(f"built {out / 'index.html'}")
            if args.command == "serve":
                handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
                with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
                    print(f"serving http://127.0.0.1:{args.port}/ (Ctrl-C to stop)")
                    httpd.serve_forever()
    except JournalError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
