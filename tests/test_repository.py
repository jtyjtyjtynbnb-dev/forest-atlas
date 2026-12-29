from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from forest_atlas.adapters.memory_repository import MemoryRepository
from forest_atlas.adapters.python_parser import PythonParser
from forest_atlas.adapters.repository_common import encode_payload
from forest_atlas.adapters.sqlite_repository import SQLiteRepository
from forest_atlas.domain.models import AtlasError, Snapshot

CATALOG = {"schema_version": 2, "rules_version": "t",
           "nodes": [{"id": "k", "name": "K", "category": "c", "difficulty": 1}], "rules": [], "edges": []}
MYSQL_URL = os.environ.get("FOREST_ATLAS_TEST_DATABASE_URL", "")


def _mysql():
    from forest_atlas.adapters.mysql_repository import MySQLRepository

    repo = MySQLRepository(MYSQL_URL)
    for project in repo.list_projects():
        repo.delete_project(project["project_id"])
    return repo


BACKENDS = [
    pytest.param(lambda tmp: MemoryRepository(), id="memory"),
    pytest.param(lambda tmp: SQLiteRepository(tmp / "atlas.sqlite3"), id="sqlite"),
    pytest.param(lambda tmp: _mysql(), id="mysql",
                 marks=pytest.mark.skipif(not MYSQL_URL, reason="未设置 FOREST_ATLAS_TEST_DATABASE_URL")),
]


@pytest.fixture(params=BACKENDS)
def repo(request, tmp_path):
    return request.param(tmp_path)


def publish(repo, root: Path, project_id: str = "p") -> Snapshot:
    repo.register_project(project_id, str(root), "示例")
    run_id = repo.begin_run(project_id, "v", "t", "d")
    result = PythonParser(root, project_id=project_id).parse()
    snapshot = Snapshot(project_id, analysis_id=run_id, created_at="2026-09-28T00:00:00+00:00",
                        runtime_version="3.12", config={}, catalog=CATALOG, files=result.files, nodes=result.nodes,
                        edges=result.edges, diagnostics=result.diagnostics, evidence=result.evidence, candidates=(),
                        counts=result.counts, coverage=result.coverage, import_environments=result.import_environments)
    repo.publish(snapshot)
    return snapshot


def node(snapshot: Snapshot, name: str):
    return next(item for item in snapshot.nodes if item.qualified_name.endswith(name))


def test_project_lifecycle(repo, sample_project):
    with pytest.raises(AtlasError, match="项目尚未初始化"):
        repo.project("p")
    snapshot = publish(repo, sample_project)
    assert repo.project("p")["active_analysis_id"] == snapshot.analysis_id
    [row] = repo.list_projects()
    assert row["runs"] == 1 and row["last_analyzed_at"] and row["name"] == "示例"
    assert repo.get_snapshot("p").analysis_id == snapshot.analysis_id
    assert repo.get_snapshot("p", snapshot.analysis_id).nodes == snapshot.nodes
    repo.delete_project("p")
    repo.delete_project("p")
    assert repo.list_projects() == []
    with pytest.raises(AtlasError):
        repo.get_snapshot("p")


def test_single_running_analysis_and_recovery(repo, sample_project):
    repo.register_project("p", str(sample_project))
    first = repo.begin_run("p", "v", "t", "d")
    with pytest.raises(AtlasError) as exc:
        repo.begin_run("p", "v", "t", "d")
    assert exc.value.code == "analysis_in_progress"
    assert repo.recover("p") == 1
    assert repo.list_runs("p")[0]["status"] == "interrupted"
    second = repo.begin_run("p", "v", "t", "d")
    repo.fail_run("p", second, "boom")
    statuses = {row["analysis_id"]: (row["status"], row["error_code"]) for row in repo.list_runs("p")}
    assert statuses == {first: ("interrupted", "interrupted"), second: ("failed", "boom")}
    with pytest.raises(AtlasError) as exc:
        repo.get_snapshot("p")
    assert exc.value.code == "no_snapshot"


