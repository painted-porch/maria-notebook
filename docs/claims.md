# Claims: what a topic means

The notebook records what happened, one entry at a time.
After enough entries, you need a level above it: what does everything on this topic add up to, how sure are you, and on what evidence?
Claims are that level.

A claim is one sentence about a topic, with a strength and the entries that support it (and any that count against it).
A background fact is something from outside the notebook that the story needs, with its citation.
Each topic keeps its claims in its own log, `claims/<topic>.jsonl`, beside the notebook's entries.

## A worked example

```bash
maria claim add kinetics "Catalase activity falls above 40 °C." \
  --strength suggests --for M-0002 M-0003 --role result
maria claim add kinetics "Catalase splits hydrogen peroxide into water and oxygen." \
  --background --source "Any biochemistry textbook, the chapter on enzymes"
maria claim adopt kinetics C1
maria claims kinetics
```

```
C1   suggests            adopted, waiting for review
     Catalase activity falls above 40 °C.
     for M-0002 M-0003 · role: result
B1   background          draft
     Catalase splits hydrogen peroxide into water and oxygen.
     source: Any biochemistry textbook, the chapter on enzymes
```

A colleague then reviews it, either by being asked:

```bash
maria review kinetics
```

```
1 claim on kinetics to review.

kinetics C1 · suggests · role: result
  Catalase activity falls above 40 °C.
  for:
    M-0002 Catalase activity at three temperatures
    M-0003 Second run at 50 °C
Agree? [a]gree, [s]tronger, [w]eaker, [c]hange, [r]etire, s[k]ip, [q]uit: a
Note (optional): agreed; repeat with a second extract before saying more
1 agreed, 0 revised, 0 retired, 0 skipped
```

or directly:

```bash
maria claim review kinetics C1 --note "agreed; repeat with a second extract before saying more"
```

When an agent keeps the notebook, the [Maria skill](../skills/maria/SKILL.md) has a second, separate agent review the claims the first one adopted, and asks the person only when the two disagree (or when no separate agent can be started).

Later a second extract gives the same result, so the claim is strengthened, with the reason:

```bash
maria claim revise kinetics C1 --strength indicates --for M-0002 M-0003 M-0007 \
  --why "a second extract (M-0007) gives the same fall"
```

The revision clears the review, because the claim has changed, and the old wording stays in the log.

## The parts of a claim

| Part | What it holds |
| --- | --- |
| ID | `C1`, `C2` for claims and `B1`, `B2` for background facts, numbered per topic. |
| Text | One sentence saying what the entries show. |
| Strength | From weakest to strongest: `may`, `consistent-with`, `suggests`, `indicates`, `strongly-indicates`, `confirms`, `shows`. A single run suggests at most. |
| For, against | Entries on the topic. When the claim is written, Maria refuses an entry that does not exist or is not on the topic (give it the topic with `maria label`). |
| Source | For a background fact, the citation it can be checked against. |
| Role (optional) | Its part when the story is told: `hook`, `context`, `result`, `control`, `limit`, `twist`, `implication`. |
| Doubt (optional) | For a control, the doubt it answers, such as "is it just the heat?". |
| Wording (optional) | How the claim may be said given its strength, such as "falls above 40 °C" but never "always". |

The optional story fields cost nothing to leave out, and they help anyone who later presents the work or tells it to the public: a story is a sequence of claims playing roles, and a control only persuades when the doubt it answers is said first.

## Who does what

A claim starts as a **draft**.
Whoever drafts it, usually an AI agent that has read every entry on the topic, **adopts** it when it is ready to stand behind.
Someone other than the drafter then **reviews** it: a separate AI agent that has not seen the drafter's reasoning, or a person.
A claim may be reviewed again later, for example to confirm it still stands after new entries.
Any **revision** needs a reason and sends the claim back for review.
A claim that no longer stands is **retired** with the reason; it stays in the log and appears with `maria claims <topic> --all`.

Maria records who did each step, but it has no user accounts, so it cannot prove who typed a name.
If the division of labour matters, write it into the agents' instructions (the [Maria skill](../skills/maria/SKILL.md) has a separate agent review the claims, never the agent that drafted them, and the user decide only when the two disagree or no separate agent can be started).

