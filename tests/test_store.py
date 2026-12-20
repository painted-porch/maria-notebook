"""
Unit tests for copying a notebook's raw data to its storage and checking the copies.

Three kinds of storage are tested: a folder, an S3 bucket served by an
in-memory fake that speaks the S3 protocol, and a Cloudflare R2 bucket served
by an in-memory fake of the Cloudflare API. The S3 request signer is checked
against the worked examples AWS publishes for Signature Version 4.
"""

import datetime
import hashlib
import io
import json
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pytest

from maria import cli, deploy, journal, store

pytestmark = pytest.mark.unit

ACCOUNT = "acct123"
BUCKET = "nb-data"
R2_BASE = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/r2/buckets/{BUCKET}/objects"
S3_ENDPOINT = "https://s3.example-region.example.com"


def http_error(url: str, code: int, body: bytes) -> urllib.error.HTTPError:
    """An HTTP error whose body can be read."""
    return urllib.error.HTTPError(url, code, "error", {}, io.BytesIO(body))  # type: ignore[arg-type]


class FakeR2:
    """An R2 bucket behind the Cloudflare API, kept in memory; records every request."""

    def __init__(self, page: int = 1000) -> None:
        self.objects: dict[str, bytes] = {}
        self.requests: list[tuple[str, str]] = []
        self.page = page
        self.fail_puts = 0

    def __call__(self, request: Any, timeout: float = 0) -> io.BytesIO:
        url, method = request.full_url, request.get_method()
        self.requests.append((method, url))
        assert request.get_header("Authorization") == "Bearer tok"
        parsed = urllib.parse.urlsplit(url)
        base = urllib.parse.urlsplit(R2_BASE).path
        name = urllib.parse.unquote(parsed.path[len(base) + 1:])
        if method == "GET" and not name:
            query = urllib.parse.parse_qs(parsed.query)
            names = sorted(k for k in self.objects if k.startswith(query.get("prefix", [""])[0]))
            start = int(query.get("cursor", ["0"])[0])
            more = start + self.page < len(names)
            body = {"success": True, "errors": [],
                    "result": [{"key": k} for k in names[start:start + self.page]],
                    "result_info": {"is_truncated": more,
                                    "cursor": str(start + self.page) if more else ""}}
            return io.BytesIO(json.dumps(body).encode())
        if method == "PUT":
            if self.fail_puts:
                self.fail_puts -= 1
                raise http_error(url, 500, b'{"errors":[{"message":"boom"}]}')
            self.objects[name] = request.data
            return io.BytesIO(b'{"success":true,"result":{}}')
        if method == "GET":
            if name not in self.objects:
                raise http_error(url, 404, b'{"errors":[{"code":10007}]}')
            return io.BytesIO(self.objects[name])
        raise AssertionError(f"unexpected {method} {url}")


class FakeS3:
    """A path-style S3 bucket kept in memory; checks each request is signed for it."""

    def __init__(self, page: int = 1000) -> None:
        self.objects: dict[str, bytes] = {}
        self.requests: list[tuple[str, str]] = []
        self.page = page

    def __call__(self, request: Any, timeout: float = 0) -> io.BytesIO:
        url, method = request.full_url, request.get_method()
        self.requests.append((method, url))
        auth = request.get_header("Authorization")
        assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKID/") and "/eu-test/s3/aws4_request" in auth
        body = request.data or b""
        assert request.get_header("X-amz-content-sha256") == hashlib.sha256(body).hexdigest()
        parsed = urllib.parse.urlsplit(url)
        assert parsed.path.startswith(f"/{BUCKET}/")
        name = urllib.parse.unquote(parsed.path[len(BUCKET) + 2:])
        if method == "GET" and not name:
            query = dict(urllib.parse.parse_qsl(parsed.query))
            assert query["list-type"] == "2"
            names = sorted(k for k in self.objects if k.startswith(query.get("prefix", "")))
            start = int(query.get("continuation-token", "0"))
            chunk = names[start:start + self.page]
            more = start + self.page < len(names)
            xml = ('<?xml version="1.0" encoding="UTF-8"?>'
                   '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                   + "".join(f"<Contents><Key>{escape(k)}</Key></Contents>" for k in chunk)
                   + f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>"
                   + (f"<NextContinuationToken>{start + self.page}</NextContinuationToken>" if more else "")
                   + "</ListBucketResult>")
            return io.BytesIO(xml.encode())
        if method == "PUT":
            self.objects[name] = body
            return io.BytesIO(b"")
        if method == "GET":
            if name not in self.objects:
                raise http_error(url, 404, b"<Error><Code>NoSuchKey</Code></Error>")
            return io.BytesIO(self.objects[name])
        raise AssertionError(f"unexpected {method} {url}")


