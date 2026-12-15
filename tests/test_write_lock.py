"""
Tests that two writers at once take turns instead of forking the chain.
"""

import multiprocessing
import threading
import time
from pathlib import Path

import pytest

from maria import journal


def _add_one(root: str, n: int, start: float) -> None:
    """Wait for a shared start time, then add one entry (run in its own process)."""
    while time.time() < start:
        pass
    journal.Notebook(Path(root)).add({"title": f"entry from writer {n}"}, author="test", kind="note")


@pytest.fixture
def book(tmp_path: Path) -> journal.Notebook:
    """Create an empty notebook in a temporary folder."""
    return journal.Notebook.create(tmp_path / "nb", owner="Jane Doe", lab="Example Lab",
                                   project="Enzyme kinetics")


@pytest.mark.unit
def test_add_waits_while_another_writer_holds_the_lock(book: journal.Notebook) -> None:
    """An add started while another writer holds the lock writes nothing until the lock is let go."""
    other = journal.Notebook(book.root)
    done = threading.Event()

    def add() -> None:
        other.add({"title": "second writer"}, author="test", kind="note")
        done.set()

    with book._locked():
        writer = threading.Thread(target=add)
        writer.start()
        time.sleep(0.3)
        written_while_held = len(book.entries())
    writer.join(5)
    assert (written_while_held, done.is_set(), len(book.entries())) == (0, True, 1)


@pytest.mark.unit
def test_writer_gives_up_after_waiting_too_long(book: journal.Notebook) -> None:
    """A writer that cannot get the lock in time says so and writes nothing."""
    other = journal.Notebook(book.root)
    with (book._locked(), pytest.raises(journal.JournalError, match="another writer"),
          other._locked(wait_seconds=0.2)):
        pass


@pytest.mark.slow
def test_eight_processes_adding_at_once_keep_one_chain(book: journal.Notebook) -> None:
    """Eight separate processes adding at the same instant leave eight numbered entries that verify."""
    start = time.time() + 1.0
    workers = [multiprocessing.Process(target=_add_one, args=(str(book.root), n, start)) for n in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    assert ([w.exitcode for w in workers], len(book.entries()), book.verify()) == ([0] * 8, 8, [])
