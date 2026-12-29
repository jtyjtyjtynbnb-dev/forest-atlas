from __future__ import annotations

import pytest

from forest_atlas.adapters.migrate import main, migrate
from forest_atlas.adapters.repository_factory import ENV_VAR, open_repository
from forest_atlas.domain.models import AtlasError
from tests.test_repository import node, publish


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)


def test_migrate_default_sqlite_to_another_file(tmp_path, sample_project):
    source = open_repository(None, tmp_path)
    snapshot = publish(source, sample_project)
    source.review_decision("p", snapshot.analysis_id, node(snapshot, "run").key, "k", "confirmed", "ok")
    target_url = f"sqlite:///{(tmp_path / 'copy.sqlite3').as_posix()}"
    written = migrate("sqlite", target_url, tmp_path)
    assert written > 0
    assert migrate("sqlite", target_url, tmp_path) == 0
    target = open_repository(target_url, tmp_path)
    assert target.get_snapshot("p").analysis_id == snapshot.analysis_id
    assert target.list_mapping_decisions("p")[0]["knowledge_id"] == "k"


def test_migrate_rejects_same_backend(tmp_path):
    with pytest.raises(AtlasError):
        migrate("sqlite", "sqlite", tmp_path)


def test_cli(tmp_path, sample_project, capsys):
    publish(open_repository(None, tmp_path), sample_project)
    target = (tmp_path / "out.sqlite3").as_posix()
    assert main(["--data-dir", str(tmp_path), "--to", f"sqlite:///{target}"]) == 0
    assert "复制" in capsys.readouterr().out
    assert main(["--data-dir", str(tmp_path), "--to", "ftp://x"]) == 2
