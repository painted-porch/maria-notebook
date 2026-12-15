"""
The code behind an entry, recorded by its repository and commit.

A data file's fingerprint proves the data has not changed, but not how it was
made. An entry therefore names the code that made it: the repository's
``origin`` remote, the exact commit checked out, and the file or folder inside
it. ``code_print`` refuses code with uncommitted changes, since no commit holds
what actually ran. ``unpushed`` asks each remote for each commit, so
``maria publish`` can refuse to publish an entry whose code nobody else can
fetch.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from maria.journal import JournalError

#: The remote an entry's code must be fetchable from.
REMOTE = "origin"
#: Seconds to wait for a remote to answer before calling the commit unreachable.
FETCH_SECONDS = 120
#: A remote on a known host, written any of the usual ways: group 1 is the host, group 2 the
#: repository's path (``owner/name``, or ``group/subgroup/name`` on GitLab).
REMOTE_FORM = re.compile(r"^(?:git@([\w.-]+):|ssh://git@([\w.-]+)(?::\d+)?/|https://([\w.-]+)/)"
                         r"(.+?)(?:\.git)?/?$")
#: How each known host shows a repository's files at a commit: ``{repo}``, ``{commit}`` and
#: ``{path}`` (empty, or ``/`` followed by the path) are filled in.
HOSTS = {
    "github.com": "https://github.com/{repo}/tree/{commit}{path}",
    "gitlab.com": "https://gitlab.com/{repo}/-/tree/{commit}{path}",
    "codeberg.org": "https://codeberg.org/{repo}/src/commit/{commit}{path}",
    "bitbucket.org": "https://bitbucket.org/{repo}/src/{commit}{path}",
}


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in ``folder`` without raising, never prompting for credentials."""
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def code_print(path: Path) -> dict[str, Any]:
    """
    Return the record of a file or folder of code: its repository, commit and path.

    Parameters
    ----------
    path : Path
        A file or folder inside a git working tree.

    Returns
    -------
    dict[str, Any]
        ``repo`` (the ``origin`` remote's URL as configured), ``commit`` (the
        full hash checked out) and ``path`` (inside the repository, ``.`` for
        the whole of it).

    Raises
    ------
    JournalError
        When the path does not exist, is not in a git repository, the
        repository has no ``origin``, the path holds nothing committed, or
        anything committed under it has been changed since.
    """
    path = Path(path).expanduser().resolve()
    if not path.exists():
        raise JournalError(f"no such code: {path}")
    folder = path if path.is_dir() else path.parent
    top = _git(folder, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise JournalError(f"{path} is not in a git repository, so no commit holds it: commit"
                           " the code to a repository and push it, or give --no-code and a reason")
    root = Path(top.stdout.strip()).resolve()
    inside = path.relative_to(root).as_posix() or "."
    remote = _git(root, "remote", "get-url", REMOTE)
    if remote.returncode != 0:
        raise JournalError(f"the repository {root} has no remote named {REMOTE}, so its commit"
                           " cannot be fetched by anyone else: add one and push to it")
    if not _git(root, "ls-files", "--", inside).stdout.strip():
        raise JournalError(f"{path} is not committed in {root}: commit it and push, then add the"
                           " entry")
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no", "--", inside).stdout
    if dirty.strip():
        raise JournalError(f"{path} has uncommitted changes, so no commit holds the code that ran:"
                           f" commit them, then add the entry\n{dirty.rstrip()}")
    commit = _git(root, "rev-parse", "HEAD").stdout.strip()
    return {"repo": remote.stdout.strip(), "commit": commit, "path": inside}


def web_link(record: dict[str, Any]) -> str | None:
    """
    Return the web page of a code record at its commit, or None on an unknown host.

    GitHub, GitLab, Codeberg and Bitbucket are known (:data:`HOSTS`); a
    self-hosted server is shown as its remote, without a link.

    Parameters
    ----------
    record : dict[str, Any]
        A record made by :func:`code_print`.

    Returns
    -------
    str | None
        The address of the code at its commit, such as
        ``https://github.com/<owner>/<name>/tree/<commit>[/<path>]``.
    """
    found = REMOTE_FORM.match(record["repo"])
    if not found:
        return None
    host = next(h for h in found.groups()[:3] if h)
    form = HOSTS.get(host.lower())
    if form is None:
        return None
    tail = "" if record["path"] == "." else "/" + record["path"]
    return form.format(repo=found.group(4), commit=record["commit"], path=tail)


def unpushed(records: list[dict[str, Any]]) -> list[str]:
    """
    Return a problem for each commit its remote does not hold.

    Each distinct repository and commit is fetched, without file contents,
    into a throwaway repository; a commit the remote does not have cannot be
    fetched.

    Parameters
    ----------
    records : list[dict[str, Any]]
        Records made by :func:`code_print`.

    Returns
    -------
    list[str]
        One line per missing commit, naming the repository and the commit.
    """
    problems = []
    with tempfile.TemporaryDirectory(prefix="maria-code-") as scratch:
        probe = Path(scratch)
        _git(probe, "init", "--quiet", "--bare")
        for repo, commit in dict.fromkeys((r["repo"], r["commit"]) for r in records):
            try:
                done = subprocess.run(
                    ["git", "-C", str(probe), "fetch", "--quiet", "--depth=1", "--filter=blob:none",
                     repo, commit], capture_output=True, text=True, timeout=FETCH_SECONDS,
                    env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                failed, why = done.returncode != 0, (done.stderr or done.stdout).strip()
            except subprocess.TimeoutExpired:
                failed, why = True, f"no answer in {FETCH_SECONDS} seconds"
            if failed:
                problems.append(f"commit {commit} is not on {repo}: push it there, then publish"
                                f" again ({why.splitlines()[-1] if why else 'git fetch failed'})")
    return problems
