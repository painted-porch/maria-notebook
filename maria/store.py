"""
A second home for a notebook's raw data: a folder, an S3-compatible bucket, or Cloudflare R2.

An entry records each raw data file by path, size and SHA-256, and the file
itself stays where it was written. ``store`` copies every such file to the
notebook's storage under the key ``sha256/<hash>``. Because the key is the hash
every entry already records, the storage holds the data of every entry,
including entries written before the storage was set up, without any entry
being changed. A file is re-hashed before it is sent, so a file changed since it
was recorded is never stored under the old hash. ``check`` reads every copy back
and compares it with the record, which proves the data from the storage alone,
on a machine that has none of the original files.

Three kinds of storage are built in, chosen in the notebook's ``hosting.json``
under ``"storage"`` (see :func:`parse_settings`):

``folder``
    A folder: a network drive, an external disk, or a folder that a sync
    service (Dropbox, OneDrive, Google Drive) copies elsewhere.
``s3``
    Any service that speaks the Amazon S3 protocol: AWS S3, Cloudflare R2,
    Backblaze B2, Wasabi, MinIO and others. Requests are signed with AWS
    Signature Version 4, written here with the standard library.
``cloudflare-r2``
    A Cloudflare R2 bucket reached through the Cloudflare API with the same API
    token that uploads the viewer (see :mod:`maria.deploy`).

Files or folders named in ``keep_local`` (data that must never leave the
keeper's machine) are neither sent nor expected in the storage.
"""

from __future__ import annotations

import contextlib
import errno
import datetime
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from maria.journal import JournalError, Notebook

#: Opens an HTTP request the way :func:`urllib.request.urlopen` does; replaced in tests.
OPENER: Callable[..., Any] = urllib.request.urlopen
#: Where a file is kept in the storage: its SHA-256.
PREFIX = "sha256/"
#: The largest object sent in one request.
MAX_BYTES = 300 * 1024 * 1024
#: Seconds to wait for one request.
TIMEOUT = 300
#: The kinds of storage ``hosting.json`` may name.
KINDS = ("folder", "s3", "cloudflare-r2")
#: The SHA-256 of nothing, sent with every S3 request that has no body.
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


def key(sha256: str) -> str:
    """Return the storage key of a file with this SHA-256."""
    return PREFIX + sha256


class Storage(Protocol):
    """Where copies of a notebook's data are kept: list, store and fetch by key."""

    name: str

    def keys(self, prefix: str = PREFIX) -> set[str]:
        """Return every key that starts with ``prefix``."""

    def put(self, name: str, body: bytes) -> None:
        """Store ``body`` under ``name``."""

    def get(self, name: str) -> bytes | None:
        """Return what is stored under ``name``, or None when nothing is."""


