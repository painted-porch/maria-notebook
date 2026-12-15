"""
Unit tests for uploading a notebook's viewer to Cloudflare.

Wrangler, Cloudflare's command line, is never run: each test hands ``deploy``
a fake runner that records the command, its environment and the configuration
file it was given.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from maria import cli, deploy, journal

pytestmark = pytest.mark.unit

URL = "https://lab-notebook.example.workers.dev"


class Runner:
    """A stand-in for ``subprocess.run`` that records each call, with the config it named."""

    def __init__(self, returncode: int = 0,
                 output: str = f"Uploaded lab-notebook (5.95 sec)\n  {URL}\n") -> None:
        self.calls: list[dict[str, Any]] = []
        self.returncode = returncode
        self.output = output

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        config = json.loads(Path(args[args.index("--config") + 1]).read_text())
        self.calls.append({"args": args, "config": config, **kwargs})
        return subprocess.CompletedProcess(args, self.returncode, self.output, "")


@pytest.fixture
def token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A token file, and no token in the environment."""
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    path = tmp_path / "cf-token"
    path.write_text("secret-token\n")
    return path


def host(nb: journal.Notebook, token: Path, **extra: Any) -> None:
    """Write the notebook's hosting.json."""
    (nb.root / deploy.HOSTING).write_text(json.dumps(
        {"worker": "lab-notebook", "account_id": "acct123", "token_file": str(token),
         **extra}))


@pytest.fixture
def book(tmp_path: Path, token: Path) -> journal.Notebook:
    """A notebook with one entry and hosting settings that name the token file."""
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    nb.add({"title": "First", "observations": "o"}, author="L")
    host(nb, token)
    return nb


class TestSettings:
    """Where the viewer goes is set per notebook, in hosting.json."""

    def test_a_notebook_without_hosting_settings_is_not_hosted(self, tmp_path: Path) -> None:
        """No hosting.json means there is nothing to upload to."""
        nb = journal.Notebook.create(tmp_path / "nb", owner="L", lab="G", project="P")
        assert deploy.settings(nb) is None

    def test_settings_must_name_a_worker_and_an_account(self, book: journal.Notebook) -> None:
        """A hosting.json without an account is refused, not guessed."""
        (book.root / deploy.HOSTING).write_text(json.dumps({"worker": "w"}))
        with pytest.raises(journal.JournalError, match="account_id"):
            deploy.settings(book)

    def test_the_public_address_is_off_unless_turned_on(self, book: journal.Notebook) -> None:
        """Leaving workers_dev out means the workers.dev address stays off."""
        assert deploy.settings(book)["workers_dev"] is False  # type: ignore[index]

    def test_workers_dev_must_be_true_or_false(self, book: journal.Notebook, token: Path) -> None:
        """A string such as "yes" is refused rather than read as true."""
        host(book, token, workers_dev="yes")
        with pytest.raises(journal.JournalError, match="workers_dev"):
            deploy.settings(book)


class TestDeploy:
    """The viewer is built here, fully verified, and uploaded."""

    def test_wrangler_is_pinned_and_never_configures_itself(self, book: journal.Notebook) -> None:
        """The command is the pinned wrangler's deploy, with automatic configuration off."""
        run = Runner()
        deploy.deploy(book, runner=run)
        args = run.calls[-1]["args"]
        assert args[:4] == [*deploy.WRANGLER, "deploy"]
        assert "--autoconfig=false" in args

    def test_the_worker_serves_the_freshly_built_viewer(self, book: journal.Notebook) -> None:
        """The config names the Worker and points its assets at the built site folder."""
        run = Runner()
        deploy.deploy(book, runner=run)
        config = run.calls[-1]["config"]
        assert config["name"] == "lab-notebook"
        assert config["assets"]["directory"] == str((book.root / "site").resolve())

    def test_the_public_address_stays_off_by_default(self, book: journal.Notebook) -> None:
        """Without workers_dev, every upload keeps the workers.dev and preview addresses off."""
        run = Runner()
        result = deploy.deploy(book, runner=run)
        config = run.calls[-1]["config"]
        assert (config["workers_dev"], config["preview_urls"], result["url"]) == (False, False, None)

    def test_the_public_address_is_on_when_hosting_says_so(self, book: journal.Notebook,
                                                          token: Path) -> None:
        """With workers_dev true, the address wrangler prints comes back to the caller."""
        host(book, token, workers_dev=True)
        run = Runner()
        result = deploy.deploy(book, runner=run)
        assert (run.calls[-1]["config"]["workers_dev"], result["url"]) == (True, URL)

    def test_nothing_is_written_into_the_notebook(self, book: journal.Notebook) -> None:
        """Wrangler runs in a temporary folder, so no config lands beside the record."""
        before = {p.name for p in book.root.iterdir()}
        run = Runner()
        deploy.deploy(book, runner=run)
        assert not Path(run.calls[-1]["cwd"]).is_relative_to(book.root)
        assert {p.name for p in book.root.iterdir()} - before == {"site"}

    def test_the_token_travels_in_the_environment_never_the_command(self, book: journal.Notebook) -> None:
        """The token and account reach wrangler as environment variables only."""
        run = Runner()
        deploy.deploy(book, runner=run)
        call = run.calls[-1]
        assert call["env"]["CLOUDFLARE_API_TOKEN"] == "secret-token"
        assert call["env"]["CLOUDFLARE_ACCOUNT_ID"] == "acct123"
        assert "secret-token" not in json.dumps([call["args"], call["config"]])

    def test_the_pages_are_built_with_every_data_file_checked(self, book: journal.Notebook) -> None:
        """The uploaded folder is a fresh build whose banner says the chain verifies."""
        deploy.deploy(book, runner=Runner())
        index = (book.root / "site" / "index.html").read_text()
        assert "The chain verifies" in index and "not checked" not in index

    def test_a_record_that_does_not_verify_is_not_uploaded(self, book: journal.Notebook) -> None:
        """A changed entry stops the upload before wrangler runs."""
        path = book.root / "entries.jsonl"
        path.write_text(path.read_text().replace('"o"', '"changed"'))
        run = Runner()
        with pytest.raises(journal.JournalError, match="does not verify"):
            deploy.deploy(book, runner=run)
        assert run.calls == []

    def test_a_notebook_without_hosting_settings_is_refused(self, book: journal.Notebook) -> None:
        """Deploying without hosting.json says what to create."""
        (book.root / deploy.HOSTING).unlink()
        with pytest.raises(journal.JournalError, match=r"hosting\.json"):
            deploy.deploy(book, runner=Runner())

    def test_a_missing_token_is_refused(self, book: journal.Notebook, token: Path) -> None:
        """No token file and no environment token means no upload."""
        token.unlink()
        with pytest.raises(journal.JournalError, match="token"):
            deploy.deploy(book, runner=Runner())

    def test_the_environment_token_wins_over_the_file(self, book: journal.Notebook,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
        """CLOUDFLARE_API_TOKEN, when set, is used as it is."""
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "from-env")
        run = Runner()
        deploy.deploy(book, runner=run)
        assert run.calls[-1]["env"]["CLOUDFLARE_API_TOKEN"] == "from-env"

    def test_a_failed_upload_reports_what_wrangler_said(self, book: journal.Notebook) -> None:
        """Wrangler's own error reaches the keeper."""
        run = Runner(returncode=1, output="✘ [ERROR] A request to the Cloudflare API failed.")
        with pytest.raises(journal.JournalError, match="Cloudflare API failed"):
            deploy.deploy(book, runner=run)


