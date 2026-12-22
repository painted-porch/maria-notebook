# maria-notebook

**A laboratory notebook kept as plain files, with every entry sealed by a hash chain so that a change after the fact is detectable.**

Maria keeps the rules of a bound paper lab notebook and enforces them in code.
Entries are numbered and dated by the tool, never edited, and corrected only by new entries that quote the old words.
Each entry carries the fingerprint (SHA-256 hash) of the one before it, so changing a single word anywhere breaks every link after it, and `maria verify` names where.
The raw data an entry rests on is fingerprinted too, and so is the exact commit of the code that produced it.

It works for any discipline: a wet lab, a field study, a computational project, or a team of AI agents running experiments.
There is no server to run.
A notebook is a folder you can put in git, back up, and hand to someone else, who can check it with one command.

```bash
pip install maria-notebook
```

## Why another lab notebook?

The open-source electronic lab notebooks that exist (eLabFTW, openBIS, Chemotion, RSpace, Kadi4Mat) are web applications: a lab installs one on a server, and everyone works in a browser.
They are the right choice for a lab that wants shared inventory, equipment booking and user accounts.

Maria is for a different situation:

- **One researcher, a small group, or a set of AI agents** who want a rigorous record without running a server.
- **A record anyone can check.** Whoever holds the files can run `maria verify` and see whether anything was changed, without trusting the keeper or a service.
- **Results tied to their evidence.** Each entry fingerprints its data files and names the commit of the code that made them, and Maria can keep a copy of every data file in cloud storage or on a shared drive.
- **Plain files.** Entries are lines of JSON, readable without Maria, and the viewer is a folder of static web pages.

Maria is not built for regulated laboratories that must meet 21 CFR Part 11 or GLP rules for electronic records, which require individual user accounts and electronic signatures.

## Two minutes with Maria

```bash
maria init ~/notebooks/catalase --owner "Jane Doe" --lab "Example Lab" --project "Catalase kinetics"
cd ~/notebooks/catalase
```

Write an entry as Markdown, with a `#` title and any of the notebook's `##` sections:

```markdown
# Catalase activity at three temperatures

## Objective
Test whether catalase from potato extract loses activity above 40 °C.

## Materials and methods
Extract from 50 g of potato in 100 mL of phosphate buffer, pH 7.0.
Ten filter-paper discs per temperature (25, 40 and 50 °C) in 3% hydrogen peroxide.

## Observations
At 25 °C the discs rose in a median of 14 s (10 of 10 discs rose).
At 50 °C only 3 of 10 discs rose within 120 s.
```

Then add it, check the notebook, and look at it:

```bash
maria add drafts/catalase-1.md --kind experiment --new-topic kinetics --data runs/day1.csv --no-code "timed by hand"
maria verify          # verified: 1 entry, 0 anchors
maria toc             # the table of contents
maria serve           # the notebook as web pages at http://127.0.0.1:8792/
```

A mistake is never edited away; it is corrected by a new entry, and the viewer shows the old words struck through:

```bash
maria correct M-0001 --field observations --was "3 of 10" --now "4 of 10" --why "miscounted the last tray"
```

## What you get

- **Tamper evidence.** A hash chain over every entry, fingerprints of every data file and figure, and anchors that record the head of the chain outside the notebook. See [How the integrity works](docs/integrity.md).
- **A standard entry format.** Objective, Materials and methods, Deviations, Observations, Results, Conclusion and Next steps by default, or [your own sections](docs/entries.md#sections) chosen when the notebook starts.
- **Topics.** Entries are numbered in the order written; topics show one line of work at a time.
- **Claims.** A level above the entries: what a topic adds up to, one sentence at a time, each with its strength, the entries for and against it, and who adopted and reviewed it. See [Claims](docs/claims.md).
- **Data and code by fingerprint and commit.** An entry that records data names the committed code that produced it, or says why there is none.
- **Publishing with outside timestamps.** `maria publish` commits the record and pushes it to any git host, whose history shows when each entry left your machine.
- **A copy of your data off your machine.** On a shared drive, a synced folder, or any S3-compatible bucket (AWS S3, Cloudflare R2, Backblaze B2, MinIO). See [Storage](docs/storage.md).
- **A viewer.** Static web pages with the contents, a page per entry and per topic, figures shown as they should be (pictures, films, interactive plots), and corrections in place. See [The viewer](docs/viewer.md).
- **A skill for AI agents.** A ready-made [Claude Code skill](skills/maria/SKILL.md) has your agent record each plan, approval and run as it happens. See [AI agents](docs/agents.md).
- **No dependencies.** Maria uses only the Python standard library.

## Documentation

| Guide | What it covers |
| --- | --- |
| [Getting started](docs/getting-started.md) | Installing, starting a notebook, the daily routine. |
| [Writing entries](docs/entries.md) | The entry format, kinds, sections, topics, figures, data, code and corrections. |
| [Claims](docs/claims.md) | What a topic means: claims with strength and evidence, background facts, review, staleness, and sealing before a topic is presented. |
| [How the integrity works](docs/integrity.md) | What the hash chain, fingerprints and anchors prove, and what they do not. |
| [Publishing with git](docs/publishing.md) | Pushing the record to GitHub, GitLab or any git host. |
| [Storage](docs/storage.md) | Copying data to a folder or an S3-compatible bucket, and checking the copies. |
| [The viewer](docs/viewer.md) | Building, serving and hosting the web pages. |
| [AI agents](docs/agents.md) | Having agents such as Claude Code or Codex keep the notebook as they work, with the ready-made [Maria skill](skills/maria/SKILL.md). |
| [Command reference](docs/commands.md) | Every command, option and exit status. |
| [File format](docs/file-format.md) | The files a notebook is made of, for anyone writing tools around them. |

## Contributing

Contributions are welcome, from a typo fix to a new storage backend.
Start with [CONTRIBUTING.md](CONTRIBUTING.md), which explains how the code is organised, how to run the checks, and the few rules the design depends on.
Please follow the [code of conduct](CODE_OF_CONDUCT.md), and report security problems as described in [SECURITY.md](SECURITY.md).

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
