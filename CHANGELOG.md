# Changelog

All notable changes are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

- `maria seal <topic> --for "<occasion>"`: before a topic is presented or published, seal its reviewed, current adopted claims into a `synthesis` entry that names the seal it supersedes; `maria verify` checks every seal against its claims log, and the viewer shows each topic's claims, the newest seal, and which claims cite each entry.

## 0.2.0 (2026-12-22)

- Claims: what a topic's entries add up to, kept per topic in an append-only, hash-chained log (`claims/<topic>.jsonl`). `maria claim add / revise / adopt / review / retire` and `maria claims <topic>` (with `--stale`, `--all` and `--json`). Each claim has a strength, the entries for and against it, and optional story fields (role, the doubt it answers, allowed wording); background facts carry a citation. `maria verify` checks the logs and `maria publish` pushes them.
- `maria review <topic>`: be asked, claim by claim, whether you agree; each answer (agree, stronger, weaker, change, retire, skip) is recorded under your name, and only against the claim as it was shown: a claim changed meanwhile by another writer is shown again instead.
- `maria restore [ID ...] [--aside DIR]`: bring sealed data files back from storage, checked against their fingerprints; a changed file is moved aside, never overwritten silently.
- The Maria skill has a separate, fresh agent review the claims the drafting agent adopted, never the drafter itself; the user is asked only when the two still disagree or no separate agent can be started, and can review any claim themselves.

## 0.1.0

The first public release.

- A notebook is a folder of plain files; entries are numbered, time-stamped by the tool, and sealed into a SHA-256 hash chain.
- `maria verify` checks the numbering, the chain, every entry's hash, every figure, every data file and every anchor.
- Entries are written as Markdown with the standard seven sections, or with sections chosen per notebook (`maria init --sections`).
- Corrections and topic labels are new entries; nothing is ever edited.
- Raw data is recorded by path, size and SHA-256; an entry with data names the committed code that made it (`--code`) or the reason there is none (`--no-code`).
- `maria publish` commits the record and pushes it to any git host, refusing while a new entry's code commit is not on its remote.
- `maria store` and `maria verify --bucket` copy data to a folder, any S3-compatible bucket, or Cloudflare R2, and check the copies.
- `maria site` and `maria serve` build a static viewer; `maria deploy` uploads it to Cloudflare.
- Links to code at its commit on GitHub, GitLab, Codeberg and Bitbucket.
- A Claude Code skill (`skills/maria/`) that has an agent keep the notebook as it works, with a guide to writing entries.
- Releases are built and published to PyPI by GitHub Actions from a version tag, through PyPI trusted publishing.
- No runtime dependencies beyond the Python standard library.
