"""Default storage: SQLite (standard library, zero configuration)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path

from forest_atlas.adapters.repository_common import SCHEMA_VERSION, SQLRepositoryBase
from forest_atlas.domain.models import AtlasError

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
  project_id TEXT PRIMARY KEY, root TEXT NOT NULL, name TEXT NOT NULL,
  active_analysis_id TEXT, created_at TEXT NOT NULL,
  FOREIGN KEY(project_id, active_analysis_id) REFERENCES analysis_runs(project_id, analysis_id)
);
CREATE TABLE IF NOT EXISTS analysis_runs (
  analysis_id TEXT NOT NULL, project_id TEXT NOT NULL, status TEXT NOT NULL,
  started_at TEXT NOT NULL, ended_at TEXT, error_code TEXT, progress TEXT,
  parser_version TEXT, rules_version TEXT, config_digest TEXT,
  PRIMARY KEY(project_id, analysis_id),
  FOREIGN KEY(project_id) REFERENCES projects(project_id),
  CHECK(status IN ('running','succeeded','failed','interrupted'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running ON analysis_runs(project_id) WHERE status='running';
CREATE TABLE IF NOT EXISTS snapshots (
  project_id TEXT NOT NULL, analysis_id TEXT NOT NULL PRIMARY KEY,
  payload BLOB NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(project_id, analysis_id),
  FOREIGN KEY(project_id, analysis_id) REFERENCES analysis_runs(project_id, analysis_id)
);
CREATE TABLE IF NOT EXISTS annotations (
  annotation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, node_key TEXT NOT NULL,
  origin_analysis_id TEXT NOT NULL, origin_node_key TEXT NOT NULL, source_fingerprint TEXT NOT NULL,
  markdown TEXT NOT NULL, tags TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL,
  actor TEXT NOT NULL, updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id, origin_analysis_id) REFERENCES snapshots(project_id, analysis_id),
  CHECK(status IN ('current','stale','orphaned','unknown_missing'))
);
CREATE TABLE IF NOT EXISTS mapping_decisions (
  decision_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, node_key TEXT NOT NULL,
  origin_analysis_id TEXT NOT NULL, knowledge_id TEXT NOT NULL, source_fingerprint TEXT NOT NULL,
  decision TEXT NOT NULL, reason TEXT NOT NULL, revision INTEGER NOT NULL,
  actor TEXT NOT NULL, updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id, origin_analysis_id) REFERENCES snapshots(project_id, analysis_id),
  CHECK(decision IN ('confirmed','rejected'))
);
CREATE TABLE IF NOT EXISTS annotation_history (
  history_id TEXT PRIMARY KEY, annotation_id TEXT NOT NULL, old_node_key TEXT NOT NULL,
  new_node_key TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decision_history (
  history_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL, old_node_key TEXT NOT NULL,
  new_node_key TEXT NOT NULL, old_knowledge_id TEXT NOT NULL, new_knowledge_id TEXT NOT NULL,
  actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspaces (
  project_id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(project_id)
);
"""


class SQLiteSession:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def all(self, sql: str, params: Mapping | None = None) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, dict(params or {}))]

    def one(self, sql: str, params: Mapping | None = None) -> dict | None:
        row = self.conn.execute(sql, dict(params or {})).fetchone()
        return dict(row) if row is not None else None

    def run(self, sql: str, params: Mapping | None = None) -> int:
        return self.conn.execute(sql, dict(params or {})).rowcount


def configure(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def migrate_schema(conn: sqlite3.Connection) -> None:
    """v0 → fresh schema; v1 → add workspaces (v1 TEXT payloads stay readable); newer → refuse."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise AtlasError("schema_too_new", "数据库版本高于当前程序，请升级 Forest Atlas。")
    if version < SCHEMA_VERSION:
        conn.executescript(SCHEMA + f"PRAGMA user_version={SCHEMA_VERSION};")


class SQLiteRepository(SQLRepositoryBase):
    """One short-lived connection per operation; writes use ``BEGIN IMMEDIATE`` for serialisation."""

    integrity_errors = (sqlite3.IntegrityError,)

    def __init__(self, path: str | Path):
        super().__init__()
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.label = f"SQLite · {self.path}"
        try:
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                migrate_schema(conn)
        except sqlite3.DatabaseError as exc:
            raise AtlasError("database_unavailable", "无法打开 SQLite 数据库文件。") from exc

    def _connect(self) -> sqlite3.Connection:
        return configure(sqlite3.connect(self.path, timeout=5, isolation_level=None))

    @contextmanager
    def _session(self, write: bool = False) -> Iterator[SQLiteSession]:
        with closing(self._connect()) as conn:
            yield from transaction(conn, write)

    def backup(self, destination: str | Path) -> Path:
        destination = prepare_destination(destination)
        with closing(self._connect()) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)
        return destination

    @staticmethod
    def validate_backup(path: str | Path) -> None:
        try:
            with closing(sqlite3.connect(Path(path))) as conn:
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise AtlasError("invalid_backup", "备份完整性校验失败。")
                if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise AtlasError("invalid_backup", "备份外键校验失败。")
                if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    raise AtlasError("invalid_backup", "备份 schema 版本不受支持。")
        except sqlite3.DatabaseError as exc:
            raise AtlasError("invalid_backup", "备份不是有效的 SQLite 数据库。") from exc


def transaction(conn: sqlite3.Connection, write: bool) -> Iterator[SQLiteSession]:
    if not write:
        yield SQLiteSession(conn)
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield SQLiteSession(conn)
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def prepare_destination(destination: str | Path) -> Path:
    destination = Path(destination).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    return destination