class Folder:
    """
    Storage in a folder on this machine or a mounted drive.

    Parameters
    ----------
    path : Path
        The folder. It must exist: a missing folder is usually a drive that is
        not mounted, and silently creating it would store the copies on the
        wrong disk.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self.name = str(self.path)

    def _ready(self) -> Path:
        if not self.path.is_dir():
            raise JournalError(f"the storage folder {self.path} does not exist (is the drive"
                               " mounted?); create it first if it is new")
        return self.path

    def keys(self, prefix: str = PREFIX) -> set[str]:
        """Return every stored key that starts with ``prefix``."""
        root = self._ready()
        return {p.relative_to(root).as_posix() for p in root.rglob("*")
                if p.is_file() and not p.name.startswith(".") and
                p.relative_to(root).as_posix().startswith(prefix)}

    def put(self, name: str, body: bytes) -> None:
        """Write ``body`` under ``name``, whole or not at all."""
        target = self._ready() / name
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".partial-")
        with os.fdopen(handle, "wb") as sink:
            sink.write(body)
        os.replace(temp, target)

    def get(self, name: str) -> bytes | None:
        """Return the file stored under ``name``, or None."""
        path = self._ready() / name
        return path.read_bytes() if path.is_file() else None


class _Http:
    """Sending requests and turning HTTP failures into refusals that name the storage."""

    name: str
    opener: Callable[..., Any] | None

    def _open(self, request: urllib.request.Request) -> bytes:
        try:
            with (self.opener or OPENER)(request, timeout=TIMEOUT) as answer:
                return bytes(answer.read())
        except urllib.error.HTTPError as exc:
            said = exc.read().decode(errors="replace")[:300]
            raise JournalError(f"storage {self.name}: {request.get_method()} answered {exc.code}:"
                               f" {said}") from exc
        except urllib.error.URLError as exc:
            raise JournalError(f"storage {self.name}: {request.get_method()} failed:"
                               f" {exc.reason}") from exc

    def get(self, name: str) -> bytes | None:
        """Return the object stored under ``name``, or None when there is none."""
        try:
            return self._fetch(name)
        except JournalError as exc:
            if " answered 404" in str(exc):
                return None
            raise

    def _fetch(self, name: str) -> bytes:
        raise NotImplementedError


class CloudflareR2(_Http):
    """
    A Cloudflare R2 bucket reached through the Cloudflare API.

    Parameters
    ----------
    account_id : str
        The Cloudflare account.
    bucket : str
        The bucket.
    token : str
        A Cloudflare API token with Workers R2 Storage: Edit.
    opener : callable, optional
        Opens a request; defaults to :data:`OPENER`.
    """

    API = "https://api.cloudflare.com/client/v4"

    def __init__(self, account_id: str, bucket: str, token: str,
                 opener: Callable[..., Any] | None = None) -> None:
        self.name = bucket
        self.base = f"{self.API}/accounts/{account_id}/r2/buckets/{urllib.parse.quote(bucket)}/objects"
        self.token = token
        self.opener = opener

    def _send(self, method: str, url: str, body: bytes | None = None) -> bytes:
        request = urllib.request.Request(url, data=body, method=method,
                                         headers={"Authorization": f"Bearer {self.token}"})
        if body is not None:
            request.add_header("Content-Type", "application/octet-stream")
        return self._open(request)

    def keys(self, prefix: str = PREFIX) -> set[str]:
        """Return every key in the bucket that starts with ``prefix``, page by page."""
        found: set[str] = set()
        cursor = ""
        while True:
            query = {"prefix": prefix, "per_page": "1000", **({"cursor": cursor} if cursor else {})}
            page = json.loads(self._send("GET", f"{self.base}?{urllib.parse.urlencode(query)}"))
            if not page.get("success", False):
                raise JournalError(f"storage {self.name}: listing failed: {page.get('errors')}")
            found.update(item["key"] for item in page.get("result") or [])
            info = page.get("result_info") or {}
            cursor = info.get("cursor") or ""
            if not info.get("is_truncated") or not cursor:
                return found

    def put(self, name: str, body: bytes) -> None:
        """Store ``body`` under the key ``name``."""
        self._send("PUT", f"{self.base}/{urllib.parse.quote(name)}", body)

    def _fetch(self, name: str) -> bytes:
        return self._send("GET", f"{self.base}/{urllib.parse.quote(name)}")


def _quote(text: str, safe: str = "-_.~") -> str:
    """Percent-encode as Signature Version 4 requires."""
    return urllib.parse.quote(text, safe=safe)


def _hmac(secret: bytes, text: str) -> bytes:
    return hmac.new(secret, text.encode(), hashlib.sha256).digest()


def sign_v4(method: str, url: str, headers: dict[str, str], payload_sha256: str, region: str,
            access_key: str, secret_key: str, when: datetime.datetime,
            service: str = "s3") -> dict[str, str]:
    """
    Sign a request with AWS Signature Version 4.

    Parameters
    ----------
    method, url : str
        The request. The URL's query, if any, is part of what is signed.
    headers : dict[str, str]
        Headers to sign besides ``host``, ``x-amz-content-sha256`` and
        ``x-amz-date``, which are added.
    payload_sha256 : str
        SHA-256 of the body, in hex.
    region, access_key, secret_key : str
        Where and as whom.
    when : datetime.datetime
        The request's time, in UTC.
    service : str
        The service signed for.

    Returns
    -------
    dict[str, str]
        Every header to send, ``Authorization`` included.
    """
    parts = urllib.parse.urlsplit(url)
    stamp = when.strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    signed = {k.lower(): " ".join(v.split()) for k, v in headers.items()}
    signed.update({"host": parts.netloc, "x-amz-content-sha256": payload_sha256,
                   "x-amz-date": stamp})
    names = sorted(signed)
    query = sorted(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    canonical = "\n".join([
        method,
        _quote(urllib.parse.unquote(parts.path) or "/", safe="-_.~/"),
        "&".join(f"{_quote(k)}={_quote(v)}" for k, v in query),
        "".join(f"{n}:{signed[n]}\n" for n in names),
        ";".join(names),
        payload_sha256,
    ])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope,
                         hashlib.sha256(canonical.encode()).hexdigest()])
    signing = _hmac(_hmac(_hmac(_hmac(f"AWS4{secret_key}".encode(), day), region), service),
                    "aws4_request")
    signature = hmac.new(signing, to_sign.encode(), hashlib.sha256).hexdigest()
    out = {k: v for k, v in headers.items()}
    out.update({"x-amz-content-sha256": payload_sha256, "x-amz-date": stamp,
                "Authorization": f"AWS4-HMAC-SHA256 Credential={access_key}/{scope},"
                                 f" SignedHeaders={';'.join(names)}, Signature={signature}"})
    return out


class S3(_Http):
    """
    A bucket on any service that speaks the Amazon S3 protocol.

    Parameters
    ----------
    endpoint : str
        The service's address, such as ``https://s3.eu-west-1.amazonaws.com``
        or ``https://<account>.r2.cloudflarestorage.com``.
    bucket : str
        The bucket.
    region : str
        The bucket's region (``auto`` for Cloudflare R2).
    access_key, secret_key : str
        The credentials.
    virtual_host : bool
        Address the bucket as ``<bucket>.<endpoint host>`` instead of
        ``<endpoint>/<bucket>``.
    opener : callable, optional
        Opens a request; defaults to :data:`OPENER`.
    clock : callable, optional
        Returns the current UTC time; replaced in tests.
    """

    NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"

    def __init__(self, endpoint: str, bucket: str, region: str, access_key: str, secret_key: str,
                 virtual_host: bool = False, opener: Callable[..., Any] | None = None,
                 clock: Callable[[], datetime.datetime] | None = None) -> None:
        self.name = bucket
        parts = urllib.parse.urlsplit(endpoint.rstrip("/"))
        if virtual_host:
            self.base = f"{parts.scheme}://{bucket}.{parts.netloc}"
        else:
            self.base = f"{parts.scheme}://{parts.netloc}/{_quote(bucket)}"
        self.region, self.access_key, self.secret_key = region, access_key, secret_key
        self.opener = opener
        self.clock = clock or (lambda: datetime.datetime.now(datetime.UTC))

    def _send(self, method: str, url: str, body: bytes | None = None) -> bytes:
        digest = hashlib.sha256(body).hexdigest() if body is not None else EMPTY_SHA256
        headers = {"Content-Type": "application/octet-stream"} if body is not None else {}
        signed = sign_v4(method, url, headers, digest, self.region, self.access_key,
                         self.secret_key, self.clock())
        return self._open(urllib.request.Request(url, data=body, method=method, headers=signed))

    def _object(self, name: str) -> str:
        return f"{self.base}/{_quote(name, safe='-_.~/')}"

    def keys(self, prefix: str = PREFIX) -> set[str]:
        """Return every key in the bucket that starts with ``prefix`` (ListObjectsV2, page by page)."""
        found: set[str] = set()
        token = ""
        while True:
            query = {"list-type": "2", "prefix": prefix,
                     **({"continuation-token": token} if token else {})}
            url = f"{self.base}/?" + "&".join(f"{_quote(k)}={_quote(v)}"
                                             for k, v in sorted(query.items()))
            page = ElementTree.fromstring(self._send("GET", url))
            found.update(e.text or "" for e in page.iter(f"{self.NS}Key"))
            more = (page.findtext(f"{self.NS}IsTruncated") or "").lower() == "true"
            token = page.findtext(f"{self.NS}NextContinuationToken") or ""
            if not more or not token:
                return found

    def put(self, name: str, body: bytes) -> None:
        """Store ``body`` under the key ``name``."""
        self._send("PUT", self._object(name), body)

    def _fetch(self, name: str) -> bytes:
        return self._send("GET", self._object(name))


def parse_settings(raw: dict[str, Any], where: Path) -> dict[str, Any] | None:
    """
    Read the storage part of a notebook's ``hosting.json``.

    The forms accepted::

        "storage": {"type": "folder", "path": "/Volumes/LabShare/notebook-data"}
        "storage": {"type": "s3", "endpoint": "https://s3.eu-west-1.amazonaws.com",
                    "bucket": "lab-notebook-data", "region": "eu-west-1",
                    "virtual_host": false, "credentials_file": "~/.config/maria/s3.json"}
        "storage": {"type": "cloudflare-r2", "bucket": "lab-notebook-data"}
        "data_bucket": "lab-notebook-data"      (the older spelling of cloudflare-r2)

    Returns
    -------
    dict[str, Any] or None
        The storage settings with ``type`` set; None when no storage is named.

    Raises
    ------
    JournalError
        When the storage is of an unknown type or lacks what its type needs.
    """
    spec = raw.get("storage")
    if spec is None and raw.get("data_bucket") is not None:
        spec = {"type": "cloudflare-r2", "bucket": raw["data_bucket"]}
    if spec is None:
        return None
    if not isinstance(spec, dict) or spec.get("type") not in KINDS:
        raise JournalError(f"{where}: storage must be an object whose type is one of {list(KINDS)}")
    needs = {"folder": ("path",), "s3": ("endpoint", "bucket", "region"),
             "cloudflare-r2": ("bucket",)}[spec["type"]]
    for name in needs:
        if not isinstance(spec.get(name), str) or not spec[name]:
            raise JournalError(f"{where}: {spec['type']} storage needs {name}")
    if spec["type"] == "cloudflare-r2" and not raw.get("account_id"):
        raise JournalError(f"{where}: cloudflare-r2 storage needs account_id")
    if not isinstance(spec.get("virtual_host", False), bool):
        raise JournalError(f"{where}: virtual_host must be true or false")
    return dict(spec)


def s3_credentials(spec: dict[str, Any]) -> tuple[str, str]:
    """
    Return the S3 access key and secret.

    They are read from ``MARIA_S3_ACCESS_KEY_ID`` and
    ``MARIA_S3_SECRET_ACCESS_KEY``, then ``AWS_ACCESS_KEY_ID`` and
    ``AWS_SECRET_ACCESS_KEY``, then the JSON file named by ``credentials_file``
    (``{"access_key_id": "...", "secret_access_key": "..."}``), never from
    ``hosting.json`` itself.
    """
    for pair in (("MARIA_S3_ACCESS_KEY_ID", "MARIA_S3_SECRET_ACCESS_KEY"),
                 ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")):
        found = [os.environ.get(name, "").strip() for name in pair]
        if all(found):
            return found[0], found[1]
    path = spec.get("credentials_file")
    if path:
        file = Path(path).expanduser()
        try:
            data = json.loads(file.read_text())
            return str(data["access_key_id"]), str(data["secret_access_key"])
        except (OSError, ValueError, KeyError) as exc:
            raise JournalError(f"cannot read S3 credentials from {file}: {exc}") from exc
    raise JournalError("no S3 credentials: set MARIA_S3_ACCESS_KEY_ID and"
                       " MARIA_S3_SECRET_ACCESS_KEY, or name a credentials_file in hosting.json")


def open_storage(config: dict[str, Any], token: Callable[[], str]) -> Storage:
    """
    Return the storage a notebook's hosting settings name.

    Parameters
    ----------
    config : dict[str, Any]
        Settings from :func:`maria.deploy.settings`, with ``storage`` set.
    token : callable
        Returns the Cloudflare API token; called only for ``cloudflare-r2``.
    """
    spec = config.get("storage")
    if not spec:
        raise JournalError("hosting.json names no storage, so there is nowhere to copy the data")
    if spec["type"] == "folder":
        return Folder(Path(spec["path"]))
    if spec["type"] == "s3":
        access, secret = s3_credentials(spec)
        return S3(spec["endpoint"], spec["bucket"], spec["region"], access, secret,
                  virtual_host=bool(spec.get("virtual_host", False)))
    return CloudflareR2(config["account_id"], spec["bucket"], token())


def _kept(path: str, keep_local: Iterable[Path]) -> bool:
    """True when ``path`` is one of, or inside one of, the ``keep_local`` paths."""
    here = Path(path)
    for kept in keep_local:
        kept = Path(kept).expanduser().resolve()
        if here == kept or kept in here.parents:
            return True
    return False


def records(book: Notebook) -> dict[str, dict[str, Any]]:
    """
    Return every raw data file the notebook records, once per SHA-256.

    Returns
    -------
    dict[str, dict[str, Any]]
        SHA-256 to ``path``, ``bytes`` and ``entry`` (the first entry that
        records it).
    """
    found: dict[str, dict[str, Any]] = {}
    for entry in book.entries():
        for data in entry.get("data") or []:
            found.setdefault(data["sha256"], {"path": data["path"], "bytes": data["bytes"],
                                              "entry": entry["id"]})
    return found


def store(book: Notebook, storage: Storage, keep_local: Iterable[Path] = ()) -> dict[str, int]:
    """
    Copy every recorded data file that the storage does not hold yet.

    Parameters
    ----------
    book : Notebook
        The notebook, on the machine that holds its data.
    storage : Storage
        Where to copy it.
    keep_local : iterable of Path
        Files or folders never sent.

    Returns
    -------
    dict[str, int]
        ``stored`` (files sent now), ``bytes`` (their size), ``already``
        (files the storage held) and ``kept_local``.

    Raises
    ------
    JournalError
        When a file is missing, has changed since it was recorded, is too
        large for one request, or the storage refuses. Files sent before the
        failure stay stored, so running again resumes.
    """
    keep = list(keep_local)
    held = storage.keys()
    done = {"stored": 0, "bytes": 0, "already": 0, "kept_local": 0}
    for sha, rec in records(book).items():
        if _kept(rec["path"], keep):
            done["kept_local"] += 1
            continue
        if key(sha) in held:
            done["already"] += 1
            continue
        path = Path(rec["path"])
        if not path.is_file():
            raise JournalError(f"{rec['entry']}: data file {path} is not on this machine, so it"
                               " cannot be stored")
        if path.stat().st_size > MAX_BYTES:
            raise JournalError(f"{rec['entry']}: data file {path} is larger than one request allows"
                               f" ({MAX_BYTES // (1024 * 1024)} MB)")
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != sha:
            raise JournalError(f"{rec['entry']}: data file {path} has changed since it was recorded,"
                               " so it is not stored")
        storage.put(key(sha), body)
        done["stored"] += 1
        done["bytes"] += len(body)
    return done


def check(book: Notebook, storage: Storage, keep_local: Iterable[Path] = ()) -> list[str]:
    """
    Read every stored copy back and compare it with the record.

    Returns
    -------
    list[str]
        One problem per file the storage lacks or holds damaged; empty when
        every copy matches.
    """
    keep = list(keep_local)
    problems = []
    for sha, rec in records(book).items():
        if _kept(rec["path"], keep):
            continue
        body = storage.get(key(sha))
        if body is None:
            problems.append(f"{rec['entry']}: data file {rec['path']} is not in the storage")
        elif hashlib.sha256(body).hexdigest() != sha or len(body) != rec["bytes"]:
            problems.append(f"{rec['entry']}: the stored copy of {rec['path']} does not match"
                            " its record")
    return problems


def _writable(folder: Path, who: str) -> None:
    """Refuse unless ``folder`` exists as a writable folder, or could be created as one."""
    probe = folder
    while not os.path.lexists(probe):
        if probe.parent == probe:
            break
        probe = probe.parent
    if not probe.is_dir():
        raise JournalError(f"{who}: {probe} is not a folder, so {folder} cannot be written;"
                           " nothing was moved or restored")
    if not os.access(probe, os.W_OK | os.X_OK):
        raise JournalError(f"{who}: {probe} cannot be written to; nothing was moved or restored")


#: Hard-link a symbolic link itself, not the file it points to, where the system allows it.
_NO_FOLLOW: dict[str, bool] = {"follow_symlinks": False} if os.link in os.supports_follow_symlinks else {}


def _place(temp: Path | str, path: Path | str) -> None:
    """
    Put a staged copy at ``path``, never replacing a file that stands there.

    A hard link creates the file only if nothing is at ``path``, in one step, so a file that
    someone writes there at the last moment is kept and FileExistsError is raised. Where the
    drive does not allow hard links, the check and the rename are two steps instead.
    """
    try:
        os.link(temp, path, **_NO_FOLLOW)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, "a file now stands here", str(path)) from None
        os.replace(temp, path)
        return
    os.unlink(temp)


def _move_aside(source: Path, target: Path) -> None:
    """
    Move a changed file to ``target``, never replacing a file that stands there.

    On one drive the file is hard-linked at ``target``, which fails if anything is there, and
    then removed from ``source``. Across drives it is copied to a new temporary name beside
    ``target`` (a symbolic link is copied as a link) and put in place the same way
    (``_place``). A file found at ``target`` raises
    FileExistsError and ``source`` is left as it was.
    """
    try:
        os.link(source, target, **_NO_FOLLOW)
    except FileExistsError:
        raise
    except OSError:
        temp = target.parent / f".partial-{uuid.uuid4().hex}"
        try:
            shutil.copy2(source, temp, follow_symlinks=False)
            _place(temp, target)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
    os.unlink(source)


def restore(book: Notebook, storage: Storage, ids: list[str] | None,
            aside: Path | None = None, keep_local: Iterable[Path] = ()) -> dict[str, int]:
    """
    Bring an entry's sealed data files back from storage, checked against their fingerprints.

    A missing file is written back. A file that still matches its seal is left alone. A file
    that was changed after it was recorded is never overwritten silently: without ``aside``
    the restore is refused, and with it the changed file is moved into that folder under its
    own name first (across drives if need be). Every copy is fetched, checked and staged in
    a temporary file beside its destination before any file is moved or replaced, so memory
    holds one file at a time and a refusal leaves nothing behind.

    Parameters
    ----------
    book : Notebook
        The notebook.
    storage : Storage
        Where the copies are.
    ids : list[str] | None
        The entries whose data to restore; None for every entry.
    aside : Path | None
        A folder to move changed files into, so their newer contents are kept.
    keep_local : iterable of Path
        Files never sent to storage, which therefore cannot be restored and are skipped.

    Returns
    -------
    dict[str, int]
        ``restored``, ``intact``, ``moved_aside`` and ``kept_local`` (files kept on the
        keeper's machine only, which storage never holds and which are skipped).

    Raises
    ------
    JournalError
        When an entry does not exist, a folder stands where a file belongs, a file was
        changed and no ``aside`` folder is given, ``aside`` is not a folder or already has
        that name, a folder to write into is blocked or not writable, or a copy is missing
        from storage or does not match its fingerprint. Nothing is written in any of these
        cases; an error from the system part way through is reported with what was done.
    """
    entries = book.entries()
    known = {e["id"]: e for e in entries}
    unknown = [i for i in ids or [] if i not in known]
    if unknown:
        raise JournalError(f"no such entries: {unknown}")
    chosen = [known[i] for i in ids] if ids else entries
    wanted: dict[str, dict[str, Any]] = {}
    for entry in chosen:
        for data in entry.get("data") or []:
            wanted.setdefault(data["path"], {**data, "entry": entry["id"]})
    keep = list(keep_local)
    intact, missing, changed, kept = [], [], [], []
    for path_text, rec in wanted.items():
        path = Path(path_text)
        if _kept(path_text, keep):
            kept.append(rec)
        elif path.is_dir():
            raise JournalError(f"{rec['entry']}: a folder now stands at {path}, where a recorded data"
                               " file belongs; move it, then restore")
        elif not os.path.lexists(path):
            missing.append(rec)
        elif path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == rec["sha256"]:
            intact.append(rec)
        else:
            changed.append(rec)
    if changed and aside is None:
        raise JournalError("these files were changed after they were recorded: "
                           + ", ".join(r["path"] for r in changed)
                           + "; nothing was overwritten. Name a folder to keep the changed"
                           " versions in with --aside DIR, and they are moved there first")
    moves: list[tuple[Path, Path]] = []
    if aside is not None and changed:
        aside = Path(aside).expanduser().resolve()
        if os.path.lexists(aside) and not aside.is_dir():
            raise JournalError(f"--aside {aside} is not a folder; nothing was moved or restored")
        _writable(aside, "--aside")
        names: set[str] = set()
        for rec in changed:
            target = aside / Path(rec["path"]).name
            if os.path.lexists(target) or target.name in names:
                raise JournalError(f"{target} already exists; nothing was moved or restored."
                                   " Choose another --aside folder")
            names.add(target.name)
            moves.append((Path(rec["path"]), target))
    targets = {Path(rec["path"]).resolve() for rec in missing + changed}
    if aside is not None and changed:
        clash = [t for t in targets if t == aside or t in aside.parents]
        if clash:
            raise JournalError(f"--aside {aside} is, or lies inside, {clash[0]}, which is being"
                               " restored; nothing was moved or restored. Choose another --aside folder")
    for _, target in moves:
        if target.resolve() in targets:
            raise JournalError(f"{target} is also being restored, so a changed file moved there would"
                               " be overwritten; nothing was moved or restored. Choose another"
                               " --aside folder")
    for rec in missing + changed:
        _writable(Path(rec["path"]).parent, rec["entry"])
    umask = os.umask(0)
    os.umask(umask)
    staged: list[tuple[Path, str]] = []
    made: list[Path] = []

    def clean_up() -> None:
        """Remove every staged copy and every folder this restore created, newest first."""
        for _, temp in staged:
            Path(temp).unlink(missing_ok=True)
        for folder in reversed(made):
            with contextlib.suppress(OSError):
                folder.rmdir()

    def make_folders(folder: Path) -> None:
        """Create ``folder`` and any missing parents, remembering each one created."""
        missing_parents = []
        while not os.path.lexists(folder):
            missing_parents.append(folder)
            folder = folder.parent
        for new in reversed(missing_parents):
            new.mkdir()
            made.append(new)

    try:
        for rec in missing + changed:
            body = storage.get(key(rec["sha256"]))
            if body is None:
                raise JournalError(f"{rec['entry']}: storage {storage.name} has no copy of"
                                   f" {rec['path']}; nothing was restored")
            if hashlib.sha256(body).hexdigest() != rec["sha256"]:
                raise JournalError(f"{rec['entry']}: the stored copy of {rec['path']} does not match"
                                   " its fingerprint; nothing was restored")
            path = Path(rec["path"])
            mode = path.stat().st_mode & 0o777 if path.is_file() else 0o666 & ~umask
            make_folders(path.parent)
            handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
            staged.append((path, temp))
            with os.fdopen(handle, "wb") as sink:
                sink.write(body)
            os.chmod(temp, mode)
            del body
    except OSError as exc:
        clean_up()
        raise JournalError(f"could not stage the restored copies ({exc}); nothing was restored") from exc
    except BaseException:
        clean_up()
        raise
    appeared = [rec["path"] for rec in missing if os.path.lexists(rec["path"])]
    appeared += [str(target) for _, target in moves if os.path.lexists(target)]
    if appeared:
        clean_up()
        raise JournalError("these files appeared while the stored copies were fetched: "
                           + ", ".join(appeared) + "; nothing was moved or restored, and they"
                           " were left as they are. Run restore again to check them")
    done_paths: list[str] = []
    try:
        for source, target in moves:
            make_folders(target.parent)
            _move_aside(source, target)
            done_paths.append(f"moved {source} to {target}")
        for path, temp in staged:
            _place(temp, path)
            done_paths.append(f"restored {path}")
    except BaseException as exc:
        for _, temp in staged:
            Path(temp).unlink(missing_ok=True)
        if isinstance(exc, OSError):
            raise JournalError(f"restoring stopped part way ({exc}); done so far: "
                               + ("; ".join(done_paths) or "nothing")) from exc
        raise
    return {"restored": len(staged), "intact": len(intact), "moved_aside": len(moves),
            "kept_local": len(kept)}