@pytest.fixture
def r2() -> FakeR2:
    """An empty fake R2 bucket."""
    return FakeR2()


@pytest.fixture
def bucket(r2: FakeR2) -> store.CloudflareR2:
    """A Cloudflare R2 client talking to the fake."""
    return store.CloudflareR2(ACCOUNT, BUCKET, "tok", opener=r2)


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook with two entries recording three data files, one of them twice."""
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="y")
    runs = tmp_path / "runs"
    runs.mkdir()
    for name, text in (("a.json", "alpha"), ("b.json", "beta"), ("c.json", "gamma")):
        (runs / name).write_text(text)
    nb.add({"title": "one", "results": "r"}, author="J", data=[runs / "a.json", runs / "b.json"],
           no_code="test")
    nb.add({"title": "two", "results": "r"}, author="J", data=[runs / "a.json", runs / "c.json"],
           no_code="test")
    return nb


def sha(text: str) -> str:
    """SHA-256 of a text, as Maria records it."""
    return hashlib.sha256(text.encode()).hexdigest()


ALL = {f"sha256/{sha(t)}" for t in ("alpha", "beta", "gamma")}


class TestStore:
    """Every data file reaches the storage once, under its hash."""

    def test_each_file_is_stored_under_its_hash(self, book: journal.Notebook,
                                                bucket: store.CloudflareR2, r2: FakeR2) -> None:
        """Three distinct files are stored, keyed by SHA-256; the shared one once."""
        done = store.store(book, bucket)
        assert set(r2.objects) == ALL and r2.objects[f"sha256/{sha('alpha')}"] == b"alpha"
        assert done["stored"] == 3 and done["already"] == 0

    def test_a_second_run_sends_nothing(self, book: journal.Notebook, bucket: store.CloudflareR2,
                                        r2: FakeR2) -> None:
        """What the storage already holds is not sent again."""
        store.store(book, bucket)
        r2.requests.clear()
        done = store.store(book, bucket)
        assert done["stored"] == 0 and done["already"] == 3
        assert [m for m, _ in r2.requests] == ["GET"]

    def test_a_run_that_failed_part_way_resumes(self, book: journal.Notebook,
                                                bucket: store.CloudflareR2, r2: FakeR2) -> None:
        """A failed upload stops the run; the next run sends only what is missing."""
        store.store(book, bucket)
        del r2.objects[f"sha256/{sha('beta')}"], r2.objects[f"sha256/{sha('gamma')}"]
        r2.fail_puts = 1
        with pytest.raises(journal.JournalError, match="500"):
            store.store(book, bucket)
        done = store.store(book, bucket)
        assert done["already"] + done["stored"] == 3 and len(r2.objects) == 3

    def test_a_changed_file_is_not_stored_under_the_old_hash(
            self, book: journal.Notebook, bucket: store.CloudflareR2, r2: FakeR2) -> None:
        """A file that no longer matches its record is refused, and nothing wrong is stored."""
        (book.root.parent / "runs" / "b.json").write_text("changed")
        with pytest.raises(journal.JournalError, match="changed"):
            store.store(book, bucket)
        assert f"sha256/{sha('beta')}" not in r2.objects
        assert all(hashlib.sha256(v).hexdigest() == k.split("/")[1] for k, v in r2.objects.items())

    def test_a_missing_file_is_named(self, book: journal.Notebook, bucket: store.CloudflareR2) -> None:
        """A file not on this machine cannot be stored, and the refusal names it."""
        (book.root.parent / "runs" / "c.json").unlink()
        with pytest.raises(journal.JournalError, match=r"c\.json"):
            store.store(book, bucket)

    def test_files_kept_local_are_never_sent(self, book: journal.Notebook,
                                             bucket: store.CloudflareR2, r2: FakeR2) -> None:
        """A file named in keep_local stays on this machine."""
        done = store.store(book, bucket, keep_local=[book.root.parent / "runs" / "b.json"])
        assert f"sha256/{sha('beta')}" not in r2.objects and done["kept_local"] == 1

    def test_a_long_listing_is_read_page_by_page(self, book: journal.Notebook, r2: FakeR2) -> None:
        """The bucket's listing is followed past its first page."""
        r2.page = 1
        bucket = store.CloudflareR2(ACCOUNT, BUCKET, "tok", opener=r2)
        store.store(book, bucket)
        r2.requests.clear()
        assert store.store(book, bucket)["stored"] == 0
        assert len(r2.requests) == 3

    def test_the_key_is_the_last_part_of_the_api_address(self, bucket: store.CloudflareR2,
                                                         r2: FakeR2) -> None:
        """The object's key is placed in the Cloudflare API address."""
        bucket.put("sha256/abc", b"x")
        assert r2.requests[-1] == ("PUT", f"{R2_BASE}/sha256/abc")