def test_failed_run_keeps_previous_snapshot(repo, sample_project):
    first = publish(repo, sample_project)
    failed = repo.begin_run("p", "v", "t", "d")
    repo.fail_run("p", failed)
    assert repo.get_snapshot("p").analysis_id == first.analysis_id
    with pytest.raises(AtlasError) as exc:
        repo.publish(first)
    assert exc.value.code == "invalid_run"


def test_annotations_applicability_and_revisions(repo, sample_project):
    first = publish(repo, sample_project)
    run = node(first, "run")
    annotation_id = repo.save_annotation("p", first.analysis_id, run.key, "先看异常处理", tags=["review"])
    [row] = repo.list_annotations("p")
    assert row["applicability"] == "current" and row["tags"] == ["review"] and row["revision"] == 1
    with pytest.raises(AtlasError) as exc:
        repo.save_annotation("p", first.analysis_id, run.key, "覆盖", annotation_id=annotation_id)
    assert exc.value.code == "revision_conflict"
    repo.save_annotation("p", first.analysis_id, run.key, "更新", annotation_id=annotation_id, expected_revision=1)
    assert repo.list_annotations("p")[0]["revision"] == 2
    with pytest.raises(AtlasError):
        repo.save_annotation("p", first.analysis_id, "missing", "x")
    with pytest.raises(AtlasError):
        repo.save_annotation("p", first.analysis_id, run.key, "  ")

    core = sample_project / "pkg" / "core.py"
    core.write_text(core.read_text(encoding="utf-8").replace("return 0", "return -1"), encoding="utf-8")
    second = publish(repo, sample_project)
    assert repo.list_annotations("p", second.analysis_id)[0]["applicability"] == "stale"
    assert repo.list_annotations("p", second.analysis_id, status="current") == []

    repo.delete_annotation("p", annotation_id)
    assert repo.list_annotations("p") == []


def test_orphaned_annotation_and_rebind(repo, sample_project):
    first = publish(repo, sample_project)
    target = node(first, "binary_search")
    annotation_id = repo.save_annotation("p", first.analysis_id, target.key, "二分")
    core = sample_project / "pkg" / "core.py"
    core.write_text(core.read_text(encoding="utf-8").replace("binary_search", "bisect_find"), encoding="utf-8")
    second = publish(repo, sample_project)
    assert repo.list_annotations("p", second.analysis_id)[0]["applicability"] == "orphaned"
    renamed = node(second, "bisect_find")
    repo.rebind_annotation("p", annotation_id, second.analysis_id, renamed.key, 1, "me", "函数改名")
    [row] = repo.list_annotations("p", second.analysis_id)
    assert row["applicability"] == "current" and row["node_key"] == renamed.key


def test_mapping_decisions(repo, sample_project):
    snapshot = publish(repo, sample_project)
    run = node(snapshot, "run")
    decision_id = repo.review_decision("p", snapshot.analysis_id, run.key, "biz-order", "confirmed", "项目知识包")
    [row] = repo.list_mapping_decisions("p")
    assert (row["knowledge_id"], row["decision"], row["applicability"]) == ("biz-order", "confirmed", "current")
    with pytest.raises(AtlasError) as exc:
        repo.review_decision("p", snapshot.analysis_id, run.key, "biz-order", "rejected", "重复")
    assert exc.value.code == "revision_conflict"
    repo.review_decision("p", snapshot.analysis_id, run.key, "biz-order", "rejected", "误判",
                         decision_id=decision_id, expected_revision=1)
    assert repo.list_mapping_decisions("p")[0]["decision"] == "rejected"
    for bad in (("maybe", "x"), ("confirmed", " ")):
        with pytest.raises(AtlasError):
            repo.review_decision("p", snapshot.analysis_id, run.key, "k", *bad)
    repo.delete_mapping_decision("p", decision_id)
    assert repo.list_mapping_decisions("p") == []


