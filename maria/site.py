"""
The notebook's viewer: a folder of plain web pages built from the record.

``build`` writes ``index.html`` (who keeps the notebook, whether the chain
verifies, the topics and the table of contents), ``chain.html`` (every link of
the chain and every anchor, reached from the integrity box), one page a
topic listing only that line of work's entries and its claims (adopted, then drafts,
then retired, with the newest seal), and one page an entry, with the claims that cite it,
its sections, its corrections struck through, its figures shown as their
kind needs (a page such as an interactive plot is framed, a picture is an image, a film
plays, a data file is previewed and linked) and the hashes that tie it to the
entry before it. Every word from the record is escaped. The pages need no
server and no network except the fonts; ``maria serve`` serves them locally.
"""

from __future__ import annotations

import html
import itertools
import re
import shutil
from pathlib import Path
from typing import Any

from maria import claims as claims_log
from maria import seal
from maria.code import web_link
from maria.journal import Notebook, topic_title

FRAMED = {".html", ".htm"}
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
FILMS = {".mp4", ".webm", ".mov"}
TEXT = {".json", ".jsonl", ".csv", ".txt", ".md", ".py", ".log"}

STYLE = """
:root{--bg:#f4f1ea;--panel:#fbfaf6;--ink:#1f1b16;--body:#3b342b;--mute:#6f6556;--line:#d9d2c3;
  --red:#9c2b25;--green:#3f5226;--mono:'IBM Plex Mono',ui-monospace,monospace;--serif:'Newsreader',Georgia,serif;}
@media (prefers-color-scheme:dark){:root{--bg:#16140f;--panel:#1e1b15;--ink:#f1ece2;--body:#d6cfc1;--mute:#a1978a;
  --line:#3a342a;--red:#e0796f;--green:#a9c08a;}}
*{box-sizing:border-box;} html{-webkit-text-size-adjust:100%;}
body{margin:0;background:var(--bg);color:var(--body);font:17px/1.6 var(--serif);}
main{max-width:920px;margin:0 auto;padding:28px 16px 80px;}
a{color:var(--ink);} h1,h2,h3{color:var(--ink);font-weight:600;line-height:1.2;}
h1{font-size:30px;margin:6px 0 4px;} h2{font-size:20px;margin:34px 0 8px;border-bottom:1px solid var(--line);padding-bottom:6px;}
.meta{font:12.5px/1.5 var(--mono);color:var(--mute);letter-spacing:.04em;}
.ok,.bad{font:13px/1.5 var(--mono);padding:10px 12px;border-radius:4px;margin:14px 0;}
.ok{border:1px solid var(--green);color:var(--green);} .bad{border:2px solid var(--red);color:var(--red);}
table{border-collapse:collapse;width:100%;font-size:15px;} th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top;}
th{font:11.5px var(--mono);text-transform:uppercase;letter-spacing:.1em;color:var(--mute);}
td.id{font-family:var(--mono);white-space:nowrap;}
.tw{overflow-x:auto;}
.kind{font:11px var(--mono);text-transform:uppercase;letter-spacing:.1em;border:1px solid var(--line);border-radius:3px;padding:1px 6px;}
.chain{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:10px 0;font:11.5px var(--mono);}
.chain a{text-decoration:none;border:1px solid var(--line);background:var(--panel);border-radius:3px;padding:4px 7px;}
.chain span{color:var(--mute);}
.section p{margin:8px 0;} .section ul,.section ol{margin:8px 0;padding-left:24px;} .section li{margin:3px 0;}
.section .tw{margin:12px 0;} .section td code{white-space:nowrap;} code{font:14px var(--mono);background:var(--panel);border:1px solid var(--line);border-radius:3px;padding:0 4px;}
del{color:var(--red);} ins{text-decoration:none;color:var(--green);font-weight:600;}
figure{margin:18px 0;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px;}
figure iframe{width:100%;aspect-ratio:16/6;height:auto;border:0;background:#fff;border-radius:3px;}
figure img,figure video{max-width:100%;display:block;margin:0 auto;border-radius:3px;}
figcaption{font-size:14.5px;color:var(--mute);margin-top:8px;}
pre{font:12.5px/1.5 var(--mono);background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:10px;overflow-x:auto;white-space:pre;}
.nav{display:flex;justify-content:space-between;gap:10px;font:13px var(--mono);margin:8px 0 18px;}
.hash{font:11.5px/1.6 var(--mono);color:var(--mute);word-break:break-all;}
.topics{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0;}
.topic{font:12px var(--mono);text-decoration:none;border:1px solid var(--line);background:var(--panel);border-radius:999px;padding:3px 10px;white-space:nowrap;}
.topic.on{background:var(--ink);color:var(--bg);border-color:var(--ink);}
td .topic{font-size:11px;padding:1px 7px;margin:0 4px 2px 0;display:inline-block;}
.stale{font:11px var(--mono);text-transform:uppercase;letter-spacing:.1em;color:var(--red);border:1px solid var(--red);border-radius:3px;padding:1px 6px;}
h3{font-size:16px;margin:22px 0 6px;} details>summary{cursor:pointer;font:13px var(--mono);color:var(--mute);margin:18px 0 8px;}
td .meta{display:block;margin-top:3px;} td.when{white-space:nowrap;} table.contents th{white-space:nowrap;} table.claims{table-layout:fixed;} .claims td{overflow-wrap:break-word;} .claims td a{white-space:nowrap;}
.tnav{display:flex;justify-content:space-between;gap:10px;font:12.5px var(--mono);margin:4px 0;}
@media (max-width:640px){
  table.contents thead{display:none;}
  table.contents,table.contents tbody{display:block;}
  table.contents tr{display:grid;grid-template-columns:auto auto 1fr;column-gap:12px;align-items:baseline;padding:9px 0;border-bottom:1px solid var(--line);}
  table.contents td{display:block;border:0;padding:0;} table.contents td.k{justify-self:end;}
  table.contents td.title,table.contents td.also{grid-column:1/-1;padding-top:4px;} table.contents td.also:empty{display:none;}}
@media (max-width:860px){
  table.claims thead,table.claims colgroup{display:none;}
  table.claims,.claims tbody,.claims tr,.claims td{display:block;width:auto;}
  .claims tr{padding:10px 0;border-bottom:1px solid var(--line);} .claims td{border:0;padding:3px 0;}
  .claims td.id,.claims td.lvl{display:inline-block;padding-right:10px;font-weight:600;} .claims td:empty{display:none;}
  .claims td[data-label]::before{content:attr(data-label) ": ";font:11px var(--mono);text-transform:uppercase;letter-spacing:.1em;color:var(--mute);}}
@media (max-width:560px){figure iframe{aspect-ratio:4/3;} h1{font-size:25px;}
  .tnav .long{display:none;} .tnav{align-items:center;}}
"""

