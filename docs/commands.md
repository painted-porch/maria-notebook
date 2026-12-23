# Command reference

Every command works on the notebook in the current folder or the nearest folder above it, unless `--notebook FOLDER` is given before the command.
Run `maria <command> --help` for the same information in the terminal.

## Exit status

| Status | Meaning |
| --- | --- |
| 0 | Done. |
| 1 | The notebook (or, with `--bucket`, a stored data copy) does not verify. |
| 2 | The request was refused; the message says why and what to do. |
| 3 | `publish`: the record was pushed, but the viewer was not uploaded. Run `maria deploy`. |
| 4 | `publish`: the record was pushed (and the viewer uploaded), but not every data file was copied. Run `maria store`. |
| 5 | `publish`: the record was pushed, but neither was the viewer uploaded nor every data file copied. Run `maria deploy` and `maria store`. |

## Starting

### `maria init FOLDER --owner NAME --lab LAB --project PROJECT [--sections HEADING ...]`

Starts a notebook in a new or empty folder.
`--sections` chooses the headings an entry may have; without it, the standard seven are used.
Sections are fixed for the life of the notebook.

## Writing

### `maria add FILE [options]`

Adds the Markdown file `FILE` as a new entry.

| Option | Meaning |
| --- | --- |
| `--kind KIND` | `experiment` (default), `observation`, `plan` or `note`. |
| `--ref ID ...` | Earlier entries this one builds on. |
| `--topic TOPIC` | A topic the notebook already has. May be repeated. |
| `--new-topic TOPIC` | A topic this entry starts. May be repeated. Without `--topic` or `--new-topic`, the entry takes the topics of its `--ref` entries. |
| `--data FILE ...` | Raw data files, recorded by path, size and SHA-256. |
| `--code PATH ...` | The committed script or folder that made the data, recorded by repository, commit and path. |
| `--no-code REASON` | Why no code made the data. An entry with `--data` needs `--code` or `--no-code`. |
| `--figure FILE CAPTION` | A file to show with the entry, copied into `figures/`. May be repeated. |
| `--work-date DATE` | When the work was done, if not today. |
| `--author NAME` | Who writes it (default: the notebook's owner). |

### `maria correct ID --field FIELD --was TEXT --now TEXT --why TEXT [--author NAME]`

Corrects an earlier entry by writing a correction entry.
`--was` must be words that appear, exactly, in that field of that entry.

### `maria label TOPIC ID ... [--new] [--remove] [--author NAME]`

Gives earlier entries a topic (or, with `--remove`, takes it off) by writing a label entry.
`M-0001..M-0012` names a run of entries.
`--new` starts the topic with this label.

### `maria anchor`

Writes down the head of the chain in `anchors.jsonl`.
Usually run as `maria publish --anchor`, so the anchor is pushed at once.

## Claims

See [Claims](claims.md).

### `maria claim add TOPIC TEXT --strength S --for ID ... [options]`

Adds a claim to a topic, as a draft, with the next ID (`C1`, `C2`).
`--strength` is one of `may`, `consistent-with`, `suggests`, `indicates`, `strongly-indicates`, `confirms`, `shows`.
`--for` names the supporting entries and `--against` any that count against it; each must be on the topic.
Optional story fields: `--role` (hook, context, result, control, limit, twist, implication), `--doubt`, `--wording`.
With `--background` and `--source CITATION` instead of `--strength` and `--for`, it adds a background fact (`B1`, `B2`).

### `maria claim revise TOPIC ID --why REASON [--text ...] [--strength ...] [--for ...] [--against ...] [--source ...] [--role ...] [--doubt ...] [--wording ...]`

Changes a claim; the old version stays in the log and any review is cleared.
`--against` with no IDs clears the list of opposing entries.

### `maria claim adopt TOPIC ID`, `maria claim review TOPIC ID [--note TEXT]`, `maria claim retire TOPIC ID --why REASON`

Adopt a drafted claim; record that a reviewer (a person, or an agent other than the one that drafted it) reviewed an adopted claim as it now stands; retire a claim for good, with the reason.
Each takes `--author NAME` (default: the notebook's owner), so an agent should always name itself.

### `maria review TOPIC [--author NAME]`

Asks, claim by claim, whether you agree with each adopted claim that waits for review, and each reviewed claim that newer entries may have changed.
Each claim is shown with its strength, role, story fields and the titles of the entries it cites.
Answer `a` (agree, with an optional note), `s` or `w` (one step stronger or weaker, with the reason), `c` (new wording, with the reason), `r` (retire, with the reason), `k` (skip) or `q` (quit).
Every answer is recorded under your name, exactly as the `maria claim` commands would record it.
If someone else changes a claim, or adds an entry on the topic, while you are answering, nothing is recorded for it; the claim is shown again with the new evidence and you are asked again.

### `maria claims TOPIC [--all] [--stale] [--json]`

Lists a topic's claims as they stand.
`--all` includes retired claims, `--stale` shows only claims that newer entries may change, and `--json` prints them for other tools.

### `maria seal TOPIC --for OCCASION [--author NAME]`

Seals a topic's adopted claims, as they stand, into a new `synthesis` entry, before the topic is presented or published.
`--for` names the occasion, such as `"Lab meeting, 12 January"`.
It refuses when the record does not verify, the topic does not exist or has no adopted claims, or an adopted claim waits for review or has newer entries beside it; it names each such claim.
The new seal names the topic's previous one, which it supersedes.
See [Sealing](claims.md#sealing).

## Reading

### `maria verify [--without-data] [--bucket]`

Checks the numbering, the chain, every entry's hash, every figure, every data file and every anchor.
`--without-data` passes over data files that are not on this machine.
`--bucket` also reads back every copy in the notebook's storage and checks it.

### `maria toc [--topic TOPIC]`

Prints the table of contents, or one topic's entries.

### `maria topics`

Lists every topic and how many entries it holds.

### `maria render [--out FILE]`

Prints the whole notebook as one Markdown document, with corrections shown.

### `maria site [--out FOLDER] [--without-data]`

Builds the viewer's web pages (default: `site/` in the notebook).

### `maria serve [--port PORT]`

Builds the viewer and serves it at `http://127.0.0.1:8792/` until you press Ctrl-C.

## Publishing

### `maria publish [--anchor] [--no-deploy]`

Verifies, checks that new entries' code commits are pushed, commits the record, and pushes it to `origin`.
Then copies new data to the storage and uploads the viewer, if `hosting.json` names them.
`--anchor` writes an anchor first.
`--no-deploy` pushes the record only.
See [Publishing with git](publishing.md).

### `maria restore [ID ...] [--aside DIR]`

Brings the named entries' data files (every entry's, if none is named) back from storage, checking each against its fingerprint before anything is written.
A missing file is restored and an intact one left alone.
A file changed since it was recorded is never overwritten silently: the restore is refused unless `--aside DIR` names a folder, into which the changed version is moved first under its own name.
It exits with status 1 if the record still does not verify afterwards, for example because a `keep_local` file storage never held is missing or changed.

### `maria store`

Copies every recorded data file the storage lacks.
See [Storage](storage.md).

### `maria deploy`

Builds the viewer and uploads it to the Cloudflare Worker named in `hosting.json`.
See [The viewer](viewer.md).
