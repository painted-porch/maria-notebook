# Writing entries

An entry is written as a Markdown file and added with `maria add`.
Once added it is sealed: it can be read, referred to and corrected, but never changed.

## The entry file

The first `# ` line is the title.
Each `## ` heading starts a section, and the heading must be one of the notebook's sections.
A heading Maria does not know is refused, so no text is silently lost.

```markdown
# Catalase activity at three temperatures

## Objective
Test whether catalase from potato extract loses activity above 40 °C.

## Materials and methods
Extract from 50 g of potato in 100 mL of phosphate buffer, pH 7.0 ...

## Results
| Temperature | Discs that rose | Median time |
| --- | --- | --- |
| 25 °C | 10 of 10 | 14 s |
| 50 °C | 4 of 10 | 120 s or more |
```

Sections may hold paragraphs, bullet and numbered lists, pipe tables, **bold**, *italics* and `code`.
The viewer draws them; raw HTML is shown as text, never run.

A good entry lets someone else repeat the work from it alone: the materials, the exact settings with units, counts with their denominators ("4 of 10", not "40%"), and where the full data is.

## Sections

By default a notebook has the seven sections of a standard lab notebook entry:

| Heading | What goes in it |
| --- | --- |
| Objective | The question, as a hypothesis and what it predicts. |
| Materials and methods | Everything needed to repeat the work. |
| Deviations | Where the work departed from the plan, and why. |
| Observations | What was seen, as it was seen. |
| Results | The numbers, with their spread and count. |
| Conclusion | What the result means, and how strongly. |
| Next steps | What is still unknown, and what would decide it. |

A notebook may choose its own sections when it is started, with `maria init --sections`.
The headings become field names: `Materials and methods` becomes `materials_and_methods`, `Yield (%)` becomes `yield`.
They are fixed for the life of the notebook, so that every entry in it can be read the same way.

## Kinds

`--kind` says what the entry is:

| Kind | When |
| --- | --- |
| `plan` | Before a run: the hypothesis, the design, the expected cost. |
| `experiment` | A run or test whose result is read against what was planned. The default. |
| `observation` | Something seen or something that went wrong. |
| `note` | A decision, an approval, a change of plan. |

Three more kinds are written by their own commands: `correction` (by `maria correct`), `label` (by `maria label`) and `synthesis` (by `maria seal`; see [Sealing](claims.md#sealing)).

## References and dates

`--ref M-0003 M-0007` links the entries this one builds on.
Each entry's page in the viewer lists what it builds on and, in turn, which later entries build on it.

Maria stamps the moment an entry is written, in UTC, and that stamp cannot be set by hand.
When the work itself was done earlier, say so with `--work-date 2026-03-14`; both dates are kept.

## Topics

Entries are numbered in the order written, whatever they are about, so lines of work interleave.
A topic shows one line of work on its own:

```bash
maria add plan.md --kind plan --new-topic kinetics        # starts the topic
maria add run.md --topic kinetics                          # joins it
maria add followup.md --ref M-0004                         # no topic named: takes M-0004's topics
maria topics                                               # every topic and its count
maria toc --topic kinetics                                 # one line of work
```

A topic's name is lowercase words joined by hyphens, such as `cell-culture`.
An older entry is never edited to give it a topic; a label entry names it instead, so who labelled what, and when, is part of the record:

```bash
maria label kinetics M-0001..M-0004 M-0009           # gives earlier entries a topic
maria label kinetics M-0009 --remove                 # takes a wrong one off
```

## Figures

`--figure FILE "caption"` attaches a file to show with the entry.
The file is copied into the notebook's `figures/` folder under its hash, so the record holds it and a later change is caught.
Pictures (`.png`, `.jpg`, `.svg` and others) are shown, films (`.mp4`, `.webm`, `.mov`) play, web pages (`.html`, such as an interactive plot) are framed, and data files are previewed and linked.

```bash
maria add run.md --figure plots/rates.png "Rate against temperature, 10 discs each"
```

## Data and code

`--data FILE ...` records raw data files where they are, by path, size and SHA-256.
They are not copied into the notebook, and they must not change afterwards: `maria verify` checks them.
To keep a copy elsewhere, see [Storage](storage.md).

An entry that records data must also say how the data was made:

- `--code PATH` names the script or folder that produced it, inside a git repository.
  Maria records the repository's `origin` address, the exact commit checked out, and the path.
  Code with uncommitted changes is refused, because no commit holds what actually ran.
  `maria publish` then checks that the commit has been pushed, and refuses until it has, so anyone with access to the repository can fetch the exact code behind a published result.
- `--no-code "reason"` says why no code made the data, for example "timed by hand" or "downloaded from the instrument's software".
  The reason is sealed into the entry like everything else.

The viewer links the code at its commit on GitHub, GitLab, Codeberg and Bitbucket.

## Corrections

A mistake is corrected by a new entry, never by an edit:

```bash
maria correct M-0005 --field observations --was "12 of 10" --now "10 of 10" --why "typed the wrong count"
```

`--was` must quote words that are in that section of that entry, exactly, and only once: if they appear twice, quote enough of the surrounding words to pick out the one meant.
The viewer and `maria render` show the old words struck through beside the new ones, with a link to the correction.

## When something cannot be corrected in place

A sealed entry cannot gain a section.
To add something missing, such as a conclusion written later, add a new entry with `--ref` to the original.
The original's page links forward to it.
