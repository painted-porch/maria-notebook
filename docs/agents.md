# AI agents

Maria was built to be kept by AI agents as well as by people.
An agent that plans and runs experiments (a coding assistant such as Claude Code, Codex or Cursor, or an agent of your own) can write an entry at each moment that matters, as it happens, with the exact commands, numbers, data and code.
The hash chain then makes the agent's record as trustworthy as a careful person's: nothing it wrote can be quietly tidied afterwards, by the agent or anyone else.

## Why it fits agents

- **Everything is a command.** `maria add`, `correct`, `label`, `publish`: no browser, no forms.
- **Exit statuses are meaningful.** An agent can stop when `maria verify` returns 1, and knows to run `maria deploy` after 3 and `maria store` after 4.
- **Refusals say what to do.** A refused entry names the problem and the fix, such as "commit them, then add the entry".
- **Several agents can share one notebook.** Writers take turns through a lock file (`.maria.lock`), so two agents adding entries at the same moment cannot fork the chain.
- **The record is contemporaneous by construction.** The time stamp is the tool's, not the writer's.

## The Maria skill for Claude Code

The repository ships a ready-made skill in [`skills/maria/`](../skills/maria/): `SKILL.md` tells the agent when to write an entry and how, and `WRITING.md` is a short guide to writing a good one.
Claude Code loads it whenever an experiment is planned, run, changed or finished, or when you say "record this", and you can call it yourself with `/maria`.

Install it for every project on your machine:

```bash
mkdir -p ~/.claude/skills/maria
for f in SKILL.md WRITING.md; do
  curl -fsSL "https://raw.githubusercontent.com/painted-porch/maria-notebook/main/skills/maria/$f" -o ~/.claude/skills/maria/$f
done
```

Or for one project only, put the same two files in that project's `.claude/skills/maria/`.
Then tell the agent which notebook to keep, in the project's `CLAUDE.md`:

```markdown
Keep the lab notebook at ~/notebooks/catalase with the maria skill.
```

The skill finds the notebook, reads its sections and topics, writes each entry as a draft, adds it with its data and code, and publishes it.
Edit your copy freely: the topics you care about, what your lab must record for a paid run, or a house style for entries.

## Instructions for other agents

Agents that do not read skills follow written instructions: an `AGENTS.md` file in the project, or a system prompt.
The text below is a starting point; adapt the notebook path, the topics and the rules to your work.

```markdown
## Lab notebook

Record experiments in the Maria notebook at ~/notebooks/<name>, as they happen, not at the end.

Write one entry at each of these moments:
- a plan or hypothesis, before any run (--kind plan): predictions, design, cost, and "proposed, not approved" until approved;
- an approval, change or stop by a person (--kind note): their exact words in quotes;
- a change of design (--kind note): what the plan said before, what it says now, and why;
- a finished run, pass or fail (--kind experiment): settings, exact command, every number, the run's files as --data and the script as --code;
- something that went wrong (--kind observation): what happened and what was done.

How:
1. Write the entry as Markdown in drafts/: a "# Title" line, then "## " sections (run `maria toc` and read a recent entry to see the notebook's sections).
2. Add it: `maria add drafts/<file>.md --kind <kind> --topic <topic> --ref <ids it builds on> --data <files> --code <script>`.
   Commit the script before adding the entry, and push it before publishing.
   Data no code made takes --no-code "<reason>".
3. Run `maria publish` in the same turn, after every entry.
4. Run `maria publish --anchor` at the end of each day's work.

Rules:
- Never edit entries.jsonl or anything in figures/. Correct with `maria correct ... --was "<exact words>" --now "..." --why "..."`.
- Record what happened, not what should have happened. Failed runs are entries.
- If `maria verify` fails, stop and tell a person. Do not add on top of a broken record.
- Exit 3 from publish: run `maria deploy`. Exit 4: run `maria store`.
- Never run `wrangler` in the notebook folder.
```

## Good practice

- **One notebook per line of research, shared by every agent working on it,** with topics for the separate lines of work inside it.
- **Have the agent quote people.** When a person approves or stops something, the agent should record their words, not a paraphrase.
- **Name the cost.** For paid runs, have the agent record what was spent against what was approved.
- **Review the drafts folder occasionally.** Drafts are not part of the record; they show what the agent meant to write.
