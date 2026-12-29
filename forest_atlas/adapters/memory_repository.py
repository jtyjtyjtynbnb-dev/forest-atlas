"""Non-persistent storage for tests and demos."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from forest_atlas.adapters.repository_common import SQLRepositoryBase
from forest_atlas.adapters.sqlite_repository import (
    SQLiteSession,
    configure,
    migrate_schema,
    prepare_destination,
    transaction,
)


class MemoryRepository(SQLRepositoryBase):
    """One shared in-memory SQLite connection, so semantics are exactly those of the default backend."""

    integrity_errors = (sqlite3.IntegrityError,)

    def __init__(self) -> None:
        super().__init__()
        self.label = "内存（不持久化）"
        self._lock = threading.RLock()
        self._conn = configure(sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False))
        migrate_schema(self._conn)

    @contextmanager
    def _session(self, write: bool = False) -> Iterator[SQLiteSession]:
        with self._lock:
            yield from transaction(self._conn, write)

    def backup(self, destination: str | Path) -> Path:
        """Writes a regular SQLite file that can later be opened with ``sqlite:///<file>``."""
        destination = prepare_destination(destination)
        with self._lock, closing(sqlite3.connect(destination)) as target:
            self._conn.backup(target)
        return destination