FONTS = ("https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,400;6..72,600"
         "&family=IBM+Plex+Mono:wght@400;600&display=swap")


def esc(value: Any) -> str:
    """Escape a value from the record for a page."""
    return html.escape(str(value), quote=True)


#: An entry's ID as Maria writes it; only these are linked, so a forged ID is shown as text.
ENTRY_ID = re.compile(r"M-\d{4,}")


def entry_link(eid: Any, inner: str | None = None, attrs: str = "") -> str:
    """
    Link to an entry's page, or show the ID as plain text when it is not an entry ID.

    Parameters
    ----------
    eid : Any
        The ID, as the record holds it; a hand-written one may be anything.
    inner : str | None
        Safe HTML to show inside the link; the escaped ID when None.
    attrs : str
        Safe extra attributes for the link, such as a class.

    Returns
    -------
    str
        Safe HTML: a link only for an ID matching ``M-NNNN``, so nothing such as
        ``javascript:`` can ever become a link.
    """
    shown = esc(eid) if inner is None else inner
    if isinstance(eid, str) and ENTRY_ID.fullmatch(eid):
        return f'<a{attrs} href="{eid}.html">{shown}</a>'
    return shown


def page(title: str, body: str) -> str:
    """Wrap a page's body in the document every page shares."""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(title)}</title>"
            f'<link rel="stylesheet" href="{FONTS}"><style>{STYLE}</style></head>'
            f"<body><main>{body}</main></body></html>\n")


