# How the integrity works

A lab notebook is trusted because it is hard to change quietly.
A bound paper notebook has numbered pages, ink, and dates; Maria has the same properties in code, and this page explains exactly what they prove and what they do not.

## The hash chain

A hash (here SHA-256) is a 64-character fingerprint computed from a piece of text.
Change one character of the text and the fingerprint changes completely, and nobody knows how to write a different text with the same fingerprint.

Every entry Maria writes holds two hashes:

- `prev_hash`, the hash of the entry before it (64 zeros for the first entry), and
- `hash`, the hash of everything the entry says, `prev_hash` included.

Changing any word in any entry therefore changes that entry's hash, which no longer matches the `prev_hash` stored in the entry after it, and so on to the end.
`maria verify` walks the chain and names the first entry where it breaks.

The hash is computed over the entry's JSON with its keys sorted and no extra spaces (see [File format](file-format.md)), so anyone can recompute it with a few lines of code in any language.

## What `maria verify` checks

1. **Numbering.** Entries are numbered 1, 2, 3 with no gap, and each has the matching id (`M-0001`, `M-0002`).
2. **The chain.** Each entry's `prev_hash` is the hash of the entry before it.
3. **Each entry's words.** Each entry's `hash` matches what it says.
4. **Figures.** Every figure copied into `figures/` still has the hash recorded when it was added.
5. **Data files.** Every raw data file is still where it was recorded, with the same hash.
   On a copy of the notebook that does not have the data, `--without-data` passes over missing files (a file that is present and changed still fails).
6. **Anchors.** Every anchor still matches the entry it names (see below).
7. **Claims logs.** Every line of every topic's claims log is numbered, chained, names its topic and matches its hash, and its time, author and any note are text; every entry it cites exists; replayed in order, every line is allowed by the rules; and nothing but logs sits in `claims/`.
8. **Seals.** Every synthesis entry follows the rules `maria seal` follows: it holds exactly the fields a seal writes, with the title its topic and occasion give; the sealed claims-log line is still there with the same hash, and it was the last line when the seal was written; replaying the log up to it gives exactly the sealed claims; every sealed claim had been reviewed and none was stale when sealed; and the seal names the topic's previous seal.
   No label or correction entry names a seal.
   A seal over a claims log that does not verify is reported as one that cannot be checked.

With `--bucket`, it also reads back every copy of the data in the notebook's [storage](storage.md) and checks it.

Nothing can be added to a notebook that does not verify: `maria add`, `correct`, `label`, `seal` and `anchor` refuse.

## Anchors: protection against a rewrite

A chain on its own proves the entries are consistent with each other, but not that they are the original entries.
Someone holding the file could rewrite the whole notebook from the first entry and recompute every hash, and the new chain would verify.

An anchor closes that gap.
`maria anchor` (or `maria publish --anchor`) writes down the head of the chain (the hash of the last entry), how many entries it covers, and the time.
The anchor is only as strong as where it is kept: it must be somewhere the keeper cannot quietly change.
`maria publish` pushes the anchors to a git host, whose history records when each push arrived; an email to a colleague or a public post works too.
A notebook rewritten after an anchor was published would no longer end in that hash, and the pushed history would show it.

Write an anchor at the end of each day's work and after any result you may publish.

## What this proves

- **Nothing in a verified notebook was changed after it was written,** up to the last anchor that was kept outside the notebook.
- **The data files and figures are the ones that were recorded.**
- **The code named by an entry is the code at that commit,** and after `maria publish` that commit exists on the git host.
- **When entries left the keeper's machine,** from the git host's history.

## What this does not prove

- **That the entries are true.** Maria makes a record tamper-evident; it cannot make it honest.
  Like any lab notebook, its value comes from writing what happened, as it happened, including failures.
- **When an entry was written, before it was published.** The time an entry carries is the keeper's clock.
  The git host's push time is outside evidence, but only from the push onwards.
  If you need legally recognised timestamps (for example for patents), have the anchors stamped by a trusted timestamping service as well.
- **Who wrote an entry.** The `author` field is what the keeper typed.
  Maria has no user accounts or signatures; commit signing in git can add signed authorship of each push.
- **That a data file was not changed before it was recorded.** The fingerprint is taken when the entry is added.
- **That `notebook.json` or `anchors.jsonl` are original.** They are not part of the chain.
  Anchors are protected by being pushed, and a changed `notebook.json` shows in git history.

## Checking someone else's notebook

Clone or copy the notebook folder, then:

```bash
maria verify --without-data          # the chain, the figures and the anchors
maria verify --without-data --bucket # also every stored data copy, if you can read the storage
```

Then compare the last anchor with the one in the git host's history (or wherever it was published).
If they match, the notebook you hold is the notebook that was published.
