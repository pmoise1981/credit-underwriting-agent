# Memory: short-term (per case) and long-term (per borrower).
#
#   checkpointer (cases.db)     - each case's conversation and its pause point, so a
#                                 case paused for the credit officer survives a restart
#   store        (borrowers.db) - the /memories/ files, one namespace per borrower, so
#                                 a repeat borrower's earlier file comes back
#
# Demo shortcut: SQLite on local disk. Two separate files, because SQLite allows
# one writer per file and both write during a case.
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore


@dataclass
class CaseContext:
    """Run-time context passed with every invoke: which borrower this case is for."""

    applicant_id: str


def _connect(path: Path) -> sqlite3.Connection:
    # check_same_thread=False: the API runs cases on worker threads
    # isolation_level=None: the libraries manage their own transactions
    return sqlite3.connect(path, check_same_thread=False, isolation_level=None)


def open_memory(state_dir: Path):
    """Return (checkpointer, store), creating the SQLite files if needed."""
    state_dir.mkdir(parents=True, exist_ok=True)
    checkpointer = SqliteSaver(_connect(state_dir / "cases.db"))
    store = SqliteStore(_connect(state_dir / "borrowers.db"))
    store.setup()  # creates the store's tables the first time
    return checkpointer, store


def build_backend(store) -> CompositeBackend:
    """Agent filesystem: scratch files live in the case state; /memories/ goes to the store."""
    return CompositeBackend(
        default=StateBackend(),
        routes={
            "/memories/": StoreBackend(
                namespace=lambda rt: ("borrowers", rt.context.applicant_id),  # one drawer per borrower
                store=store,
            ),
        },
    )
