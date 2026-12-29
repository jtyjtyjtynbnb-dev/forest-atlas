from __future__ import annotations

import subprocess
import sys

import pytest

from forest_atlas.adapters.memory_repository import MemoryRepository
from forest_atlas.adapters.repository_factory import ENV_VAR, describe_url, open_repository
from forest_atlas.adapters.sqlite_repository import SQLiteRepository
from forest_atlas.domain.models import AtlasError


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)


@pytest.mark.parametrize("url", [None, "", "sqlite"])
def test_default_is_sqlite_in_data_dir(tmp_path, url):
    repo = open_repository(url, tmp_path)
    assert isinstance(repo, SQLiteRepository) and repo.path == (tmp_path / "atlas.sqlite3").resolve()


def test_explicit_sqlite_paths(tmp_path):
    target = tmp_path / "中文 目录" / "x.sqlite3"
    assert open_repository(f"sqlite:///{target.as_posix()}", tmp_path).path == target.resolve()
    assert open_repository(f"sqlite:///{target}", tmp_path).path == target.resolve()


def test_memory_and_env_override(tmp_path, monkeypatch):
    assert isinstance(open_repository("memory://", tmp_path), MemoryRepository)
    monkeypatch.setenv(ENV_VAR, "memory://")
    assert isinstance(open_repository(None, tmp_path), MemoryRepository)
    assert isinstance(open_repository("sqlite", tmp_path), SQLiteRepository)


def test_invalid_url(tmp_path):
    with pytest.raises(AtlasError) as exc:
        open_repository("postgres://u:secret@h/db", tmp_path)
    assert exc.value.code == "invalid_database_url" and "secret" not in exc.value.message


def test_describe_url_masks_password():
    assert describe_url("mysql+pymysql://atlas:s3cr3t@127.0.0.1:3306/fa") == "mysql+pymysql://atlas:***@127.0.0.1:3306/fa"
    assert describe_url(None) == "SQLite（默认）"


def test_unreachable_mysql_is_reported_without_password(tmp_path):
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("pymysql")
    with pytest.raises(AtlasError) as exc:
        open_repository("mysql+pymysql://atlas:s3cr3t@127.0.0.1:1/fa?connect_timeout=1", tmp_path)
    assert exc.value.code == "database_unavailable"
    assert "s3cr3t" not in exc.value.message and "127.0.0.1/fa" in exc.value.message


def test_missing_mysql_driver(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "sqlalchemy", None)
    with pytest.raises(AtlasError) as exc:
        open_repository("mysql+pymysql://u:p@h/db", tmp_path)
    assert exc.value.code == "mysql_driver_missing"


def test_factory_and_service_do_not_import_sqlalchemy():
    code = ("import sys, forest_atlas.adapters.repository_factory, forest_atlas.adapters.sqlite_repository;"
            "print('sqlalchemy' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "False"
