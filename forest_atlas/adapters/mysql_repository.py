"""Optional MySQL storage (``pip install -e ".[mysql]"``). SQLAlchemy is imported only when this backend is used."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from forest_atlas.adapters.repository_common import SQLRepositoryBase
from forest_atlas.domain.models import AtlasError

SCHEMA_FILE = Path(__file__).with_name("mysql_schema.sql")


def schema_statements() -> list[str]:
    lines = [line for line in SCHEMA_FILE.read_text(encoding="utf-8").splitlines() if not line.startswith("--")]
    return [statement.strip() for statement in "\n".join(lines).split(";") if statement.strip()]


class _Session:
    def __init__(self, conn, text):
        self.conn = conn
        self.text = text

    def all(self, sql: str, params: Mapping | None = None) -> list[dict]:
        return [dict(row._mapping) for row in self.conn.execute(self.text(sql), dict(params or {}))]

    def one(self, sql: str, params: Mapping | None = None) -> dict | None:
        row = self.conn.execute(self.text(sql), dict(params or {})).first()
        return dict(row._mapping) if row is not None else None

    def run(self, sql: str, params: Mapping | None = None) -> int:
        return self.conn.execute(self.text(sql), dict(params or {})).rowcount


class MySQLRepository(SQLRepositoryBase):
    """Same statements as SQLite via :class:`SQLRepositoryBase`; row locks with ``FOR UPDATE``."""

    lock_clause = " FOR UPDATE"

    def __init__(self, database_url: str, *, engine=None, init_schema: bool = True):
        super().__init__()
        if not database_url.startswith("mysql+pymysql://"):
            raise AtlasError("invalid_database_url", "MySQL 连接必须使用 mysql+pymysql:// 格式。")
        try:
            from sqlalchemy import create_engine, text
            from sqlalchemy.engine import make_url
            from sqlalchemy.exc import IntegrityError
            if engine is None:
                import pymysql  # noqa: F401
        except ImportError as exc:
            raise AtlasError("mysql_driver_missing",
                             "未安装 MySQL 依赖，请执行 pip install -e \".[mysql]\"，或改用默认 SQLite。") from exc
        url = make_url(database_url)
        self.label = f"MySQL · {url.host or 'localhost'}/{url.database or ''}"
        self._text = text
        self.integrity_errors = (IntegrityError,)
        self.engine = engine or create_engine(database_url, future=True, pool_pre_ping=True,
                                              connect_args={"charset": "utf8mb4"})
        if init_schema:
            self._init()

    def _init(self) -> None:
        try:
            with self.engine.begin() as conn:
                for statement in schema_statements():
                    conn.execute(self._text(statement))
        except Exception as exc:
            raise AtlasError("database_unavailable", f"无法连接或初始化 MySQL（{self.label}），请检查服务和账号。") from exc

    @contextmanager
    def _session(self, write: bool = False) -> Iterator[_Session]:
        if write:
            with self.engine.begin() as conn:
                yield _Session(conn, self._text)
        else:
            with self.engine.connect() as conn:
                yield _Session(conn, self._text)

    def backup(self, destination: str | Path) -> Path:
        raise AtlasError("unsupported_backup", "MySQL 请使用 mysqldump 或数据库管理工具备份。")
