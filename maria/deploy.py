"""
Hosting a notebook's viewer: build it here and upload it to Cloudflare, and read ``hosting.json``.

``hosting.json`` in the notebook's folder says where the notebook's viewer and
the copies of its data go. It stays on the keeper's machine (keep it out of
git). Every part is optional::

    {
      "worker": "my-lab-notebook",          the Cloudflare Worker that serves the viewer
      "account_id": "...",                  the Cloudflare account
      "token_file": "~/.config/maria/cloudflare-token",
      "workers_dev": false,                 turn on the public *.workers.dev address
      "storage": {"type": "s3", ...},       where data is copied (see maria.store)
      "keep_local": ["~/restricted"]        data that is never copied
    }

The viewer is built on the keeper's machine, where the raw data files are, so
the pages' integrity box reports a full check, and the finished folder is
uploaded as the static assets of a Cloudflare Worker with ``wrangler deploy``.
A notebook without ``worker`` is not uploaded; its viewer can be served from
any static host instead (``maria site`` builds it).

``workers_dev`` turns on the Worker's public ``*.workers.dev`` address. It is
off unless set to true, and should only be set once Cloudflare Access (or
another login) guards that address, because every upload applies it.

Wrangler is run with a configuration Maria writes to a temporary folder and
with its automatic configuration off, so it never writes into the notebook.
The token (a Cloudflare API token with Workers Scripts: Edit) is read from
``CLOUDFLARE_API_TOKEN`` when that is set, otherwise from ``token_file``, and
reaches wrangler only through its environment.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from maria import site
from maria.journal import JournalError, Notebook

#: Wrangler, pinned so an upload never runs a release nobody has tried.
WRANGLER = ("npx", "--yes", "wrangler@4.168.0")
#: The Workers compatibility date the viewer is served under.
COMPATIBILITY_DATE = "2026-11-23"
#: The per-notebook hosting settings file.
HOSTING = "hosting.json"
#: Where the token is kept when hosting.json does not say.
TOKEN_FILE = "~/.config/maria/cloudflare-token"

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def settings(book: Notebook) -> dict[str, Any] | None:
    """
    Read the notebook's hosting settings.

    Returns
    -------
    dict[str, Any] or None
        ``worker`` (None when the viewer is not uploaded), ``account_id``,
        ``token_file``, ``workers_dev``, ``storage`` (see
        :func:`maria.store.parse_settings`; None when data is not copied) and
        ``keep_local`` (paths, expanded); None when the notebook has no
        ``hosting.json``.

    Raises
    ------
    JournalError
        When ``hosting.json`` is not valid, names a worker without an account,
        gives ``workers_dev`` as anything but true or false, names storage it
        cannot use, or gives ``keep_local`` as anything but a list of paths.
    """
    from maria.store import parse_settings  # maria.store imports this module's JournalError

    path = book.root / HOSTING
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise JournalError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise JournalError(f"{path} must hold a JSON object")
    for name in ("worker", "account_id"):
        if name in raw and (not isinstance(raw[name], str) or not raw[name]):
            raise JournalError(f"{path}: {name} must be a name")
    if raw.get("worker") and not raw.get("account_id"):
        raise JournalError(f"{path} names a worker, so it must name its account_id")
    public = raw.get("workers_dev", False)
    if not isinstance(public, bool):
        raise JournalError(f"{path}: workers_dev must be true or false")
    if raw.get("data_bucket") is not None and (not isinstance(raw["data_bucket"], str)
                                               or not raw["data_bucket"]):
        raise JournalError(f"{path}: data_bucket must be the bucket's name")
    kept = raw.get("keep_local", [])
    if not isinstance(kept, list) or not all(isinstance(k, str) and k for k in kept):
        raise JournalError(f"{path}: keep_local must be a list of paths")
    return {"worker": raw.get("worker"), "account_id": raw.get("account_id"),
            "token_file": str(raw.get("token_file") or TOKEN_FILE), "workers_dev": public,
            "storage": parse_settings(raw, path),
            "keep_local": [Path(k).expanduser() for k in kept]}


def token(config: dict[str, Any]) -> str:
    """Return the Cloudflare API token, from the environment or the token file."""
    found = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if found:
        return found
    path = Path(config["token_file"]).expanduser()
    found = path.read_text().strip() if path.is_file() else ""
    if not found:
        raise JournalError(f"no Cloudflare API token: set CLOUDFLARE_API_TOKEN or put one in {path}")
    return found


def worker_config(config: dict[str, Any], assets: Path) -> dict[str, Any]:
    """The wrangler configuration for a Worker that only serves the viewer's files."""
    return {"name": config["worker"], "compatibility_date": COMPATIBILITY_DATE,
            "assets": {"directory": str(assets.resolve())},
            "workers_dev": config["workers_dev"], "preview_urls": False}


def deploy(book: Notebook, runner: Runner = subprocess.run) -> dict[str, Any]:
    """
    Build the viewer with every data file checked and upload it to Cloudflare.

    Parameters
    ----------
    book : Notebook
        A notebook with a ``hosting.json``.
    runner : callable
        Runs a command the way :func:`subprocess.run` does; replaced in tests.

    Returns
    -------
    dict[str, Any]
        ``worker``, ``url`` (the public address, or None while
        ``workers_dev`` is off) and ``site`` (the folder uploaded).

    Raises
    ------
    JournalError
        When the notebook does not verify, has no hosting settings or token,
        or wrangler fails.
    """
    problems = book.verify()
    if problems:
        raise JournalError("the record does not verify, so the viewer is not uploaded: "
                           + "; ".join(problems))
    config = settings(book)
    if config is None or not config["worker"]:
        raise JournalError(f"{book.root / HOSTING} names no worker: it must name the Cloudflare"
                           " Worker and account to upload the viewer to")
    env = {**os.environ, "CLOUDFLARE_API_TOKEN": token(config),
           "CLOUDFLARE_ACCOUNT_ID": config["account_id"], "WRANGLER_SEND_METRICS": "false"}
    out = site.build(book, book.root / "site")
    head = subprocess.run(["git", "-C", str(book.root), "rev-parse", "--short=12", "HEAD"],
                          capture_output=True, text=True)
    entries = book.entries()
    note = f"{entries[-1]['id'] if entries else 'empty'}" + (
        f" at {head.stdout.strip()}" if head.returncode == 0 else "")
    with tempfile.TemporaryDirectory(prefix="maria-deploy-") as work:
        path = Path(work) / "wrangler.json"
        path.write_text(json.dumps(worker_config(config, out), indent=1))
        args = [*WRANGLER, "deploy", "--config", str(path), "--autoconfig=false",
                "--message", note]
        done = runner(args, capture_output=True, text=True, env=env, cwd=work)
    said = ((done.stdout or "") + (done.stderr or "")).strip()
    if done.returncode != 0:
        tail = "\n".join(said.splitlines()[-12:])
        raise JournalError(f"wrangler deploy failed:\n{tail}")
    found = re.findall(r"https://\S+\.workers\.dev", said) if config["workers_dev"] else []
    return {"worker": config["worker"], "url": found[-1] if found else None, "site": str(out)}
