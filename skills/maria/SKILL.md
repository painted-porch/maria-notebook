---
name: maria
description: >
  Keep the user's Maria lab notebook: numbered, time-stamped entries sealed by a hash chain so
  nothing can be changed after the fact. Use this skill whenever an experiment, analysis, study
  or run is planned, approved, started, paused, stopped, changed, corrected or finished, whenever
  a result is read against what was expected, whenever something goes wrong, and whenever the
  user says "record this", "put it in the notebook", "lab notebook", "notebook entry", "Maria",
  or asks to see or check the notebook. Record at the moment it happens, not at the end of the
  session.
user-invocable: true
argument-hint: "[add|correct|verify|toc|serve] or a description of what to record"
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

1. Run `maria toc` and read a recent entry (for example `maria render | head -80`) to learn this notebook's sections and topics.
   The standard sections are Objective, Materials and methods, Deviations, Observations, Results, Conclusion and Next steps, but a notebook may have its own (`notebook.json` lists them).
2. Write the entry as Markdown in the notebook's `drafts/` folder: a `# Title` line, then `## ` sections with the notebook's exact headings.
   Follow `WRITING.md` beside this file.
3. Add it:

```bash
maria add drafts/<file>.md --kind experiment --topic <topic> --ref <ids it builds on> \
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
5. At the end of a day's work, or after a result the user may share, run `maria publish --anchor`.

## Corrections

Never edit `entries.jsonl`, `anchors.jsonl` or anything in `figures/`.
To fix a mistake, quote the exact words and give the reason:

```bash
maria correct M-0005 --field observations --was "12 of 10" --now "10 of 10" --why "typed the wrong count"
```

A sealed entry cannot gain a section; to add something missing, write a new entry with `--ref` to the original.
A wrong topic is fixed with `maria label <topic> <id> --remove`, then `maria label <right topic> <id>`.

## Rules

- Record what happened, not what should have happened.
- Quote the user's approvals and decisions word for word.
- Never invent numbers; if a number is not known, say so in the entry.
- If any `maria` command refuses, read its message: it says what is wrong and what to do. Do not work around it.
- Never put passwords, tokens or keys in an entry.
- Never run `wrangler` in the notebook folder.
