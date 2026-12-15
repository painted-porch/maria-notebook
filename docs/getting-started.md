# Getting started

This guide takes you from nothing to a notebook that is checked, published and backed up.
Each step stands alone: you can stop after any of them and still have a sound notebook.

## 1. Install

Maria needs Python 3.11 or newer and nothing else.

```bash
pip install maria-notebook
maria --version
```

`git` is needed only for publishing and for recording code by commit.
Node.js is needed only if you upload the viewer to Cloudflare.

## 2. Start a notebook

A notebook is a folder.
Start one per line of research, not per experiment: topics divide the work inside it.

```bash
maria init ~/notebooks/catalase --owner "Jane Doe" --lab "Example Lab" --project "Catalase kinetics"
cd ~/notebooks/catalase
```

The folder now holds `notebook.json` (who keeps it, for which lab and project, when it was started) and an empty `entries.jsonl`.

The standard entry has seven sections: Objective, Materials and methods, Deviations, Observations, Results, Conclusion and Next steps.
If your field writes entries differently, choose your own sections now, because they are fixed for the life of the notebook:

```bash
maria init ~/notebooks/pond-survey --owner "Jane Doe" --lab "Example Lab" --project "Pond survey" \
  --sections "Site" "Conditions" "Counts" "Notes"
```

## 3. Write and add an entry

Write the entry as a Markdown file, anywhere you like.
A `drafts/` folder inside the notebook is a common choice; keep it out of git (see step 6).

```markdown
# Plan: catalase activity at three temperatures

## Objective
Test whether catalase from potato extract loses activity above 40 °C.
We expect the discs to rise more slowly at 50 °C than at 25 °C.

## Materials and methods
Extract from 50 g of potato in 100 mL of phosphate buffer, pH 7.0.
Ten filter-paper discs per temperature (25, 40 and 50 °C) in 3% hydrogen peroxide; time to rise, stopped at 120 s.
```

```bash
maria add drafts/plan.md --kind plan --new-topic kinetics
```

Maria numbers the entry (M-0001), stamps the time it was written, seals it into the chain, and prints its hash.
After the run, add the result, pointing at the plan it builds on and the data it rests on:

```bash
maria add drafts/day1.md --kind experiment --ref M-0001 --data runs/day1.csv --no-code "timed by hand"
```

An entry with `--data` must say how the data was made: `--code` and the committed script that produced it, or `--no-code` and the reason there is none.
[Writing entries](entries.md) explains every option.

## 4. Check it and read it

```bash
maria verify     # is every entry, file and anchor exactly as recorded?
maria toc        # the table of contents
maria serve      # the notebook as web pages, at http://127.0.0.1:8792/
```

`maria verify` exits with status 0 when everything checks out and 1 when anything was changed, so a script can stop on it.

## 5. Correct, never edit

Never edit `entries.jsonl`: Maria would notice, and the notebook would stop verifying.
To fix a mistake, write a correction that quotes the exact words and gives the reason:

```bash
maria correct M-0002 --field observations --was "3 of 10" --now "4 of 10" --why "miscounted the last tray"
```

## 6. Publish it with git

Publishing pushes the record to a git host, which keeps its own history of when each entry left your machine.
That outside history is what makes a wholesale rewrite of the notebook detectable.

```bash
git init -b main
printf 'drafts/\nsite/\nhosting.json\n.maria.lock\n' > .gitignore
git add .gitignore && git commit -m "Start the notebook"
git remote add origin git@github.com:your-lab/catalase-notebook.git   # a private repository
maria publish
```

From then on, run `maria publish` after every entry, and `maria publish --anchor` at the end of each day.
[Publishing with git](publishing.md) explains what is pushed and why.

## 7. Copy your data off your machine

The data files stay where they were written.
To keep a checked copy of every one of them elsewhere, name a storage in `hosting.json` in the notebook folder, for example a shared drive:

```json
{"storage": {"type": "folder", "path": "/Volumes/LabShare/catalase-data"}}
```

```bash
maria store            # copies every data file the storage lacks
maria verify --bucket  # reads every copy back and checks it
```

After that, `maria publish` copies new data each time.
[Storage](storage.md) covers S3, Cloudflare R2, Backblaze and MinIO.

## A daily routine

1. Before a run, add a `plan` entry: what you expect and how you will test it.
2. When something is approved, changed or stopped, add a `note` that says so, quoting the words.
3. When a run finishes, pass or fail, add an `experiment` or `observation` entry with its data and code.
4. Run `maria publish` after each entry.
5. At the end of the day, run `maria publish --anchor`.

Write entries as the work happens, not afterwards.
A notebook's value is that it is contemporaneous: failed runs and mistakes are entries too.