def integrity(problems: list[str], anchors: int, unchecked: int = 0, link: bool = True) -> str:
    """
    Say whether the record verifies, in a box that cannot be missed when it does not.

    ``unchecked`` counts raw data files that were not on the machine that built
    the pages; the box says so rather than claim they were checked. ``link``
    adds a link to the chain page (left off on that page itself).
    """
    see = ' <a href="chain.html">See the chain and its anchors</a>.' if link else ""
    if not problems:
        files = ("every figure and data file is unchanged" if not unchecked else
                 f"every figure is unchanged ({unchecked} raw data file"
                 f"{' stays' if unchecked == 1 else 's stay'} on the keeper's machine and"
                 f" {'was' if unchecked == 1 else 'were'} not checked here)")
        return (f'<div class="ok">The chain verifies: every entry matches its hash and follows the one'
                f" before it, {files}, and "
                f"{'the anchor still matches' if anchors == 1 else (f'all {anchors} anchors still match' if anchors else 'no anchor has been written yet')}"
                f".{see}</div>")
    items = "".join(f"<li>{esc(p)}</li>" for p in problems)
    return f'<div class="bad"><b>This notebook does not verify.</b><ul>{items}</ul>{see}</div>'


#: A table row, a bullet item and a numbered item, as a section is written.
ROW = re.compile(r"^\s*\|")
BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
RULE_ROW = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def inline(text: str, marks: dict[str, str]) -> str:
    """
    Show one run of text: escaped, with **bold**, *italic* and `code` drawn and corrections put back.

    Parameters
    ----------
    text : str
        Raw text from an entry.
    marks : dict[str, str]
        Placeholders standing for corrections, each with the markup to show in its place.

    Returns
    -------
    str
        Safe HTML.
    """
    out = esc(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?<![*\w])\*([^*\s][^*]*?)\*(?![*\w])", r"<i>\1</i>", out)
    for mark, markup in marks.items():
        out = out.replace(mark, markup)
    return out


def cells(line: str) -> list[str]:
    """Split one table row into its cells."""
    row = line.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") else row
    return [cell.strip() for cell in row.split("|")]


def section_html(text: str, marks: dict[str, str]) -> str:
    """
    Show a section as the paragraphs, lists and tables it was written as.

    A blank line ends a paragraph, and the lines inside one join with a space,
    so one sentence a line still reads as prose. Lines starting with ``-`` or
    ``1.`` are lists (an indented line continues the item above it). Lines
    starting with ``|`` are a table; when its second row is a rule of dashes,
    the first row is the header. Nothing in the text can add markup of its
    own: it is escaped before anything is drawn.

    Parameters
    ----------
    text : str
        The section, as written.
    marks : dict[str, str]
        As for :func:`inline`.

    Returns
    -------
    str
        Safe HTML.
    """
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if ROW.match(line):
            rows = []
            while i < len(lines) and ROW.match(lines[i]):
                rows.append(lines[i])
                i += 1
            head = ""
            if len(rows) > 1 and RULE_ROW.match(rows[1]):
                head = "<thead><tr>" + "".join(f"<th>{inline(c, marks)}</th>" for c in cells(rows[0])) + "</tr></thead>"
                rows = rows[2:]
            body = "".join("<tr>" + "".join(f"<td>{inline(c, marks)}</td>" for c in cells(r)) + "</tr>" for r in rows)
            out.append(f'<div class="tw"><table>{head}<tbody>{body}</tbody></table></div>')
            continue
        listed = NUMBERED if NUMBERED.match(line) else BULLET if BULLET.match(line) else None
        if listed is not None:
            items: list[str] = []
            while i < len(lines) and lines[i].strip():
                found = listed.match(lines[i])
                if found:
                    items.append(found.group(1))
                elif items and lines[i][:1] in (" ", "\t"):
                    items[-1] += " " + lines[i].strip()
                else:
                    break
                i += 1
            tag = "ol" if listed is NUMBERED else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(item, marks)}</li>" for item in items) + f"</{tag}>")
            continue
        para = []
        while (i < len(lines) and lines[i].strip() and not ROW.match(lines[i])
               and not BULLET.match(lines[i]) and not NUMBERED.match(lines[i])):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline(' '.join(para), marks)}</p>")
    return "".join(out)


def code_cell(record: dict[str, Any]) -> str:
    """Return a code record's repository, linked to the code at its commit when on GitHub."""
    link = web_link(record)
    return f'<a href="{esc(link)}">{esc(record["repo"])}</a>' if link else esc(record["repo"])