## Keeping claims current

```bash
maria claims kinetics --stale
```

lists every claim that a newer entry may change: an entry on the topic written after the claim was last written or reviewed, a label that puts an older entry on the topic, or a correction to an entry the claim cites.
Reviewing the claim again, or revising it, makes it current again.

## Sealing

When a topic is presented or published (a talk, a poster, a paper, a post), seal its claims first.
A seal is a new entry of the kind `synthesis` that holds every adopted claim on the topic exactly as it stands: its text, strength, entries for and against, source, story fields, and who adopted and reviewed it.
It also holds the occasion, and the number and hash of the claims-log line that was last when it was written.
Drafts and retired claims are not sealed.

Continuing the example, C1 was revised, so it must be reviewed again before the lab meeting.
A seal before that review is refused, with the claim named:

```bash
maria seal kinetics --for "Lab meeting, 12 January"
```

```
refused: not sealed: kinetics C1 is waiting for review; review them first (maria review kinetics), then seal again
```

```bash
maria claim review kinetics C1 --author "John Roe" --note "the second extract agrees"
maria seal kinetics --for "Lab meeting, 12 January"
```

```
M-0008 written: Synthesis of Kinetics for Lab meeting, 12 January; seals 1 claim (line 6 of claims/kinetics.jsonl)
```

Maria also refuses to seal when the record does not verify, when the topic does not exist, when it has no adopted claims, and when an adopted claim has newer entries beside it.

A sealed entry never changes, so a seal is never undone; it is superseded.
The seal itself does not make the claims stale, but what comes after it can.
A third extract is run after the lab meeting and recorded as M-0009, so C1 is stale and the next seal is refused until C1 is reviewed again:

```
refused: not sealed: kinetics C1 has newer entries on the topic (M-0009); review them first (maria review kinetics), then seal again
```

```bash
maria claim review kinetics C1 --author "John Roe" --note "M-0009 agrees"
maria seal kinetics --for "Poster, Example Conference"
```

```
M-0010 written: Synthesis of Kinetics for Poster, Example Conference; seals 1 claim (line 7 of claims/kinetics.jsonl), supersedes M-0008
```

Each seal names the one it supersedes.
The viewer's topic page shows the claims as they stand under "Sealed: <date>, for Poster, Example Conference (M-0010)".
It says so when the adopted claims differ from the sealed ones, or when newer entries may change them; a new draft alone changes nothing that was sealed.
The page of M-0008 shows the claims it sealed and "Superseded by M-0010".

`maria verify` checks every seal against every rule `maria seal` follows, so a seal written by hand is caught: it holds exactly the fields a seal writes and the title its topic and occasion give; the claims log still has the sealed line with the same hash, and that line was the last one when the seal was written; replaying the log up to it gives exactly the sealed claims, every field; every sealed claim had been reviewed and none was stale when sealed; and the seal names the topic's previous seal (or none, for the first).
A seal cannot be corrected with `maria correct`, and it cannot be cited as evidence for a claim; to change what is sealed, change the claims and seal again.
A seal belongs to exactly the topic it sealed, because the chain of seals that supersede each other depends on it, so `maria label` refuses to add a topic to a seal or take one off, and `maria verify` reports a label or correction written by hand that names one.

## For other tools

```bash
maria claims kinetics --json
```

prints the topic's claims as they stand, with their stale lists, for anything that builds on them: a presentation, a study page, a short video or its post.
A tool that tells the story can then tie every sentence it says to a claim ID, and every claim leads down to entries, data and code.

## Integrity

A claims log is chained like the notebook: each line names its topic and carries the hash of the line before it and its own.
`maria verify` names a changed or removed line, a log in the wrong topic's file, a log for a topic the notebook does not have, and anything in `claims/` that is not a log.
It also replays every line against the rules, so a line written by hand that adopts a claim that was never added, or adds a claim a second time, is reported rather than believed.
Nothing is added to a log that does not verify, and every change is checked and written while the notebook's write lock is held, so two writers at once cannot both act on the same state.
`maria publish` commits the logs with the rest of the record and refuses to push if a line already published was changed.
Anchors cover the notebook's entries; a claims log's protection against a wholesale rewrite is its pushed history.
