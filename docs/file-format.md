# File format

A notebook is a folder of plain files.
This page describes them for anyone who wants to read a notebook without Maria, check one in another language, or write tools around it.
The format is identified by `"format": "maria/1"` in `notebook.json`; changes to it will be backwards compatible or will change that name.

## The folder

| Path | What it is | In git |
| --- | --- | --- |
| `notebook.json` | Who keeps the notebook, the lab, the project, when it started, and its sections if chosen. | yes |
| `entries.jsonl` | Every entry, one JSON object per line, in the order written. | yes |
| `anchors.jsonl` | The head of the chain at chosen moments, one JSON object per line. | yes |
| `figures/` | Copies of attached figures, named `<first 12 characters of hash>-<original name>`. | yes |
| `claims/` | One claims log per topic, `<topic>.jsonl` (see below). | yes |
| `hosting.json` | Where the viewer and data copies go. Local settings. | no |
| `drafts/` | Entry files before they are added. Not part of the record. | no |
| `site/` | The built viewer. | no |
| `.maria.lock` | The lock writers take turns on. | no |

## `notebook.json`

```json
{
 "owner": "Jane Doe",
 "lab": "Example Lab",
 "project": "Catalase kinetics",
 "started": "2026-03-01T09:12:44.000000+00:00",
 "format": "maria/1",
 "sections": {"site": "Site", "counts": "Counts"}
}
```

`sections` maps field names to headings, in the order pages show them.
It is absent when the notebook uses the standard seven: `objective`, `materials_methods`, `deviations`, `observations`, `results`, `conclusion` and `next_steps`.

## An entry

```json
{
 "number": 2,
 "id": "M-0002",
 "recorded_at": "2026-03-01T15:40:02.511873+00:00",
 "author": "Jane Doe",
 "kind": "experiment",
 "title": "Catalase activity at three temperatures",
 "observations": "At 25 °C the discs rose in a median of 14 s (10 of 10 discs rose).",
 "data": [{"path": "/home/jane/notebooks/catalase/runs/day1.csv", "bytes": 1840,
           "sha256": "9f05...c934"}],
 "figures": [{"file": "figures/3b1c0e2f9a7d-rates.png", "name": "rates.png", "bytes": 48211,
              "sha256": "3b1c...", "caption": "Rate against temperature"}],
 "refs": ["M-0001"],
 "topics": ["kinetics"],
 "code": [{"repo": "git@github.com:example-lab/catalase.git",
           "commit": "648db33c8f286cceff881fb3cff3c2c0e02885b0", "path": "analysis/rates.py"}],
 "prev_hash": "a2c4...",
 "hash": "e9bc..."
}
```

Section fields are present only when written.
`no_code` (a reason) appears instead of a `code` record when data was not made by code, and `work_date` when the work was done earlier.
A correction entry has `kind: "correction"` and `corrects: {"id", "field", "was", "now", "why"}`.
A label entry has `kind: "label"` and `labels: {"topic", "entries", "remove"}`.
A synthesis entry (written by `maria seal`) has `kind: "synthesis"` and `seals: {"topic", "occasion", "log_seq", "log_hash", "claims", "supersedes"}`, where `claims` lists each sealed claim with its `id`, `kind`, `text`, `strength`, `for`, `against`, `source`, `role`, `doubt`, `wording`, `adopted_by`, `reviewed_by` and `review_note`.
Older entries may lack fields added later (`topics`, `code`); readers should treat a missing list as empty.

## The hash

An entry's `hash` is the SHA-256, in lowercase hex, of the entry's JSON without its `hash` field, serialised with keys sorted, no whitespace between items, and non-ASCII characters written as themselves in UTF-8.
In Python:

```python
import hashlib, json

def entry_hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()
```

The first entry's `prev_hash` is 64 zeros; every later entry's `prev_hash` is the `hash` of the entry before it.

## An anchor

```json
{"at": "2026-03-01T18:00:00.000000+00:00", "entries": 2, "head": "e9bc..."}
```

`head` must equal the `hash` of entry number `entries`.

## Claims logs

`claims/<topic>.jsonl` holds one topic's claims, one event a line, never rewritten:

```json
{"seq": 1, "at": "2026-03-02T10:00:00.000000+00:00", "topic": "kinetics", "action": "add", "kind": "claim",
 "author": "Agent", "text": "Catalase activity falls above 40 °C.", "strength": "suggests",
 "for": ["M-0002", "M-0003"], "against": [], "role": "result", "claim": "C1",
 "entries": 3, "prev_hash": "0000...", "hash": "5be1..."}
```

`action` is `add`, `revise` (with `changes` and `why`), `adopt`, `review` (with an optional `note`) or `retire` (with `why`).
`kind` is `claim` or `background` (a background fact has `source` in place of `strength`, `for` and `against`).
`topic` must match the file's name.
`entries` is how many notebook entries existed when the line was written, which is how staleness is found.
Replayed in order, every line must be allowed: claims are added with the next free ID, an adoption names a draft, a review names an adopted claim (a claim may be reviewed again), and nothing changes a retired claim.
`hash` is computed exactly as an entry's is (see above), and the first line's `prev_hash` is 64 zeros.

## Data copies in storage

Each data file is stored under the key `sha256/<hash>`, where `<hash>` is the `sha256` recorded for it.
In a folder, that is the file `<folder>/sha256/<hash>`.
