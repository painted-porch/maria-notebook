"""
Publishing a notebook: commit its record to git and push it.

A pushed commit is a copy of the record, and of every anchor in it, that the
keeper cannot quietly change: the remote keeps its history and the time it
received each push. That is what turns an anchor into protection against a
notebook rewritten from its first entry.

``publish`` refuses unless the notebook verifies and the record already
committed is an exact beginning of the record now (entries, anchors and each
topic's claims log are only ever appended). It stages only the record itself,
``notebook.json``, ``entries.jsonl``, ``anchors.jsonl``, ``figures/`` and
``claims/``, so drafts and the built
viewer stay on the keeper's machine, and it never forces a push. It also refuses
while an entry not yet published names a code commit its repository does not
hold, so every published entry's code can be fetched by anyone with access.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from maria.claims import is_log
from maria.code import unpushed
from maria.journal import JournalError, Notebook

#: The files and folders that make up the record, as a commit holds them.
RECORD = ("notebook.json", "entries.jsonl", "anchors.jsonl", "figures", "claims")
#: The remote a notebook is pushed to.
REMOTE = "origin"


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run git in the notebook's folder."""
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if check and done.returncode != 0:
        raise JournalError(f"git {' '.join(args)} failed: {(done.stderr or done.stdout).strip()}")
    return done


def committed(root: Path, name: str) -> str:
    """Return a record file as the last commit holds it, or "" before it is committed."""
    done = git(root, "show", f"HEAD:{name}", check=False)
    return done.stdout if done.returncode == 0 else ""


def message(book: Notebook, entries_before: int, anchors_before: int,
            claims_changed: list[str] | None = None) -> str:
    """Write the commit message: what this commit adds to the record."""
    new = book.entries()[entries_before:]
    marks = book.anchors()[anchors_before:]
    if len(new) == 1:
        subject = f"{new[0]['id']}: {new[0]['title']}"
    elif new:
        subject = f"{new[0]['id']} to {new[-1]['id']}"
    elif marks:
        subject = f"Anchor after {marks[-1]['entries']} entries"
    elif claims_changed:
        subject = "Claims on " + ", ".join(claims_changed)
    else:
        subject = "Notebook record"
    lines = [f"{e['id']}  {e['hash'][:16]}  {e['title']}" for e in new]
    lines += [f"anchor {m['at']}  head {m['head'][:16]}  after {m['entries']} entries"
              for m in marks]
    lines += [f"claims on {topic} changed" for topic in claims_changed or []]
    return subject + ("\n\n" + "\n".join(lines) if lines else "") + "\n"


def publish(book: Notebook, anchor: bool = False) -> dict[str, Any]:
    """
    Commit the notebook's record and push it.

    Parameters
    ----------
    book : Notebook
        A notebook whose folder is the top of a git repository with a remote
        named ``origin``.
    anchor : bool
        Write an anchor first, so it is pushed with the record.

    Returns
    -------
    dict[str, Any]
        ``commit`` (the hash pushed), ``committed`` (False when there was
        nothing new to commit, as when retrying a push that failed),
        ``entries``, ``anchors`` and ``anchor`` (the one written, or None).

    Raises
    ------
    JournalError
        When the notebook does not verify, is not set up to be pushed, the
        committed record is not a beginning of the current one, a new entry's
        code commit is not on its remote, or git fails.
    """
    root = book.root
    problems = book.verify()
    if problems:
        raise JournalError("the record does not verify, so nothing is published: "
                           + "; ".join(problems))
    top = git(root, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != root.resolve():
        raise JournalError(f"{root} is not the top of a git repository: run git init there and"
                           f" add a remote named {REMOTE}")
    if REMOTE not in git(root, "remote").stdout.split():
        raise JournalError(f"the notebook's repository has no remote named {REMOTE}")
    before = {name: committed(root, name) for name in ("entries.jsonl", "anchors.jsonl")}
    for name, text in before.items():
        path = root / name
        if not (path.read_text() if path.is_file() else "").startswith(text):
            raise JournalError(f"{name} no longer begins with the record already committed,"
                               " so it was changed or cut after it was published")
    pushed_claims = [n for n in git(root, "ls-tree", "-r", "--name-only", "HEAD", "claims/",
                                    check=False).stdout.split() if n.endswith(".jsonl")]
    changed_claims = []
    for name in pushed_claims:
        path = root / name
        text = committed(root, name)
        if not (path.read_text() if path.is_file() else "").startswith(text):
            raise JournalError(f"{name} no longer begins with the claims already committed,"
                               " so it was changed or cut after it was published")
    for path in [p for p in sorted((root / "claims").glob("*.jsonl")) if is_log(p)] \
            if (root / "claims").is_dir() else []:
        name = f"claims/{path.name}"
        if path.read_text() != committed(root, name):
            changed_claims.append(path.stem)
    new = book.entries()[len(before["entries.jsonl"].splitlines()):]
    missing = unpushed([c for e in new for c in e.get("code") or []])
    if missing:
        raise JournalError("an entry names code its repository does not hold, so nothing is"
                           " published: " + "; ".join(missing))
    mark = book.anchor() if anchor else None
    parts = [p for p in RECORD if p != "claims" and (root / p).exists()]
    parts += [f"claims/{p.name}" for p in sorted((root / "claims").glob("*.jsonl"))
              if (root / "claims").is_dir() and is_log(p)]
    git(root, "add", "--", *parts)
    fresh = git(root, "diff", "--cached", "--quiet", "--", *parts, check=False).returncode != 0
    if fresh:
        text = message(book, len(before["entries.jsonl"].splitlines()),
                       len(before["anchors.jsonl"].splitlines()), changed_claims)
        git(root, "commit", "--quiet", "-m", text, "--", *parts)
    git(root, "push", "--quiet", REMOTE, "HEAD")
    return {"commit": git(root, "rev-parse", "HEAD").stdout.strip(), "committed": fresh,
            "entries": len(book.entries()), "anchors": len(book.anchors()), "anchor": mark}