def chain_body(entries: list[dict[str, Any]], anchors: list[dict[str, Any]], banner: str) -> str:
    """
    Return the chain page: every entry as a link with the start of its hash, then every anchor.

    The first page only says whether the chain verifies and links here, so the
    contents are not pushed below a wall of links.
    """
    links = '<div class="chain"><span>start</span>' + "".join(
        "<span>&rarr;</span>" + entry_link(e["id"], f'{esc(e["id"])} · {esc(e["hash"][:6])}',
                                           f' title="{esc(e["hash"])}"') for e in entries) + "</div>"
    rows = "".join(f'<tr><td>{esc(m["at"][:19].replace("T", " "))} UTC</td><td>after {m["entries"]}'
                   f' entr{"y" if m["entries"] == 1 else "ies"}</td><td class="hash">{esc(m["head"])}</td></tr>'
                   for m in anchors)
    marks = (f'<div class="tw"><table><thead><tr><th>Written</th><th>Covers</th><th>Head of the chain</th>'
             f"</tr></thead><tbody>{rows}</tbody></table></div>" if anchors else
             "<p>No anchor has been written yet.</p>")
    return ('<div class="nav"><span></span><a href="index.html">Contents</a><span></span></div>'
            f"{banner}<h1>The chain</h1>"
            "<p>Each entry carries the fingerprint (SHA-256 hash) of the one before it, so changing any"
            " word in any entry breaks every link after it.</p>"
            "<h2>Anchors</h2>"
            "<p>An anchor writes down the head of the chain at a moment, and is pushed to a copy the"
            " keeper cannot quietly change. A notebook rewritten from its first entry would no longer"
            f" end in these fingerprints.</p>{marks}<h2>Every link</h2>"
            "<p>The first six characters of each fingerprint are shown; hold the pointer on a link for"
            f" the whole of it.</p>{links}")


def figure_html(fig: dict[str, Any], root: Path) -> str:
    """Show one figure as its kind needs."""
    src = esc(fig["file"])
    suffix = Path(fig["name"]).suffix.lower()
    caption = (f'<figcaption>{esc(fig.get("caption") or fig["name"])}'
               f' <span class="meta">({esc(fig["name"])}, {fig["bytes"]:,} bytes)</span></figcaption>')
    if suffix in FRAMED:
        body = f'<iframe src="{src}" title="{esc(fig.get("caption") or fig["name"])}" loading="lazy"></iframe>'
    elif suffix in PICTURES:
        body = f'<img src="{src}" alt="{esc(fig.get("caption") or fig["name"])}">'
    elif suffix in FILMS:
        body = f'<video src="{src}" controls muted playsinline preload="metadata"></video>'
    else:
        preview = ""
        if suffix in TEXT:
            with (root / fig["file"]).open(errors="replace") as handle:
                lines = [next(handle, "") for _ in range(8)]
            preview = f"<pre>{esc(''.join(lines).rstrip())}</pre>"
        body = f'{preview}<a href="{src}">Open {esc(fig["name"])}</a>'
    return f"<figure>{body}{caption}</figure>"


def topic_link(topic: str, on: bool = False, count: int | None = None) -> str:
    """Link to a topic's page, as a chip."""
    label = esc(topic_title(topic)) + (f" ({count})" if count is not None else "")
    return f'<a class="topic{" on" if on else ""}" href="topic-{esc(topic)}.html">{label}</a>'


def topics_bar(topics: dict[str, list[str]], known: list[str], total: int, current: str | None) -> str:
    """The row of topics, each with how many entries it holds, and the whole notebook first."""
    counts = {t: sum(t in held for held in topics.values()) for t in known}
    return ('<div class="topics">'
            f'<a class="topic{" on" if current is None else ""}" href="index.html">All ({total})</a>'
            + "".join(topic_link(t, t == current, counts[t]) for t in known) + "</div>")


def contents_table(entries: list[dict[str, Any]], topics: dict[str, list[str]],
                   shown: str | None = None) -> str:
    """The table of contents for the entries given, with each entry's topics other than ``shown``."""
    rows = "".join(
        f'<tr><td class="id">{entry_link(e["id"])}</td>'
        f'<td class="meta when">{esc(e["recorded_at"][:16].replace("T", " "))}</td>'
        f'<td class="k"><span class="kind">{esc(e["kind"])}</span></td><td class="title">{esc(e["title"])}'
        + (f' <span class="meta">({len(e.get("figures") or [])} figure'
           f'{"" if len(e.get("figures") or []) == 1 else "s"})</span>' if e.get("figures") else "")
        + '</td><td class="also">' + "".join(topic_link(t) for t in topics[e["id"]] if t != shown)
        + "</td></tr>"
        for e in entries)
    heading = "Topic" if shown is None else "Also in"
    return ('<div class="tw"><table class="contents"><thead><tr><th>Entry</th><th>Written (UTC)</th>'
            f"<th>Kind</th><th>Title</th><th>{heading}</th></tr></thead><tbody>{rows}</tbody></table></div>")


