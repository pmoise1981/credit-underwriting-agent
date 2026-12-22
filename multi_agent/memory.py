# Memory: short-term (per case) and long-term (per borrower).
#
#   checkpointer (cases.db)     - each case's conversation and its pause point, so a
#                                 case paused for the credit officer survives a restart
#   store        (borrowers.db) - the /memories/ files, one namespace per borrower, so
#                                 a repeat borrower's earlier file comes back
#
# On AWS (CASES_TABLE set) both are DynamoDB tables. Locally: SQLite on disk. Two separate files, because SQLite allows
# one writer per file and both write during a case.
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore

from . import settings


@dataclass
class CaseContext:
    """Run-time context passed with every invoke: which borrower this case is for."""

    applicant_id: str


def _connect(path: Path) -> sqlite3.Connection:
    # check_same_thread=False: the API runs cases on worker threads
    # isolation_level=None: the libraries manage their own transactions
    return sqlite3.connect(path, check_same_thread=False, isolation_level=None)


def _open_dynamodb():
    # Terraform creates the tables; imported here so local runs never need AWS
    import boto3
    from langgraph_checkpoint_aws import DynamoDBSaver, DynamoDBStore

    session = boto3.Session()
    checkpointer = DynamoDBSaver(
        settings.CASES_TABLE,
        session=session,
        s3_offload_config={"bucket_name": settings.CASES_BUCKET},
        consistent_read=True,  # an officer's answer must see the pause that was just saved
    )
    return checkpointer, DynamoDBStore(settings.BORROWERS_TABLE, boto3_session=session)


def open_memory(state_dir: Path):
    """Return (checkpointer, store): DynamoDB if configured, else SQLite files in state_dir."""
    if settings.CASES_TABLE:
        return _open_dynamodb()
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
