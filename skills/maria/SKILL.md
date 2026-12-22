---
name: maria
description: >
  Keep the user's Maria lab notebook: numbered, time-stamped entries sealed by a hash chain so
  nothing can be changed after the fact. Use this skill whenever an experiment, analysis, study
  or run is planned, approved, started, paused, stopped, changed, corrected or finished, whenever
  a result is read against what was expected, whenever something goes wrong, and whenever the
  user says "record this", "put it in the notebook", "lab notebook", "notebook entry", "Maria",
  or asks to see or check the notebook. Also use it to distill a topic into claims: when the
  user asks what a topic's results mean or add up to, or claims are stale. Record at the moment
  it happens, not at the end of the session.
user-invocable: true
argument-hint: "[add|correct|claims|seal|verify|toc|serve] or a description of what to record"
---

# Maria: record the work as it happens

Maria is a command-line lab notebook (`pip install maria-notebook`; the command is `maria`).
A notebook is a folder; every entry is sealed into a hash chain, so an entry can be read, referred to and corrected, but never changed.
Documentation: https://github.com/painted-porch/maria-notebook/tree/main/docs

## Find the notebook first

1. If the project's instructions (`CLAUDE.md`, `AGENTS.md`) name a notebook folder, use it.
2. Otherwise run `maria toc` in the current folder: Maria finds a notebook in this folder or the nearest folder above it.
3. If there is none, ask the user once which folder holds the notebook, or whether to start one, and suggest they write the answer into the project's instructions.
   Start a notebook only when the user agrees: `maria init <folder> --owner "<name>" --lab "<lab>" --project "<project>"`.

Then name the notebook in every command, as `maria --notebook <folder> <command> ...`, unless the current folder is the notebook itself.
Without `--notebook`, Maria uses the notebook in the current folder or the nearest folder above it, which may be the wrong one or none.
Give the draft and every `--data`, `--code` and `--figure` path as an absolute path, so each points at the right file from any folder.
The examples below leave `--notebook <folder>` out for brevity; every path in them stands for an absolute path.

Run `maria verify` before the first entry of a session.
If it fails, stop and tell the user; do not add anything on top of a broken record (Maria refuses anyway).

## When to write an entry, without being asked

| Moment | `--kind` | What it must hold |
| --- | --- | --- |
| A plan or hypothesis, before any run | `plan` | The question, what is expected and why, the design, the cost if any, and "proposed, not approved" until the user approves. |
| The user approves, changes or stops something | `note` | Their exact words in quotation marks, and what they change. |
| The design changes, even in discussion before any run | `note` | What the plan said before (quote the earlier entry), what it says now, who changed it, and why. |
| A run, test or analysis finishes, pass or fail | `experiment` | The settings, the exact command, every number with its unit and count, the data files, the code. |
| Something is seen, or something goes wrong | `observation` | What happened, plainly, and what was done about it. |

Failed runs and mistakes are entries too.
Never wait to tidy up first: a notebook's value is that it is written as the work happens.

## How to write an entry

1. Learn the notebook's sections and topics: `cat <folder>/notebook.json` (a `sections` key lists the notebook's own headings; without one, the standard sections are Objective, Materials and methods, Deviations, Observations, Results, Conclusion and Next steps), `maria topics`, and `maria toc` for the latest entries.
2. Write the entry as Markdown in the notebook's `drafts/` folder: a `# Title` line, then each section under a `## ` heading (two hashes) with the notebook's exact wording.
   Put nothing between the title and the first section, and never write a section's name under `###` (as `maria render` prints them): Maria refuses text before the first section and a section name at the wrong heading level.
   Follow `WRITING.md` beside this file.
3. Add it:

```bash
maria add /abs/path/to/notebook/drafts/<file>.md --kind experiment --topic <topic> --ref <ids it builds on> \
  --data <raw data files> --code <the committed script or folder that made them> \
  --figure <picture or plot> "<caption a stranger can read>"
```

   - `--topic` names a line of work the notebook already has (`maria topics` lists them); `--new-topic` starts one, and only when the user's work genuinely begins a new line.
   - `--data` records files by fingerprint where they are. They must not change afterwards.
   - An entry with `--data` must also give `--code` (commit the code first: Maria refuses uncommitted changes) or `--no-code "<reason>"` for data no code made.
   - `--ref` links the entries this one builds on.

4. Publish, in the same turn, if the notebook is published (it is a git repository with a remote): `maria publish`.
   - It refuses until every new entry's code commit is pushed: push the code, then publish again.
   - Exit status 3 means the record was pushed but the viewer was not uploaded: run `maria deploy`.
   - Exit status 4 means the record was pushed but the data copy failed: run `maria store`.
   - Exit status 5 means both: run `maria deploy`, then `maria store`.
5. At the end of a day's work, or after a result the user may share, run `maria publish --anchor`.

## Getting data back

If a data file an entry recorded was lost or changed, `maria verify` names it and Maria refuses to write anything until it is fixed.
Bring the sealed version back from storage with `maria restore <entry>`; if the file was changed, add `--aside <folder>` so the changed version is kept there first.
Never overwrite or "fix" a recorded data file by hand.