def entry_links(ids: Any) -> str:
    """Link each entry ID to its page, joined by commas."""
    return ", ".join(entry_link(i) for i in (ids if isinstance(ids, list) else []))


def claim_row(claim: dict[str, Any], last: str, newer: list[str] | None = None,
              label: str = "") -> str:
    """
    Return one claim as a table row: ID, strength, text, role, evidence, and ``last``.

    Parameters
    ----------
    claim : dict[str, Any]
        A claim as the log replays it, or as a synthesis sealed it.
    last : str
        The last cell, already safe HTML: who reviewed it, or why it was retired.
    newer : list[str] | None
        The newer entries that may change it; when given, the claim is marked stale.
    label : str
        What the last cell holds, shown before it when a narrow screen stacks the row.

    Returns
    -------
    str
        Safe HTML: every word from the record is escaped.
    """
    background = claim.get("kind") == "background"
    level = "background" if background else str(claim.get("strength") or "").replace("-", " ")
    if background:
        evidence = f"Source: {esc(claim.get('source') or '')}"
    else:
        evidence = "For " + entry_links(claim.get("for"))
        if claim.get("against"):
            evidence += "<br>Against " + entry_links(claim.get("against"))
    text = esc(claim.get("text") or "")
    for field, name in (("wording", "Wording"), ("doubt", "Doubt it answers")):
        if claim.get(field):
            text += f'<span class="meta">{name}: {esc(claim[field])}</span>'
    if newer:
        text += (f' <span class="stale">stale</span><span class="meta">newer on the topic:'
                 f" {entry_links(newer)}</span>")
    labelled = f' data-label="{esc(label)}"' if label else ""
    return (f'<tr id="claim-{esc(claim.get("id"))}"><td class="id">{esc(claim.get("id"))}</td>'
            f'<td class="lvl">{esc(level)}</td><td>{text}</td>'
            f'<td data-label="Role">{esc(claim.get("role") or "")}</td>'
            f"<td>{evidence}</td><td{labelled}>{last}</td></tr>")


def reviewed_cell(claim: dict[str, Any]) -> str:
    """Say who reviewed an adopted claim, with their note, or that it waits for review; and who adopted it."""
    adopted = (f'<span class="meta">adopted by {esc(claim["adopted_by"])}</span>'
               if claim.get("adopted_by") else "")
    if not claim.get("reviewed_by"):
        return "waiting for review" + adopted
    note = claim.get("review_note")
    return (esc(claim["reviewed_by"]) + (f'<span class="meta">{esc(note)}</span>' if note else "")
            + adopted)


def claims_table(rows: list[str], last: str) -> str:
    """Wrap claim rows in a table whose last column is headed ``last``."""
    widths = "".join(f'<col style="width:{w}%">' for w in (6, 12, 31, 9, 18, 24))
    return (f'<div class="tw"><table class="claims"><colgroup>{widths}</colgroup><thead><tr>'
            "<th>ID</th><th>Strength</th><th>Claim</th>"
            f"<th>Role</th><th>Evidence</th><th>{esc(last)}</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table></div>")


#: A topic's claims as the viewer reads them: the claims, their stale lists and the log's length.
TopicClaims = tuple[dict[str, dict[str, Any]], dict[str, list[str]], int]


def read_claims(book: Notebook, topic: str, entries: list[dict[str, Any]]) -> TopicClaims | None:
    """
    Read a topic's claims for the pages, without refusing as the commands do.

    Returns
    -------
    TopicClaims or None
        The claims, their stale lists and how many lines the log has; empty when the topic
        has no log; None when the log does not verify (the integrity box names why).
    """
    path = claims_log.log_path(book, topic)
    if not path.is_file():
        return {}, {}, 0
    found, trouble = claims_log.read_log(path, topic)
    if trouble:
        return None
    state, trouble = claims_log.replay(found)
    if trouble:
        return None
    return state, claims_log._stale(book, topic, state, entries), len(found)


