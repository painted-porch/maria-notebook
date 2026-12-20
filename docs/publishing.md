# Publishing with git

`maria publish` commits the notebook's record and pushes it to a git host.
The pushed copy, with the host's history and the time each push arrived, lives outside your machine, which is what turns an anchor into protection against a rewritten notebook.
Any git host works: GitHub, GitLab, Codeberg, Bitbucket, or your institution's server.

## Setting it up

The notebook folder must be the top of a git repository with a remote named `origin`.
Use a private repository unless you mean to publish your notebook.

```bash
cd ~/notebooks/catalase
git init -b main
printf 'drafts/\nsite/\nhosting.json\n.maria.lock\n' > .gitignore
git add .gitignore && git commit -m "Start the notebook"
git remote add origin git@github.com:your-lab/catalase-notebook.git
maria publish
```

## What `maria publish` does

1. Verifies the notebook, and stops if it does not verify.
2. Checks that the entries and anchors already pushed are an exact beginning of the ones you have now, since they are only ever appended to.
   If anything already published was changed or removed, it stops.
3. Checks that every commit named by a new entry's `--code` is on its repository's remote, and stops until it is (push the code first).
4. With `--anchor`, writes an anchor.
5. Commits only the record: `notebook.json`, `entries.jsonl`, `anchors.jsonl` and `figures/`.
   Drafts, the built viewer and `hosting.json` are never committed.
6. Pushes, never forcing.
7. If `hosting.json` names [storage](storage.md), copies any data files the storage lacks.
8. If `hosting.json` names a Cloudflare Worker, uploads the [viewer](viewer.md).

If only the push failed (for example, no network), run `maria publish` again later: it pushes what is waiting.

## Exit status

| Status | Meaning | What to do |
| --- | --- | --- |
| 0 | Done. | |
| 1 | The notebook does not verify. Nothing was published. | Find out why with `maria verify`. Do not add on top of a broken record. |
| 2 | Refused (for example, the code commit is not pushed, or the published record was changed). | Read the message; it says what to do. |
| 3 | The record was pushed, but the viewer was not uploaded. | Run `maria deploy`. |
| 4 | The record was pushed, but not every data file was copied. | Run `maria store`. |
| 5 | The record was pushed, but neither was the viewer uploaded nor every data file copied. | Run `maria deploy`, then `maria store`. |

## Keeping the data out of git

Raw data files are referenced by fingerprint, not committed, so a notebook repository stays small and can be shared without sharing the data.
Figures are the exception: they are part of the record and are committed.
Keep large or sensitive files out of figures; record them as `--data` instead.
