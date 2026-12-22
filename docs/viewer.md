# The viewer

The viewer is a folder of plain web pages built from the notebook.
It needs no server-side code, so it can be opened from disk, served on your machine, or put on any static web host.

## Looking at your own notebook

```bash
maria serve              # builds the pages and serves them at http://127.0.0.1:8792/
maria serve --port 9000
maria site               # builds them into site/ without serving
maria site --out /tmp/notebook-pages
```

The pages are:

- **The contents** (`index.html`): who keeps the notebook, whether it verifies, the topics, and every entry.
- **A page per entry**: its sections, corrections shown in place, figures, code at its commit, data fingerprints, what it builds on and what builds on it, the claims that cite it, and its seal.
  A synthesis entry's page shows the claims it sealed, and which later synthesis superseded it.
- **A page per topic**: one line of work, with links to step through it, and its claims: adopted claims first, then drafts, then retired claims (collapsed, with the reason), each stale claim marked with the newer entries, under the topic's newest seal.
- **The chain** (`chain.html`): the anchors, then every link of the chain.

Every page carries a box that says whether the notebook verified when the pages were built, and names the problem if it did not.
Build the viewer on the machine that has the data, so the box reports a full check.
A copy built elsewhere with `--without-data` says how many data files were not checked.

## Hosting it

A notebook usually holds unpublished work, so put the viewer somewhere only the right people can open.

**Any static host.**
Build with `maria site --out <folder>` and upload the folder to any host that serves static files and can require a login: an institutional web server behind single sign-on, a private GitHub or GitLab Pages site (where your plan supports access control), Netlify or Vercel with password protection, or an internal file share.

**Cloudflare, built in.**
Maria can upload the viewer as a Cloudflare Worker that serves the pages, every time you publish.
Name the Worker in `hosting.json`:

```json
{"worker": "example-lab-notebook",
 "account_id": "<your Cloudflare account id>",
 "token_file": "~/.config/maria/cloudflare-token",
 "workers_dev": false}
```

```bash
maria deploy     # builds and uploads; maria publish does this too
```

The token needs Account, Workers Scripts: Edit.
The upload runs Cloudflare's `wrangler` tool at a pinned version through `npx`, so Node.js must be installed.
Maria writes wrangler's configuration to a temporary folder and turns wrangler's automatic configuration off, so it never writes into your notebook.
Do not run `wrangler` by hand in the notebook folder: some of its commands deploy on their own and write files there.

The Worker's public `*.workers.dev` address is off until you set `"workers_dev": true`.
Protect that address first, with Cloudflare Access (Zero Trust, free for small teams) set to allow only the people who should read the notebook, and check from a private browser window that it asks for a login before you turn it on.
Every upload applies the setting, so it stays as you chose it.