## Corrections

Never edit `entries.jsonl`, `anchors.jsonl`, anything in `claims/` or anything in `figures/`.
To fix a mistake, quote the exact words and give the reason; the quoted words must appear exactly once in that section, so quote enough of them to be unique:

```bash
maria correct M-0005 --field observations --was "12 of 10" --now "10 of 10" --why "typed the wrong count"
```

A correction is made once: Maria refuses a second correction of the same words, so check `maria toc` before repeating one after an interruption.
A sealed entry cannot gain a section; to add something missing, write a new entry with `--ref` to the original.
A wrong topic is fixed with `maria label <topic> <id> --remove`, then `maria label <right topic> <id>` (add `--new` if that topic does not exist yet).

## Distilling a topic into claims

Claims say what a topic's entries add up to (see `docs/claims.md`).
Distill a topic when the user asks what it means, after a result that changes what the topic shows, or when `maria claims <topic> --stale` lists claims.

Every `maria claim` command takes `--author`, and without it the step is recorded under the notebook's owner, so an agent always passes its own name: the drafter `--author "Claude (drafter)"`, the reviewer `--author "Claude (independent reviewer)"`.

1. Read every entry on the topic (`maria toc --topic <topic>`, then the entries themselves) and the claims it already has (`maria claims <topic> --all`).
2. For each thing the entries show, add a claim with the weakest strength the evidence honestly supports, every entry for it and every entry against it:

```bash
maria claim add <topic> "<one sentence>" --strength suggests --for M-0012 M-0015 --against M-0014 \
  --role result --doubt "<the doubt it answers, for a control>" --wording "<how it may be said>" \
  --author "Claude (drafter)"
```

   - A single run suggests at most; say "consistent-with" when the entries fit the claim but were not designed to test it.
   - Background facts from outside the notebook take `--background --source "<citation>"`.
   - Role, doubt and wording are optional; fill them when the topic may be presented or told.
3. When the evidence changes, revise with the reason (`maria claim revise <topic> C2 --strength indicates --for ... --why "..." --author "Claude (drafter)"`), and retire a claim that no longer stands (`maria claim retire <topic> C3 --why "..." --author "Claude (drafter)"`).
   Never delete or rewrite a line of a claims log.
4. Adopt the claims you would stand behind (`maria claim adopt <topic> C1 --author "Claude (drafter)"`), then have **a separate agent** review them; you never review claims you drafted or adopted.
   - Start a fresh agent for the review (in Claude Code, a new subagent).
     Give it only the notebook folder, the topic and the claim IDs, never your reasoning or a summary of what the claims mean, so that it judges the entries on their own.
   - Tell it to run `maria` inside the notebook folder (or name the folder, as in `maria --notebook <folder> claims <topic>`), to read every entry on the topic (`maria toc --topic <topic>`, then each entry) and the claims (`maria claims <topic>`), and for each claim to check: does every cited entry actually show this; is the strength the weakest the evidence honestly supports (a single run suggests at most); is any entry on the topic against it but not listed; are the role, doubt and wording right.
   - When it agrees, it records the review itself: `maria claim review <topic> C1 --author "Claude (independent reviewer)" --note "<what it checked>"`.
     When it does not, it writes nothing and reports stronger, weaker, a new wording or retire, with its reason.
   - For each objection, either revise or retire with its reason (`--why "Reviewer: ..." --author "Claude (drafter)"`) and send the revised claims back to the reviewer (a new fresh reviewer if that one can no longer be reached), or, if you think the claim stands as it is, keep it and take it to the user.
   - Ask the user when you and the reviewer still disagree after that round: put the claim, both views and the evidence to them in the chat.
     Record their decision under their name (`--author "<their name>"`): a review if they agree, or a revision or retirement with their words as the reason if they do not.
     After a revision they asked for, ask them whether they agree with the revised claim, and record that review under their name too.
   - If no separate agent can be started (a tool without subagents), ask the user to review instead, one claim at a time, and record only the answers they give.
   - Never record a review in the user's name that they did not give.
     The user can review any claim themselves at any time; at a terminal, `maria review <topic>` asks them claim by claim and records the answers.
5. Before the topic is presented or published (a talk, a poster, a paper, a post, a study page), seal it: `maria seal <topic> --for "<occasion>" --author "Claude (drafter)"`.
   Maria refuses while an adopted claim waits for review or has newer entries beside it, and names each one: have them reviewed first, as in step 4.
   A seal is never undone; when the claims change later, seal again, and the new seal supersedes the old.
6. Publish, as for an entry.

## Rules

- Record what happened, not what should have happened.
- Quote the user's approvals and decisions word for word.
- Never invent numbers; if a number is not known, say so in the entry.
- If any `maria` command refuses, read its message: it says what is wrong and what to do. Do not work around it.
- Never put passwords, tokens or keys in an entry.
- Never run `wrangler` in the notebook folder.