def claims_section(read: TopicClaims | None, seals: list[dict[str, Any]]) -> str:
    """
    Return a topic page's Claims section: the newest seal, adopted claims, drafts, then retired.

    Parameters
    ----------
    read : TopicClaims | None
        What :func:`read_claims` returned for the topic.
    seals : list[dict[str, Any]]
        The topic's synthesis entries, oldest first.

    Returns
    -------
    str
        Safe HTML; empty when the topic has no claims and has never been sealed.
    """
    if read is None:
        return ('<h2>Claims</h2><div class="bad">The claims log of this topic does not verify, so'
                " its claims are not shown; the box above names the problem.</div>")
    state, newer, _ = read
    if not state and not seals:
        return ""
    out = ["<h2>Claims</h2>"]
    if seals:
        newest = seals[-1]
        held = newest.get("seals")
        sealed: dict[str, Any] = held if isinstance(held, dict) else {}
        if sealed.get("claims") != seal.snapshot(state):
            note = " The adopted claims have changed since."
        elif any(c["status"] == "adopted" and cid in newer for cid, c in state.items()):
            note = " Newer entries may change the sealed claims; they are marked stale below."
        else:
            note = ""
        out.append(f'<p class="meta">Sealed: {esc(newest["recorded_at"][:10])}, for'
                   f' {esc(sealed.get("occasion") or "")} ({entry_link(newest["id"])}).{note}</p>')
    adopted = [claim_row(c, reviewed_cell(c), newer.get(cid), "Reviewed by") for cid, c in state.items()
               if c["status"] == "adopted"]
    drafts = [claim_row(c, "draft", newer.get(cid), "Status") for cid, c in state.items()
              if c["status"] == "draft"]
    retired = [claim_row(c, f"Retired: {esc(c['retired_why'])}") for c in state.values()
               if c["status"] == "retired"]
    if adopted:
        out.append("<h3>Adopted</h3>" + claims_table(adopted, "Reviewed by"))
    if drafts:
        out.append("<h3>Drafts</h3>" + claims_table(drafts, "Status"))
    if retired:
        out.append(f"<details><summary>Retired claims ({len(retired)})</summary>"
                   + claims_table(retired, "Why") + "</details>")
    return "".join(out)


def synthesis_html(entry: dict[str, Any], superseded_by: str | None) -> str:
    """Return a synthesis entry's sealed claims, with what it supersedes and what superseded it."""
    sealed = entry.get("seals")
    if not isinstance(sealed, dict) or not isinstance(sealed.get("claims"), list):
        return ('<div class="section"><p>This synthesis has no readable seal; the box above'
                " names the problem.</p></div>")
    topic = str(sealed.get("topic"))
    parts = [f'<div class="section"><p>The adopted claims on {topic_link(topic)} as they stood at'
             f" line {esc(sealed.get('log_seq'))} of <code>claims/{esc(topic)}.jsonl</code>,"
             f" sealed for {esc(sealed.get('occasion') or '')}.</p></div>"]
    if sealed.get("supersedes"):
        parts.append(f'<div class="meta">Supersedes {entry_link(sealed["supersedes"])}</div>')
    if superseded_by:
        parts.append(f'<div class="meta">Superseded by {entry_link(superseded_by)}: the claims were'
                     " sealed again.</div>")
    rows = [claim_row(c, reviewed_cell(c), label="Reviewed by") for c in sealed["claims"]
            if isinstance(c, dict)]
    parts.append("<h2>Sealed claims</h2>" + claims_table(rows, "Reviewed by"))
    return "".join(parts)


#: A claim that cites an entry: its topic, its ID, "for" or "against", and its status.
Citation = tuple[str, str, str, str]


def cited_html(citations: list[Citation]) -> str:
    """
    Say which claims an entry is evidence for, and against, each linked to its row on its topic's page.

    Reads "Evidence for kinetics C1, C3 (retired)", one line for and one against.
    """
    lines = []
    for side in ("for", "against"):
        by_topic: dict[str, list[str]] = {}
        for t, cid, s, status in citations:
            if s == side:
                by_topic.setdefault(t, []).append(
                    f'<a href="topic-{esc(t)}.html#claim-{esc(cid)}">{esc(cid)}</a>'
                    + (" (retired)" if status == "retired" else ""))
        if by_topic:
            lines.append(f'<div class="meta">Evidence {side} ' + "; ".join(
                f"{esc(t)} {', '.join(ids)}" for t, ids in by_topic.items()) + "</div>")
    return "".join(lines)