class TestCheck:
    """The stored copies are read back and compared with the record."""

    def test_good_copies_pass(self, book: journal.Notebook, bucket: store.CloudflareR2) -> None:
        """Every stored copy matches its hash."""
        store.store(book, bucket)
        assert store.check(book, bucket) == []

    def test_a_missing_copy_is_reported(self, book: journal.Notebook, bucket: store.CloudflareR2,
                                        r2: FakeR2) -> None:
        """A file the storage lacks is named with the entry that records it."""
        store.store(book, bucket)
        del r2.objects[f"sha256/{sha('gamma')}"]
        problems = store.check(book, bucket)
        assert len(problems) == 1 and "M-0002" in problems[0] and "not in the storage" in problems[0]

    def test_a_damaged_copy_is_reported(self, book: journal.Notebook, bucket: store.CloudflareR2,
                                        r2: FakeR2) -> None:
        """A stored copy whose bytes no longer hash to its key is caught."""
        store.store(book, bucket)
        r2.objects[f"sha256/{sha('alpha')}"] = b"tampered"
        problems = store.check(book, bucket)
        assert len(problems) == 1 and "does not match" in problems[0]

    def test_kept_local_files_are_not_expected(self, book: journal.Notebook,
                                               bucket: store.CloudflareR2) -> None:
        """A file kept local is not reported missing from the storage."""
        runs = book.root.parent / "runs"
        store.store(book, bucket, keep_local=[runs])
        assert store.check(book, bucket, keep_local=[runs]) == []

    def test_the_check_needs_no_local_files(self, book: journal.Notebook,
                                            bucket: store.CloudflareR2) -> None:
        """Away from this machine the storage alone proves the data."""
        store.store(book, bucket)
        for f in (book.root.parent / "runs").iterdir():
            f.unlink()
        assert store.check(book, bucket) == []


class TestFolder:
    """A folder on a mounted drive or synced service holds the copies as files."""

    def test_store_and_check_through_a_folder(self, book: journal.Notebook, tmp_path: Path) -> None:
        """The copies are plain files named by hash, and they check out."""
        share = tmp_path / "share"
        share.mkdir()
        folder = store.Folder(share)
        assert store.store(book, folder)["stored"] == 3
        assert {p.relative_to(share).as_posix() for p in share.rglob("*") if p.is_file()} == ALL
        assert store.check(book, folder) == []

    def test_a_missing_folder_is_refused_not_created(self, book: journal.Notebook,
                                                     tmp_path: Path) -> None:
        """An unmounted drive is not silently replaced by a new empty folder."""
        with pytest.raises(journal.JournalError, match="mounted"):
            store.store(book, store.Folder(tmp_path / "not-mounted"))
        assert not (tmp_path / "not-mounted").exists()

    def test_no_partial_file_is_left_behind(self, book: journal.Notebook, tmp_path: Path) -> None:
        """Copies are written whole: no temporary file remains after a store."""
        share = tmp_path / "share"
        share.mkdir()
        store.store(book, store.Folder(share))
        assert not [p for p in share.rglob(".partial-*")]