def test_workspace_roundtrip(repo, sample_project):
    repo.register_project("p", str(sample_project))
    assert repo.load_workspace("p") == {}
    repo.save_workspace("p", {"mastery": {"k": 0.8}, "progress": {"code:x": "t"}})
    repo.save_workspace("p", {"mastery": {"k": 1.0}})
    assert repo.load_workspace("p") == {"mastery": {"k": 1.0}}
    with pytest.raises(AtlasError):
        repo.save_workspace("missing", {})


def test_export_import_between_backends(repo, sample_project, tmp_path):
    snapshot = publish(repo, sample_project)
    repo.save_annotation("p", snapshot.analysis_id, node(snapshot, "run").key, "备注")
    repo.save_workspace("p", {"mastery": {"k": 1.0}})
    rows = repo.export_rows()
    target = SQLiteRepository(tmp_path / "copy.sqlite3")
    written = target.import_rows(rows)
    assert written == sum(len(items) for items in rows.values())
    assert target.import_rows(rows) == 0
    assert target.import_rows(rows, replace=True) == written
    assert target.get_snapshot("p").analysis_id == snapshot.analysis_id
    assert target.list_annotations("p")[0]["markdown"] == "备注"
    assert target.load_workspace("p") == {"mastery": {"k": 1.0}}
    with pytest.raises(AtlasError):
        target.import_rows({"unknown": []})


def test_backup(repo, sample_project, tmp_path):
    publish(repo, sample_project)
    if repo.label.startswith("MySQL"):
        with pytest.raises(AtlasError, match="mysqldump"):
            repo.backup(tmp_path / "b.sqlite3")
        return
    path = repo.backup(tmp_path / "b.sqlite3")
    SQLiteRepository.validate_backup(path)
    assert SQLiteRepository(path).get_snapshot("p").project_id == "p"


def test_sqlite_label_and_new_schema_refused(tmp_path):
    repo = SQLiteRepository(tmp_path / "a.sqlite3")
    assert repo.label.startswith("SQLite · ")
    with closing(sqlite3.connect(tmp_path / "a.sqlite3")) as conn:
        conn.execute("PRAGMA user_version=99")
    with pytest.raises(AtlasError) as exc:
        SQLiteRepository(tmp_path / "a.sqlite3")
    assert exc.value.code == "schema_too_new"


def test_sqlite_upgrades_v1_database_with_plain_json_payload(tmp_path, sample_project):
    source = SQLiteRepository(tmp_path / "src.sqlite3")
    snapshot = publish(source, sample_project)
    legacy = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(legacy)) as conn:
        conn.executescript(
            "CREATE TABLE projects (project_id TEXT PRIMARY KEY, root TEXT NOT NULL, name TEXT NOT NULL,"
            " active_analysis_id TEXT, created_at TEXT NOT NULL);"
            "CREATE TABLE analysis_runs (analysis_id TEXT NOT NULL, project_id TEXT NOT NULL, status TEXT NOT NULL,"
            " started_at TEXT NOT NULL, ended_at TEXT, error_code TEXT, progress TEXT, parser_version TEXT,"
            " rules_version TEXT, config_digest TEXT, PRIMARY KEY(project_id, analysis_id));"
            "CREATE TABLE snapshots (project_id TEXT NOT NULL, analysis_id TEXT NOT NULL PRIMARY KEY,"
            " payload TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id, analysis_id));"
            "PRAGMA user_version=1;")
        import zlib

        payload = zlib.decompress(encode_payload(snapshot)).decode("utf-8")
        conn.execute("INSERT INTO projects VALUES('p','r','n',?, 't')", (snapshot.analysis_id,))
        conn.execute("INSERT INTO analysis_runs VALUES(?, 'p','succeeded','t','t',NULL,'complete','v','t','d')",
                     (snapshot.analysis_id,))
        conn.execute("INSERT INTO snapshots VALUES('p', ?, ?, 't')", (snapshot.analysis_id, payload))
        conn.commit()
    upgraded = SQLiteRepository(legacy)
    assert upgraded.get_snapshot("p").analysis_id == snapshot.analysis_id
    upgraded.save_workspace("p", {"mastery": {}})
    with closing(sqlite3.connect(legacy)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
