"""
Reviewing claims by being asked, one claim at a time.

``maria review <topic>`` puts every adopted claim that waits for review to the person at the
terminal, and every reviewed claim that newer entries may have changed: the claim, its
strength, role and story fields, and each entry it cites with its title. The person answers,
and the answer is recorded exactly as if they had typed the command themselves:

- **agree**: a review, with an optional note;
- **stronger** or **weaker**: the strength moves one step on the ladder, with the person's
  reason, and the person is then asked about the new version;
- **change**: new wording, with the reason, and the person is then asked about it;
- **retire**: the claim is retired, with the reason;
- **skip** or **quit**.

The same questions can be asked in a chat by an agent following the Maria skill; this module
is the terminal form, for anyone keeping a notebook by hand.

Every answer is recorded against the claim as it was shown: if another writer changes the
claim, or adds an entry on the topic, while the person is answering, nothing is recorded, and
the claim is shown again, with the new evidence, and asked about instead.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maria import claims
from maria.journal import JournalError, Notebook

#: The answers a person can give: the letter they type, or the whole word.
ANSWERS = {"a": "agree", "s": "stronger", "w": "weaker", "c": "change", "r": "retire",
           "k": "skip", "q": "quit"}
ANSWERS.update({word: word for word in set(ANSWERS.values())})
ANSWERS.update({"weaken": "weaker", "strengthen": "stronger"})
PROMPT = "Agree? [a]gree, [s]tronger, [w]eaker, [c]hange, [r]etire, s[k]ip, [q]uit: "


def waiting(book: Notebook, topic: str) -> list[str]:
    """Return the claims to ask about: adopted and not yet reviewed, or reviewed but stale."""
    state = claims.current(book, topic)
    stale = claims.stale(book, topic)
    return [cid for cid, c in state.items()
            if c["status"] == "adopted" and (c["reviewed_by"] is None or cid in stale)]


def describe(book: Notebook, topic: str, cid: str) -> list[str]:
    """Return the lines that show a claim to the person reviewing it."""
    return shown(book, topic, cid)[0]


def shown(book: Notebook, topic: str, cid: str) -> tuple[list[str], claims.Shown]:
    """
    Return the lines that show a claim, and the version they show (``claims.version``).

    Both come from one reading of the notebook, so an answer is checked against exactly what
    the person saw: the claim's words and the newer entries listed beside it.
    """
    state, stale, entries = claims.view(book, topic)
    claim = state[cid]
    titles = {e["id"]: e["title"] for e in entries}
    level = "background fact" if claim["kind"] == "background" else claim["strength"].replace("-", " ")
    lines = [f"{topic} {cid} · {level}" + (f" · role: {claim['role']}" if claim.get("role") else ""),
             f"  {claim['text']}"]
    if claim.get("doubt"):
        lines.append(f"  answers the doubt: {claim['doubt']}")
    if claim.get("wording"):
        lines.append(f"  may be said as: {claim['wording']}")
    if claim["kind"] == "background":
        lines.append(f"  source: {claim['source']}")
    for label, ids in (("for", claim["for"]), ("against", claim["against"])):
        if ids:
            lines.append(f"  {label}:")
            lines += [f"    {eid} {titles.get(eid, '(not in this notebook)')}" for eid in ids]
    newer = stale.get(cid, [])
    if newer:
        lines.append(f"  newer on the topic: {' '.join(newer)}")
    if claim["reviewed_by"]:
        lines.append(f"  last reviewed by {claim['reviewed_by']}; does it still stand?")
    return lines, claims.version(claim, newer)


def _required(ask: Callable[[str], str], prompt: str) -> str:
    """Ask until the person gives a non-empty answer."""
    while True:
        answer = ask(prompt).strip()
        if answer:
            return answer


def _step(strength: str, by: int) -> str | None:
    """Return the strength one step up (by=1) or down (by=-1) the ladder, or None at the end."""
    at = claims.STRENGTHS.index(strength) + by
    return claims.STRENGTHS[at] if 0 <= at < len(claims.STRENGTHS) else None


def session(book: Notebook, topic: str, author: str, ask: Callable[[str], str] | None = None,
            say: Callable[..., Any] | None = None) -> dict[str, int]:
    """
    Ask the person about each claim waiting for review on a topic, and record their answers.

    Parameters
    ----------
    book : Notebook
        The notebook.
    topic : str
        The topic.
    author : str
        The person answering; their name goes on every review, revision and retirement.
    ask, say : callable
        Read one answer, and show one line; the terminal by default, replaced in tests.

    Returns
    -------
    dict[str, int]
        How many claims were ``agreed``, ``revised``, ``retired`` and ``skipped``.
    """
    ask = ask or (lambda prompt: input(prompt))
    say = say or print
    problems = book.verify()
    if problems:
        raise JournalError("the record does not verify, so no review could be recorded: "
                           + "; ".join(problems))
    done = {"agreed": 0, "revised": 0, "retired": 0, "skipped": 0}
    queue = waiting(book, topic)
    drafts = sum(1 for c in claims.current(book, topic).values() if c["status"] == "draft")
    if drafts:
        say(f"{drafts} draft{'' if drafts == 1 else 's'} on {topic} wait{'s' if drafts == 1 else ''}"
            " to be adopted before review.")
    if not queue:
        say(f"nothing to review on {topic}.")
        return done
    say(f"{len(queue)} claim{'' if len(queue) == 1 else 's'} on {topic} to review.")
    def show(cid: str) -> claims.Shown:
        """Show a claim and return the version shown, which every answer is checked against."""
        lines, version = shown(book, topic, cid)
        for line in lines:
            say(line)
        return version

    try:
        for cid in queue:
            say()
            seen = show(cid)
            while True:
                choice = ANSWERS.get(ask(PROMPT).strip().lower())
                try:
                    if choice == "agree":
                        note = ask("Note (optional): ").strip()
                        claims.review(book, topic, cid, author=author, note=note or None, shown=seen)
                        done["agreed"] += 1
                    elif choice in ("stronger", "weaker"):
                        current = claims.current(book, topic)[cid]
                        if current["kind"] == "background":
                            say("  A background fact has no strength; choose change or retire.")
                            continue
                        new = _step(current["strength"], 1 if choice == "stronger" else -1)
                        if new is None:
                            say(f"  It is already the {'strongest' if choice == 'stronger' else 'weakest'}.")
                            continue
                        why = _required(ask, "Why? ")
                        claims.revise(book, topic, cid, author=author, why=why, strength=new,
                                      shown=seen)
                        done["revised"] += 1
                        say("  Revised. Do you agree with it now?")
                        seen = show(cid)
                        continue
                    elif choice == "change":
                        text = _required(ask, "New wording: ")
                        why = _required(ask, "Why? ")
                        claims.revise(book, topic, cid, author=author, why=why, text=text, shown=seen)
                        done["revised"] += 1
                        say("  Revised. Do you agree with it now?")
                        seen = show(cid)
                        continue
                    elif choice == "retire":
                        why = _required(ask, "Why does it no longer stand? ")
                        claims.retire(book, topic, cid, author=author, why=why, shown=seen)
                        done["retired"] += 1
                    elif choice == "skip":
                        done["skipped"] += 1
                    elif choice == "quit":
                        return done
                    else:
                        say("  Type a (agree), s (stronger), w (weaker), c (change), r (retire),"
                            " k (skip) or q (quit).")
                        continue
                except claims.ClaimChanged:
                    now = claims.current(book, topic)[cid]
                    if now["status"] == "retired":
                        say(f"  {cid} was retired while you were answering ({now['retired_why']});"
                            " nothing was recorded for it.")
                        break
                    say("  It changed, or new entries arrived for it, while you were answering,"
                        " so nothing was recorded. Here it is now:")
                    seen = show(cid)
                    continue
                except JournalError as refused:
                    say(f"  refused: {refused}")
                    continue
                break
    except (EOFError, KeyboardInterrupt):
        say()
    return done