class TestS3:
    """Any S3-compatible service, through requests signed with Signature Version 4."""

    WHEN = datetime.datetime(2013, 5, 24, tzinfo=datetime.UTC)
    AKID = "AKIAIOSFODNN7EXAMPLE"
    SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"

    def signature(self, headers: dict[str, str]) -> str:
        return headers["Authorization"].rsplit("Signature=", 1)[1]

    def test_the_signer_matches_aws_example_get_object(self) -> None:
        """AWS's worked example: GET /test.txt with a Range header."""
        signed = store.sign_v4("GET", "https://examplebucket.s3.amazonaws.com/test.txt",
                               {"Range": "bytes=0-9"}, store.EMPTY_SHA256, "us-east-1",
                               self.AKID, self.SECRET, self.WHEN)
        assert self.signature(signed) == (
            "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
        assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in signed["Authorization"]

    def test_the_signer_matches_aws_example_put_object(self) -> None:
        """AWS's worked example: PUT /test$file.text with a body and extra headers."""
        body = b"Welcome to Amazon S3."
        signed = store.sign_v4("PUT", "https://examplebucket.s3.amazonaws.com/test$file.text",
                               {"Date": "Fri, 24 May 2013 00:00:00 GMT",
                                "x-amz-storage-class": "REDUCED_REDUNDANCY"},
                               hashlib.sha256(body).hexdigest(), "us-east-1",
                               self.AKID, self.SECRET, self.WHEN)
        assert self.signature(signed) == (
            "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd")

    def test_the_signer_matches_aws_example_list_objects(self) -> None:
        """AWS's worked example: GET /?max-keys=2&prefix=J."""
        signed = store.sign_v4("GET", "https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J",
                               {}, store.EMPTY_SHA256, "us-east-1", self.AKID, self.SECRET, self.WHEN)
        assert self.signature(signed) == (
            "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")

    @pytest.fixture
    def s3(self) -> FakeS3:
        return FakeS3()

    def client(self, fake: FakeS3) -> store.S3:
        return store.S3(S3_ENDPOINT, BUCKET, "eu-test", "AKID", "secret", opener=fake,
                        clock=lambda: self.WHEN)

    def test_store_and_check_through_s3(self, book: journal.Notebook, s3: FakeS3) -> None:
        """Files are put by key, listed, and read back."""
        client = self.client(s3)
        assert store.store(book, client)["stored"] == 3
        assert set(s3.objects) == ALL and store.check(book, client) == []

    def test_a_long_s3_listing_is_followed(self, book: journal.Notebook, s3: FakeS3) -> None:
        """The continuation token is followed until the listing ends."""
        s3.page = 1
        client = self.client(s3)
        store.store(book, client)
        s3.requests.clear()
        assert store.store(book, client)["stored"] == 0 and len(s3.requests) == 3

    def test_a_missing_s3_object_is_none(self, s3: FakeS3) -> None:
        """A 404 means the object is not stored, not that the storage failed."""
        assert self.client(s3).get("sha256/nothing") is None

    def test_virtual_host_addressing(self, s3: FakeS3) -> None:
        """With virtual_host the bucket is part of the host name."""
        client = store.S3("https://s3.amazonaws.com", "lab", "us-east-1", "AKID", "secret",
                          virtual_host=True)
        assert client.base == "https://lab.s3.amazonaws.com"


class TestSettings:
    """The storage is named in hosting.json."""

    def write(self, book: journal.Notebook, **raw: Any) -> None:
        (book.root / "hosting.json").write_text(json.dumps(raw))

    def test_no_storage_by_default(self, book: journal.Notebook) -> None:
        """A hosting.json that names no storage copies nothing."""
        self.write(book, worker="w", account_id=ACCOUNT)
        config = deploy.settings(book)
        assert config is not None and config["storage"] is None and config["keep_local"] == []

    def test_the_older_data_bucket_means_cloudflare_r2(self, book: journal.Notebook) -> None:
        """Notebooks set up with data_bucket keep working."""
        self.write(book, worker="w", account_id=ACCOUNT, data_bucket=BUCKET)
        config = deploy.settings(book)
        assert config is not None and config["storage"] == {"type": "cloudflare-r2", "bucket": BUCKET}

    def test_folder_storage_needs_no_viewer(self, book: journal.Notebook) -> None:
        """Storage alone is a valid hosting.json; nothing is uploaded to Cloudflare."""
        self.write(book, storage={"type": "folder", "path": "/srv/share"})
        config = deploy.settings(book)
        assert config is not None and config["worker"] is None
        assert isinstance(store.open_storage(config, lambda: "unused"), store.Folder)

    def test_keep_local_paths_are_expanded(self, book: journal.Notebook) -> None:
        """keep_local paths are expanded."""
        self.write(book, keep_local=["~/secret"])
        config = deploy.settings(book)
        assert config is not None and config["keep_local"] == [Path("~/secret").expanduser()]

    @pytest.mark.parametrize("raw, match", [
        ({"storage": {"type": "ftp"}}, "type"),
        ({"storage": {"type": "s3", "bucket": "b", "region": "r"}}, "endpoint"),
        ({"storage": {"type": "folder"}}, "path"),
        ({"storage": {"type": "cloudflare-r2", "bucket": "b"}}, "account_id"),
        ({"data_bucket": 3}, "data_bucket"),
        ({"keep_local": "one"}, "keep_local"),
        ({"worker": "w"}, "account_id"),
    ])
    def test_bad_settings_are_refused(self, book: journal.Notebook, raw: dict[str, Any],
                                      match: str) -> None:
        """A malformed setting is refused by name."""
        self.write(book, **raw)
        with pytest.raises(journal.JournalError, match=match):
            deploy.settings(book)

    def test_s3_credentials_come_from_the_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """MARIA_S3_* wins over AWS_*."""
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "aws-id")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
        monkeypatch.setenv("MARIA_S3_ACCESS_KEY_ID", "maria-id")
        monkeypatch.setenv("MARIA_S3_SECRET_ACCESS_KEY", "maria-secret")
        assert store.s3_credentials({}) == ("maria-id", "maria-secret")

    def test_s3_credentials_from_a_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without environment variables, the credentials file is read."""
        for name in ("MARIA_S3_ACCESS_KEY_ID", "MARIA_S3_SECRET_ACCESS_KEY",
                     "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            monkeypatch.delenv(name, raising=False)
        creds = tmp_path / "s3.json"
        creds.write_text(json.dumps({"access_key_id": "id", "secret_access_key": "sec"}))
        assert store.s3_credentials({"credentials_file": str(creds)}) == ("id", "sec")

    def test_no_s3_credentials_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing credentials are named, not guessed."""
        for name in ("MARIA_S3_ACCESS_KEY_ID", "MARIA_S3_SECRET_ACCESS_KEY",
                     "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(journal.JournalError, match="MARIA_S3_ACCESS_KEY_ID"):
            store.s3_credentials({})


class TestCommandLine:
    """``maria store``, ``maria verify --bucket`` and the copy inside ``maria publish``."""

    @pytest.fixture
    def hosted(self, book: journal.Notebook, r2: FakeR2, monkeypatch: pytest.MonkeyPatch) -> journal.Notebook:
        """The notebook names an R2 bucket and a Worker, the token is set, and R2 is the fake."""
        (book.root / "hosting.json").write_text(json.dumps(
            {"worker": "w", "account_id": ACCOUNT,
             "storage": {"type": "cloudflare-r2", "bucket": BUCKET}}))
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
        monkeypatch.setattr(store, "OPENER", r2)
        return book

    def fake_push_and_viewer(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        calls: list[str] = []
        monkeypatch.setattr(cli.publish, "publish", lambda book, anchor=False: calls.append("push") or {
            "commit": "c" * 40, "committed": True, "entries": 2, "anchors": 0, "anchor": None})
        monkeypatch.setattr(cli.deploy, "deploy", lambda book: calls.append("viewer") or {
            "worker": "w", "url": None, "site": book.root / "site"})
        return calls

    def test_store_copies_and_reports(self, hosted: journal.Notebook, r2: FakeR2,
                                      capsys: pytest.CaptureFixture[str]) -> None:
        """``maria store`` copies the files and says how many."""
        assert cli.main(["--notebook", str(hosted.root), "store"]) == 0
        assert len(r2.objects) == 3 and "stored 3" in capsys.readouterr().out

    def test_store_without_storage_says_how_to_name_one(self, book: journal.Notebook,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
        """A notebook with no storage is told how to name one."""
        assert cli.main(["--notebook", str(book.root), "store"]) == 2
        assert '"storage"' in capsys.readouterr().err

    def test_verify_bucket_passes_then_fails(self, hosted: journal.Notebook, r2: FakeR2,
                                            capsys: pytest.CaptureFixture[str]) -> None:
        """``maria verify --bucket`` exits 1 when a copy is damaged."""
        cli.main(["--notebook", str(hosted.root), "store"])
        assert cli.main(["--notebook", str(hosted.root), "verify", "--bucket"]) == 0
        r2.objects[f"sha256/{sha('beta')}"] = b"bad"
        assert cli.main(["--notebook", str(hosted.root), "verify", "--bucket"]) == 1
        assert "does not match" in capsys.readouterr().out

    def test_publish_copies_the_data_then_uploads_the_viewer(
            self, hosted: journal.Notebook, r2: FakeR2, monkeypatch: pytest.MonkeyPatch) -> None:
        """After the push, publish copies the data, then uploads the viewer."""
        calls = self.fake_push_and_viewer(monkeypatch)
        assert cli.main(["--notebook", str(hosted.root), "publish"]) == 0
        assert calls == ["push", "viewer"] and len(r2.objects) == 3

    def test_publish_with_folder_storage_and_no_viewer(
            self, book: journal.Notebook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A notebook that only copies data to a folder publishes without Cloudflare."""
        share = tmp_path / "share"
        share.mkdir()
        (book.root / "hosting.json").write_text(json.dumps(
            {"storage": {"type": "folder", "path": str(share)}}))
        calls = self.fake_push_and_viewer(monkeypatch)
        assert cli.main(["--notebook", str(book.root), "publish"]) == 0
        assert calls == ["push"] and sum(1 for p in share.rglob("*") if p.is_file()) == 3

    def test_publish_exits_4_when_only_the_copy_fails(
            self, hosted: journal.Notebook, r2: FakeR2, monkeypatch: pytest.MonkeyPatch,
            capsys: pytest.CaptureFixture[str]) -> None:
        """The record stands and the viewer is still uploaded; the message says to run store."""
        r2.fail_puts = 99
        calls = self.fake_push_and_viewer(monkeypatch)
        assert cli.main(["--notebook", str(hosted.root), "publish"]) == 4
        assert calls == ["push", "viewer"] and "maria store" in capsys.readouterr().err

    def test_publish_exits_5_when_neither_the_copy_nor_the_viewer_worked(
            self, hosted: journal.Notebook, r2: FakeR2, monkeypatch: pytest.MonkeyPatch,
            capsys: pytest.CaptureFixture[str]) -> None:
        """Both failures are reported, by status and by the commands to run."""
        r2.fail_puts = 99
        monkeypatch.setattr(cli.publish, "publish", lambda book, anchor=False: {
            "commit": "c" * 40, "committed": True, "entries": 2, "anchors": 0, "anchor": None})

        def broken(book: journal.Notebook) -> dict[str, Any]:
            raise journal.JournalError("wrangler failed")

        monkeypatch.setattr(cli.deploy, "deploy", broken)
        assert cli.main(["--notebook", str(hosted.root), "publish"]) == 5
        err = capsys.readouterr().err
        assert "maria store" in err and "maria deploy" in err