def entry_page(book: Notebook, entry: dict[str, Any], entries: list[dict[str, Any]],
               fixes: dict[str, list[dict[str, Any]]], banner: str,
               topics: dict[str, list[str]] | None = None,
               cited: dict[str, list[Citation]] | None = None,
               superseded: dict[str, str] | None = None) -> str:
    """
    Write one entry's page.

    ``cited`` maps an entry to the claims that cite it, and ``superseded`` a synthesis to the
    one that superseded it; both are read once by :func:`build`.
    """
    topics = topics if topics is not None else book.topics_of(entries)
    n = entry["number"]
    prev_link = (f'<a href="M-{n - 1:04d}.html">&larr; M-{n - 1:04d}</a>' if n > 1 else "<span></span>")
    next_link = (f'<a href="M-{n + 1:04d}.html">M-{n + 1:04d} &rarr;</a>' if n < len(entries) else "<span></span>")
    parts = [f'<div class="nav">{prev_link}<a href="index.html">Contents</a>{next_link}</div>', banner,
             f'<div class="meta">{esc(entry["id"])} · <span class="kind">{esc(entry["kind"])}</span>'
             f' · written {esc(entry["recorded_at"][:19].replace("T", " "))} UTC by {esc(entry["author"])}'
             + (f' · work done {esc(entry["work_date"])}' if entry.get("work_date") else "")
             + "</div>", f"<h1>{esc(entry['title'])}</h1>"]
    steps = []
    for topic in topics[entry["id"]]:
        line = [e["id"] for e in entries if topic in topics[e["id"]]]
        at = line.index(entry["id"])
        name = esc(topic_title(topic))
        back = (entry_link(line[at - 1], f'&larr; <span class="long">Previous in {name}: </span>{esc(line[at - 1])}')
                if at > 0 else "<span></span>")
        on = (entry_link(line[at + 1], f'<span class="long">Next in {name}: </span>{esc(line[at + 1])} &rarr;')
              if at + 1 < len(line) else "<span></span>")
        steps.append(f'<div class="tnav">{back}{topic_link(topic)}{on}</div>')
    parts[1:1] = steps
    if entry["kind"] == "label":
        lab = entry["labels"]
        parts.append(f'<div class="section"><p>Topic {topic_link(lab["topic"])}'
                     f' {"taken off" if lab["remove"] else "given to"}: ' + ", ".join(
                         entry_link(i) for i in lab["entries"]) + ".</p></div>")
    if entry.get("refs") and entry["kind"] != "correction":
        parts.append('<div class="meta">Builds on ' + ", ".join(
            entry_link(r) for r in entry["refs"]) + "</div>")
    later = [e["id"] for e in entries if entry["id"] in (e.get("refs") or []) and e["kind"] != "correction"]
    if later:
        parts.append('<div class="meta">Built on by ' + ", ".join(
            entry_link(r) for r in later) + "</div>")
    if (cited or {}).get(entry["id"]):
        parts.append(cited_html((cited or {})[entry["id"]]))
    if entry["kind"] == "synthesis":
        parts.append(synthesis_html(entry, (superseded or {}).get(entry["id"])))
    if entry["kind"] == "correction":
        c = entry["corrects"]
        parts.append(f'<div class="section"><p>In {entry_link(c["id"])},'
                     f' {esc(book.sections.get(c["field"], c["field"]).lower())}: <del>{esc(c["was"])}</del>'
                     f' <ins>{esc(c["now"])}</ins>. Reason: {esc(c["why"])}</p></div>')
    for key, heading in book.sections.items():
        if not entry.get(key):
            continue
        text = str(entry[key])
        marks: dict[str, str] = {}
        for fix in fixes.get(entry["id"], []):
            c = fix["corrects"]
            if c["field"] == key and c["was"] in text:
                mark = chr(0xE100 + len(marks))  # one private-use character: no digit or letter to match
                marks[mark] = (f'<del>{esc(c["was"])}</del> <ins>{esc(c["now"])}</ins>'
                               " " + entry_link(fix["id"], f'corrected in {esc(fix["id"])}', ' class="meta"'))
                text = text.replace(c["was"], mark)
        parts.append(f'<div class="section"><h2>{esc(heading)}</h2>{section_html(text, marks)}</div>')
    if entry.get("figures"):
        parts.append("<h2>Figures</h2>" + "".join(figure_html(f, book.root) for f in entry["figures"]))
    if entry.get("code") or entry.get("no_code"):
        rows = "".join(f"<tr><td>{code_cell(c)}</td><td class=\"hash\">{esc(c['commit'])}</td>"
                       f'<td class="hash">{esc(c["path"])}</td></tr>' for c in entry.get("code") or [])
        parts.append("<h2>Code</h2>"
                     + (f'<p>No code: {esc(entry["no_code"])}</p>' if entry.get("no_code") else "")
                     + ('<div class="tw"><table><thead><tr><th>Repository</th><th>Commit</th>'
                        f"<th>Path</th></tr></thead><tbody>{rows}</tbody></table></div>" if rows else ""))
    if entry.get("data"):
        rows = "".join(f'<tr><td class="hash">{esc(d["path"])}</td><td>{d["bytes"]:,}</td>'
                       f'<td class="hash">{esc(d["sha256"])}</td></tr>' for d in entry["data"])
        parts.append('<h2>Data</h2><div class="tw"><table><thead><tr><th>File</th><th>Bytes</th>'
                     f"<th>SHA-256</th></tr></thead><tbody>{rows}</tbody></table></div>")
    parts.append(f'<h2>Seal</h2><div class="hash">This entry: {esc(entry["hash"])}<br>'
                 f'Follows: {esc(entry["prev_hash"])}</div>')
    return page(f"{entry['id']}: {entry['title']}", "".join(parts))


