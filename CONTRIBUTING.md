# Contributing to maria-notebook

Thank you for helping.
Bug reports, documentation fixes, new storage backends and support for more git hosts are all welcome.
This guide explains how the code is organised, how to run the checks, and the few rules the design depends on.

## Before you start

- **For a bug,** open an issue with the command you ran, what you expected, what happened, and the output of `maria --version`.
  If the bug involves a notebook, a minimal notebook that shows it is the most useful thing you can attach (never attach real research data).
- **For a feature,** open an issue first and describe the problem it solves.
  Maria deliberately does little; a short discussion saves you writing code that does not fit.
- **For a security problem,** do not open an issue: follow [SECURITY.md](SECURITY.md).

## Setting up

```bash
git clone https://github.com/painted-porch/maria-notebook.git
cd maria-notebook
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Python 3.11 or newer and `git` are required.
The tests create temporary git repositories, so `git` must be on your path.

## The checks

Every pull request must pass all three, and continuous integration runs them on Linux and macOS for Python 3.11, 3.12 and 3.13:

```bash
pytest            # the tests (fast: under a minute)
mypy maria        # strict type checking
ruff check maria tests
```

## How the code is organised

| Module | What it does |
| --- | --- |
| `maria/journal.py` | The notebook itself: entries, the hash chain, sections, topics, corrections, anchors, verification, the writers' lock and `render`. Everything that touches `entries.jsonl` lives here. |
| `maria/seal.py` | Sealing a topic's adopted claims into a synthesis entry, and checking every seal against its claims log. |
| `maria/code.py` | Recording code by repository, commit and path; checking a commit is on its remote; links to the code on known git hosts. |
| `maria/publish.py` | Committing the record and pushing it, with the checks that nothing published was changed. |
| `maria/store.py` | Copying data to storage (folder, S3, Cloudflare R2) and checking the copies; the S3 request signer. |
| `maria/site.py` | Building the viewer's static pages. |
| `maria/deploy.py` | Reading `hosting.json` and uploading the viewer to Cloudflare. |
| `maria/cli.py` | The `maria` command: argument parsing, messages and exit statuses. No logic of its own beyond wiring. |

## Rules the design depends on

These are what make a Maria notebook trustworthy.
A change that breaks one of them will not be merged, however useful it is.

1. **Append only.** Nothing ever rewrites or removes a line of `entries.jsonl` or `anchors.jsonl`, or a file in `figures/`.
   Corrections, labels and every later change are new entries.
2. **The hash covers everything an entry says.** A new field in an entry is sealed like the rest.
   A change to how hashes are computed would break every existing notebook, so it needs a new format name (`maria/2`) and a reader for the old one.
3. **Old notebooks keep verifying.** Every notebook written by an earlier release must verify with the new one.
   Treat a missing field in an old entry as its default; never require it.
4. **Refuse rather than guess.** When something is wrong (a changed file, a missing setting, an unpushed commit), stop with a message that says what is wrong and how to fix it.
   Never write a partial entry, and never store data under a hash it does not have.
5. **No runtime dependencies.** Maria uses only the Python standard library, so it installs anywhere and can be audited in an afternoon.
   Development tools (pytest, mypy, ruff) are fine.
6. **Secrets never live in the notebook.** Tokens and keys come from the environment or files outside the notebook, and never appear in messages.

## Writing code

- Write the test first.
  Tests live in `tests/`, are marked `unit`, and must not touch the network: external services are replaced by small in-memory fakes (see `FakeS3` and `FakeR2` in `tests/test_store.py`).
- Name tests for what they check: `test_a_changed_file_is_not_stored_under_the_old_hash`, with a one-line docstring saying why it matters.
- Document every public function with a numpy-style docstring.
- Messages to the user are complete sentences that say what happened and what to do.

## Writing documentation

- The user guides are in `docs/`; the command reference is `docs/commands.md`.
  A change to a command's options or behaviour updates both in the same pull request.
- In Markdown files, put each sentence on its own line, so a change shows as one changed sentence in a diff.
- Examples use invented labs, people and data (`Jane Doe`, `Example Lab`), never a real person's research.

## Pull requests

1. Fork the repository and branch from `main`.
2. Make the change with its tests and documentation.
3. Run the three checks.
4. Add a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).
5. Open the pull request and describe the problem it solves before the change it makes.

By contributing, you agree that your contribution is licensed under the Apache License 2.0, as the project is.

## Releasing (maintainers)

1. Move the "Unreleased" changes in `CHANGELOG.md` under the new version and date.
2. Set the version in `pyproject.toml` and `maria/__init__.py`, and merge.
3. Tag the merged commit `vX.Y.Z` and push the tag.
   The `release` workflow checks that the tag matches the version, runs every check, builds the wheel and source archive, and publishes them to PyPI through trusted publishing (no token is stored anywhere).
   Publishing waits for a maintainer's approval in the `pypi` environment.