@pytest.fixture
def pushed(tmp_path: Path, book: journal.Notebook) -> journal.Notebook:
    """The hosted notebook in a git repository whose origin is a bare repository."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    for args in (["init", "--quiet", "-b", "main"], ["config", "user.name", "Test"],
                 ["config", "user.email", "test@example.invalid"],
                 ["remote", "add", "origin", str(remote)]):
        subprocess.run(["git", "-C", str(book.root), *args], check=True)
    return book


class TestCommandLine:
    """``maria publish`` uploads the viewer after the push; ``maria deploy`` uploads it alone."""

    def uploads(self, monkeypatch: pytest.MonkeyPatch, fail: bool = False) -> list[str]:
        """Replace the upload with a recorder; each call appends the notebook's folder."""
        calls: list[str] = []

        def fake(book: journal.Notebook) -> dict[str, Any]:
            calls.append(str(book.root))
            if fail:
                raise journal.JournalError("network down")
            return {"worker": "lab-notebook", "url": None, "site": "site"}

        monkeypatch.setattr(deploy, "deploy", fake)
        return calls

    def test_publish_uploads_the_viewer_of_a_hosted_notebook(
            self, pushed: journal.Notebook, monkeypatch: pytest.MonkeyPatch) -> None:
        """A notebook with hosting.json is pushed, then its viewer uploaded."""
        calls = self.uploads(monkeypatch)
        assert cli.main(["--notebook", str(pushed.root), "publish"]) == 0
        assert calls == [str(pushed.root)]

    def test_no_deploy_pushes_without_uploading(
            self, pushed: journal.Notebook, monkeypatch: pytest.MonkeyPatch) -> None:
        """--no-deploy leaves the hosted viewer as it was."""
        calls = self.uploads(monkeypatch)
        assert cli.main(["--notebook", str(pushed.root), "publish", "--no-deploy"]) == 0
        assert calls == []

    def test_publish_of_a_notebook_that_is_not_hosted_does_not_upload(
            self, pushed: journal.Notebook, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without hosting.json, publish only pushes."""
        (pushed.root / deploy.HOSTING).unlink()
        calls = self.uploads(monkeypatch)
        assert cli.main(["--notebook", str(pushed.root), "publish"]) == 0
        assert calls == []

    def test_a_failed_upload_after_a_push_exits_three(
            self, pushed: journal.Notebook, monkeypatch: pytest.MonkeyPatch,
            capsys: pytest.CaptureFixture[str]) -> None:
        """The push stands, and the keeper is told to run deploy again."""
        self.uploads(monkeypatch, fail=True)
        assert cli.main(["--notebook", str(pushed.root), "publish"]) == 3
        assert "maria deploy" in capsys.readouterr().err
        remote = pushed.root.parent / "remote.git"
        log = subprocess.run(["git", "-C", str(remote), "log", "--oneline", "main"],
                             capture_output=True, text=True, check=True).stdout
        assert "M-0001" in log

    def test_deploy_uploads_alone(self, book: journal.Notebook,
                                  monkeypatch: pytest.MonkeyPatch) -> None:
        """``maria deploy`` uploads without pushing."""
        calls = self.uploads(monkeypatch)
        assert cli.main(["--notebook", str(book.root), "deploy"]) == 0
        assert calls == [str(book.root)]

    def test_deploy_of_a_changed_record_exits_one(
            self, book: journal.Notebook, monkeypatch: pytest.MonkeyPatch) -> None:
        """A record that does not verify is not uploaded, with the verify exit status."""
        calls = self.uploads(monkeypatch)
        path = book.root / "entries.jsonl"
        path.write_text(path.read_text().replace('"o"', '"changed"'))
        assert cli.main(["--notebook", str(book.root), "deploy"]) == 1
        assert calls == []
