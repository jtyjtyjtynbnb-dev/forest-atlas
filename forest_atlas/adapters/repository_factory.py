"""Pick a storage backend from a URL: explicit argument > ``FOREST_ATLAS_DATABASE_URL`` > default SQLite."""

from __future__ import annotations

import os
import re
from pathlib import Path

from forest_atlas.domain.models import AtlasError
from forest_atlas.ports import Repository

ENV_VAR = "FOREST_ATLAS_DATABASE_URL"
DEFAULT_FILE = "atlas.sqlite3"


def resolve_url(url: str | None) -> str:
    return (url or os.environ.get(ENV_VAR) or "").strip()


def describe_url(url: str | None) -> str:
    """Human-readable, password-free form of a storage URL."""
    url = (url or "").strip()
    if not url or url == "sqlite":
        return "SQLite（默认）"
    return re.sub(r"(://[^:/@]*):[^@]*@", r"\1:***@", url)


def _sqlite_path(url: str, data_dir: Path) -> Path:
    if url in {"", "sqlite"}:
        return data_dir / DEFAULT_FILE
    path = url.removeprefix("sqlite:///")
    if re.match(r"^/[A-Za-z]:[/\\]", path):
        path = path[1:]
    if not path:
        raise AtlasError("invalid_database_url", "sqlite:/// 后面需要数据库文件路径。")
    return Path(path).expanduser()


def open_repository(url: str | None, data_dir: str | Path) -> Repository:
    """``None``/``""``/``sqlite`` → ``data_dir/atlas.sqlite3``; ``sqlite:///<path>``; ``memory://``;
    ``mysql+pymysql://…`` (lazy import, optional dependency)."""
    url = resolve_url(url)
    data_dir = Path(data_dir)
    if url in {"", "sqlite"} or url.startswith("sqlite:///"):
        from forest_atlas.adapters.sqlite_repository import SQLiteRepository

        return SQLiteRepository(_sqlite_path(url, data_dir))
    if url in {"memory://", "memory"}:
        from forest_atlas.adapters.memory_repository import MemoryRepository

        return MemoryRepository()
    if url.startswith("mysql+pymysql://"):
        from forest_atlas.adapters.mysql_repository import MySQLRepository

        return MySQLRepository(url)
    raise AtlasError("invalid_database_url",
                     f"不支持的存储地址：{describe_url(url)}。可用：sqlite、sqlite:///路径、memory://、mysql+pymysql://…")