def build(book: Notebook, out: Path, require_data: bool = True) -> Path:
    """
    Build the viewer's pages for a notebook.

    Parameters
    ----------
    book : Notebook
        The notebook.
    out : Path
        The folder to write; created if missing. Its ``figures/`` is replaced
        by a copy of the notebook's.
    require_data : bool
        False when building away from the keeper's machine (as on a hosting
        service), where the raw data files are absent: the pages then say how
        many were not checked instead of saying the notebook does not verify.

    Returns
    -------
    Path
        ``out``.
    """
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if (book.root / "figures").is_dir():
        shutil.copytree(book.root / "figures", out / "figures", dirs_exist_ok=True)
    entries = book.entries()
    problems = book.verify(require_data=require_data)
    unchecked = 0 if require_data else len(book.missing_data())
    banner = integrity(problems, len(book.anchors()), unchecked)
    fixes: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        if e["kind"] == "correction":
            fixes.setdefault(e["corrects"]["id"], []).append(e)
    h = book.header
    topics = book.topics_of(entries)
    known = book.known_topics(entries)
    head = (f'<div class="meta">Lab notebook · Maria</div><h1>{esc(h["project"])}</h1>'
            f'<div class="meta">Kept by {esc(h["owner"])}, {esc(h["lab"])} · started {esc(h["started"][:10])}'
            f' · {len(entries)} entr{"y" if len(entries) == 1 else "ies"}</div>{banner}')
    about = ("<p>Entries are numbered in the order they were written, whatever they are about."
             " A topic shows one line of work on its own.</p>" if known else "")
    index = (head + (f"<h2>Topics</h2>{about}{topics_bar(topics, known, len(entries), None)}" if known else "")
             + f"<h2>Contents</h2>{contents_table(entries, topics)}")
    (out / "index.html").write_text(page(h["project"], index))
    cited: dict[str, list[Citation]] = {}
    superseded: dict[str, str] = {}
    sections: dict[str, str] = {}
    for topic in known:
        read = read_claims(book, topic, entries)
        seals = seal.syntheses(entries, topic)
        superseded.update((older["id"], newer["id"]) for older, newer in itertools.pairwise(seals))
        sections[topic] = claims_section(read, seals)
        for cid, c in (read[0] if read else {}).items():
            for side in ("for", "against"):
                for eid in c[side]:
                    cited.setdefault(eid, []).append((topic, cid, side, c["status"]))
    (out / "chain.html").write_text(page(f"The chain: {h['project']}",
                                         chain_body(entries, book.anchors(),
                                                    integrity(problems, len(book.anchors()), unchecked,
                                                              link=False))))
    for topic in known:
        mine = [e for e in entries if topic in topics[e["id"]]]
        body = (head + f"<h2>{esc(topic_title(topic))}</h2>{topics_bar(topics, known, len(entries), topic)}"
                + sections[topic] + ("<h2>Entries</h2>" if sections[topic] else "")
                + f"<p>{len(mine)} entr{'y' if len(mine) == 1 else 'ies'} on this topic, in the order written."
                " A gap in the numbers is an entry about other work.</p>" + contents_table(mine, topics, topic))
        (out / f"topic-{topic}.html").write_text(page(f"{topic_title(topic)}: {h['project']}", body))
    for e in entries:
        if not ENTRY_ID.fullmatch(str(e["id"])):
            continue  # a hand-written ID the integrity box reports; never a path outside out/
        (out / f"{e['id']}.html").write_text(entry_page(book, e, entries, fixes, banner, topics,
                                                        cited, superseded))
    return out
