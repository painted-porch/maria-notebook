"""
Unit tests for recording the code behind an entry by its repository and commit.

Each test builds a code repository whose origin is a bare repository in a
temporary folder, so "pushed" means the bare repository holds the commit.
"""

import json
import subprocess
from pathlib import Path

import pytest

from maria import cli, code, journal, publish

pytestmark = pytest.mark.unit


def git(root: Path, *args: str) -> str:
    """Run git and return what it printed."""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=True).stdout


def commit_all(repo: Path, message: str) -> str:
    """Commit everything in ``repo`` and return the commit's hash."""
    git(repo, "add", "-A")
    git(repo, "commit", "--quiet", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A code repository with one committed and pushed script, ``sim/run.py``."""
    remote = tmp_path / "code-remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    work = tmp_path / "code"
    (work / "sim").mkdir(parents=True)
    git(work, "init", "--quiet", "-b", "main")
    git(work, "config", "user.name", "Test")
    git(work, "config", "user.email", "test@example.invalid")
    git(work, "remote", "add", "origin", str(remote))
    (work / "sim" / "run.py").write_text("print('run')\n")
    commit_all(work, "first")
    git(work, "push", "--quiet", "origin", "main")
    return work


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """A notebook in a git repository whose origin is a bare repository."""
    remote = tmp_path / "nb-remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    nb = journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab", project="P")
    git(nb.root, "init", "--quiet", "-b", "main")
    git(nb.root, "config", "user.name", "Test")
    git(nb.root, "config", "user.email", "test@example.invalid")
    git(nb.root, "remote", "add", "origin", str(remote))
    return nb


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """A raw data file."""
    path = tmp_path / "runs" / "records.jsonl"
    path.parent.mkdir()
    path.write_text('{"n": 1}\n')
    return path


class TestCodePrint:
    """What is recorded for a file or folder of code."""

    def test_a_committed_file_is_recorded_by_repository_commit_and_path(self, repo: Path) -> None:
        """The record names the origin, the checked-out commit and the path inside the repository."""
        made = code.code_print(repo / "sim" / "run.py")
        assert made == {"repo": git(repo, "remote", "get-url", "origin").strip(),
                        "commit": git(repo, "rev-parse", "HEAD").strip(), "path": "sim/run.py"}

    def test_a_folder_is_recorded_by_its_path(self, repo: Path) -> None:
        """A folder of code is recorded as a path inside the repository."""
        assert code.code_print(repo / "sim")["path"] == "sim"

    def test_the_whole_repository_is_recorded_as_dot(self, repo: Path) -> None:
        """Naming the repository's own folder records the path ``.``."""
        assert code.code_print(repo)["path"] == "."

    def test_a_changed_file_is_refused(self, repo: Path) -> None:
        """Code with uncommitted changes is not what any commit holds, so it is refused."""
        (repo / "sim" / "run.py").write_text("print('changed')\n")
        with pytest.raises(journal.JournalError, match="uncommitted changes"):
            code.code_print(repo / "sim")

    def test_a_file_never_committed_is_refused(self, repo: Path) -> None:
        """A script git does not track is in no commit."""
        (repo / "sim" / "new.py").write_text("print('new')\n")
        with pytest.raises(journal.JournalError, match="not committed"):
            code.code_print(repo / "sim" / "new.py")

    def test_untracked_outputs_in_a_folder_do_not_block_it(self, repo: Path) -> None:
        """Run outputs written beside the code are not code, so they do not stop the record."""
        (repo / "sim" / "out.jsonl").write_text("{}\n")
        assert code.code_print(repo / "sim")["path"] == "sim"

    def test_a_path_outside_any_repository_is_refused(self, tmp_path: Path) -> None:
        """Code that is not in git has no commit to name."""
        loose = tmp_path / "loose.py"
        loose.write_text("print('x')\n")
        with pytest.raises(journal.JournalError, match="not in a git repository"):
            code.code_print(loose)

    def test_a_repository_without_origin_is_refused(self, repo: Path) -> None:
        """Without an origin there is nowhere the commit can be fetched from."""
        git(repo, "remote", "remove", "origin")
        with pytest.raises(journal.JournalError, match="no remote named origin"):
            code.code_print(repo / "sim")

    def test_a_missing_path_is_refused(self, repo: Path) -> None:
        """A path that does not exist is refused by name."""
        with pytest.raises(journal.JournalError, match="no such code"):
            code.code_print(repo / "nope.py")


class TestWebLink:
    """A repository on a known host is linked at the exact commit; any other is not linked."""

    @pytest.mark.parametrize("remote", ["git@github.com:example-lab/assay.git",
                                        "https://github.com/example-lab/assay.git",
                                        "https://github.com/example-lab/assay",
                                        "ssh://git@github.com/example-lab/assay.git"])
    def test_github_remotes_link_to_the_commit(self, remote: str) -> None:
        """Every way of writing a GitHub remote links to the tree at that commit."""
        assert code.web_link({"repo": remote, "commit": "abc", "path": "sim/run.py"}) == (
            "https://github.com/example-lab/assay/tree/abc/sim/run.py")

    @pytest.mark.parametrize("remote, link", [
        ("git@gitlab.com:example-lab/team/assay.git",
         "https://gitlab.com/example-lab/team/assay/-/tree/abc/sim"),
        ("https://codeberg.org/example-lab/assay.git",
         "https://codeberg.org/example-lab/assay/src/commit/abc/sim"),
        ("git@bitbucket.org:example-lab/assay.git",
         "https://bitbucket.org/example-lab/assay/src/abc/sim"),
    ])
    def test_other_known_hosts_link_to_the_commit(self, remote: str, link: str) -> None:
        """GitLab (with subgroups), Codeberg and Bitbucket are linked in their own forms."""
        assert code.web_link({"repo": remote, "commit": "abc", "path": "sim"}) == link

    def test_the_whole_repository_links_to_the_commit(self) -> None:
        """The path ``.`` links to the repository's top at that commit."""
        assert code.web_link({"repo": "git@github.com:o/r.git", "commit": "abc", "path": "."}) == (
            "https://github.com/o/r/tree/abc")

    @pytest.mark.parametrize("remote", ["/srv/git/r.git", "git@git.example.edu:lab/r.git"])
    def test_an_unknown_host_is_not_linked(self, remote: str) -> None:
        """A local or self-hosted remote is shown without a link Maria would have to guess."""
        assert code.web_link({"repo": remote, "commit": "abc", "path": "."}) is None


class TestAddRule:
    """An entry that records data names the code behind it, or says why there is none."""

    def test_data_without_code_is_refused(self, book: journal.Notebook, data: Path) -> None:
        """Data alone is refused, and nothing is written."""
        with pytest.raises(journal.JournalError, match="--code"):
            book.add({"title": "t", "results": "r"}, author="L", data=[data])
        assert book.entries() == []

    def test_data_with_code_records_both(self, book: journal.Notebook, data: Path, repo: Path) -> None:
        """The entry seals the data's fingerprint and the code's commit."""
        entry = book.add({"title": "t", "results": "r"}, author="L", data=[data],
                         code=[repo / "sim"])
        assert entry["code"] == [code.code_print(repo / "sim")]
        assert book.verify() == []

    def test_data_with_a_reason_for_no_code_is_written(self, book: journal.Notebook, data: Path) -> None:
        """Data no code produced is written with the reason sealed into it."""
        entry = book.add({"title": "t", "results": "r"}, author="L", data=[data],
                         no_code="downloaded from the vendor by hand")
        assert entry["no_code"] == "downloaded from the vendor by hand" and entry["code"] == []

    def test_a_blank_reason_is_refused(self, book: journal.Notebook, data: Path) -> None:
        """A reason must say something."""
        with pytest.raises(journal.JournalError, match="reason"):
            book.add({"title": "t", "results": "r"}, author="L", data=[data], no_code="  ")

    def test_code_and_no_code_together_are_refused(self, book: journal.Notebook, data: Path,
                                                   repo: Path) -> None:
        """An entry cannot both name its code and say it has none."""
        with pytest.raises(journal.JournalError, match="not both"):
            book.add({"title": "t", "results": "r"}, author="L", data=[data],
                     code=[repo / "sim"], no_code="none")

    def test_an_entry_without_data_needs_no_code(self, book: journal.Notebook) -> None:
        """A plan or a note with no data is written as before."""
        entry = book.add({"title": "t", "observations": "o"}, author="L", kind="note")
        assert entry["code"] == [] and "no_code" not in entry

    def test_code_without_data_is_recorded(self, book: journal.Notebook, repo: Path) -> None:
        """A plan may name the code it will run."""
        entry = book.add({"title": "t", "objective": "o"}, author="L", kind="plan", code=[repo])
        assert entry["code"][0]["path"] == "."

    def test_changed_code_writes_nothing(self, book: journal.Notebook, data: Path, repo: Path) -> None:
        """A refused code record leaves the notebook as it was."""
        (repo / "sim" / "run.py").write_text("print('changed')\n")
        with pytest.raises(journal.JournalError):
            book.add({"title": "t", "results": "r"}, author="L", data=[data], code=[repo / "sim"])
        assert book.entries() == []


class TestPublishRule:
    """Publishing refuses until every new entry's code commit is on its remote."""

    def test_an_unpushed_commit_stops_the_publish(self, book: journal.Notebook, data: Path,
                                                   repo: Path) -> None:
        """The refusal names the repository and commit, and nothing reaches the notebook's remote."""
        (repo / "sim" / "run.py").write_text("print('two')\n")
        sha = commit_all(repo, "second")
        book.add({"title": "t", "results": "r"}, author="L", data=[data], code=[repo / "sim"])
        with pytest.raises(journal.JournalError, match=sha[:12]):
            publish.publish(book)
        assert git(book.root.parent / "nb-remote.git", "branch", "--list").strip() == ""

    def test_once_the_code_is_pushed_the_publish_goes_through(self, book: journal.Notebook,
                                                              data: Path, repo: Path) -> None:
        """Pushing the code and publishing again succeeds."""
        (repo / "sim" / "run.py").write_text("print('two')\n")
        commit_all(repo, "second")
        book.add({"title": "t", "results": "r"}, author="L", data=[data], code=[repo / "sim"])
        with pytest.raises(journal.JournalError):
            publish.publish(book)
        git(repo, "push", "--quiet", "origin", "main")
        assert publish.publish(book)["entries"] == 1

    def test_only_entries_not_yet_published_are_checked(self, book: journal.Notebook, data: Path,
                                                        repo: Path) -> None:
        """An entry already pushed is not fetched again, so a later publish does not depend on it."""
        book.add({"title": "t", "results": "r"}, author="L", data=[data], code=[repo / "sim"])
        publish.publish(book)
        git(repo, "remote", "set-url", "origin", str(repo.parent / "gone.git"))
        book.add({"title": "u", "observations": "o"}, author="L", kind="note")
        assert publish.publish(book)["entries"] == 2

    def test_the_unpushed_list_names_each_missing_commit_once(self, repo: Path) -> None:
        """Two entries naming the same missing commit are reported once."""
        (repo / "sim" / "run.py").write_text("print('two')\n")
        commit_all(repo, "second")
        made = code.code_print(repo / "sim")
        problems = code.unpushed([made, dict(made, path="sim/run.py")])
        assert len(problems) == 1 and made["commit"] in problems[0]


class TestCommandLine:
    """The rule as a keeper meets it."""

    def test_add_with_data_and_no_code_exits_non_zero(self, book: journal.Notebook, data: Path,
                                                      tmp_path: Path,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
        """The message says how to comply."""
        entry = tmp_path / "e.md"
        entry.write_text("# Run\n\n## Results\nr\n")
        status = cli.main(["--notebook", str(book.root), "add", str(entry), "--data", str(data)])
        err = capsys.readouterr().err
        assert status != 0 and "--code" in err and "--no-code" in err

    def test_add_with_code_records_it(self, book: journal.Notebook, data: Path, repo: Path,
                                      tmp_path: Path) -> None:
        """``--code`` takes paths to the code that produced the data."""
        entry = tmp_path / "e.md"
        entry.write_text("# Run\n\n## Results\nr\n")
        assert cli.main(["--notebook", str(book.root), "add", str(entry), "--data", str(data),
                         "--code", str(repo / "sim" / "run.py")]) == 0
        written = json.loads((book.root / "entries.jsonl").read_text().splitlines()[-1])
        assert written["code"][0]["path"] == "sim/run.py"

    def test_add_with_no_code_records_the_reason(self, book: journal.Notebook, data: Path,
                                                 tmp_path: Path) -> None:
        """``--no-code`` takes the reason."""
        entry = tmp_path / "e.md"
        entry.write_text("# Run\n\n## Results\nr\n")
        assert cli.main(["--notebook", str(book.root), "add", str(entry), "--data", str(data),
                         "--no-code", "copied from the vendor's site"]) == 0
        assert book.entries()[-1]["no_code"] == "copied from the vendor's site"


class TestShown:
    """The code is shown on the entry's page and in the rendered notebook."""

    def test_the_page_links_the_code_at_its_commit(self, book: journal.Notebook, data: Path,
                                                   repo: Path, tmp_path: Path) -> None:
        """A GitHub remote is linked; the commit is always shown."""
        from maria import site

        git(repo, "remote", "set-url", "origin", "git@github.com:o/r.git")
        entry = book.add({"title": "t", "results": "r"}, author="L", data=[data],
                         code=[repo / "sim"])
        out = site.build(book, tmp_path / "site")
        html = (out / f"{entry['id']}.html").read_text()
        assert "<h2>Code</h2>" in html
        assert f'href="https://github.com/o/r/tree/{entry["code"][0]["commit"]}/sim"' in html

    def test_the_page_shows_the_reason_for_no_code(self, book: journal.Notebook, data: Path,
                                                   tmp_path: Path) -> None:
        """The reason is shown where the code would be."""
        from maria import site

        entry = book.add({"title": "t", "results": "r"}, author="L", data=[data],
                         no_code="typed in by hand")
        out = site.build(book, tmp_path / "site")
        assert "typed in by hand" in (out / f"{entry['id']}.html").read_text()

    def test_the_rendered_notebook_names_the_commit(self, book: journal.Notebook, data: Path,
                                                    repo: Path) -> None:
        """``maria render`` lists the code with its commit."""
        entry = book.add({"title": "t", "results": "r"}, author="L", data=[data],
                         code=[repo / "sim"])
        text = book.render()
        assert "### Code" in text and entry["code"][0]["commit"] in text
