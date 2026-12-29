"""Backend-neutral repository logic: table layout, payload codec, applicability and the shared SQL implementation.

SQLite and MySQL adapters subclass :class:`SQLRepositoryBase` and only supply a session factory, so both run the
exact same statements (named ``:param`` style works for ``sqlite3`` and SQLAlchemy ``text()``). The in-memory
adapter reuses the helper functions to keep identical semantics.
"""

from __future__ import annotations

import json
import uuid
import zlib
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from forest_atlas.domain.models import AtlasError, Snapshot

SCHEMA_VERSION = 2

TABLES = ("projects", "analysis_runs", "snapshots", "annotations", "mapping_decisions",
          "annotation_history", "decision_history", "workspaces")

COLUMNS: dict[str, tuple[str, ...]] = {
    "projects": ("project_id", "root", "name", "active_analysis_id", "created_at"),
    "analysis_runs": ("analysis_id", "project_id", "status", "started_at", "ended_at", "error_code", "progress",
                      "parser_version", "rules_version", "config_digest"),
    "snapshots": ("project_id", "analysis_id", "payload", "created_at"),
    "annotations": ("annotation_id", "project_id", "node_key", "origin_analysis_id", "origin_node_key",
                    "source_fingerprint", "markdown", "tags", "status", "revision", "actor", "updated_at"),
    "mapping_decisions": ("decision_id", "project_id", "node_key", "origin_analysis_id", "knowledge_id",
                          "source_fingerprint", "decision", "reason", "revision", "actor", "updated_at"),
    "annotation_history": ("history_id", "annotation_id", "old_node_key", "new_node_key", "actor", "reason",
                           "created_at"),
    "decision_history": ("history_id", "decision_id", "old_node_key", "new_node_key", "old_knowledge_id",
                         "new_knowledge_id", "actor", "reason", "created_at"),
    "workspaces": ("project_id", "payload", "updated_at", "revision"),
}

PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "projects": ("project_id",),
    "analysis_runs": ("project_id", "analysis_id"),
    "snapshots": ("analysis_id",),
    "annotations": ("annotation_id",),
    "mapping_decisions": ("decision_id",),
    "annotation_history": ("history_id",),
    "decision_history": ("history_id",),
    "workspaces": ("project_id",),
}

PROJECT_FIELDS = ("project_id", "root", "name", "created_at", "active_analysis_id", "last_analyzed_at", "runs")


def now() -> str:
    return datetime.now(UTC).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def encode_payload(snapshot: Snapshot | Mapping) -> bytes:
    """Snapshots are stored as zlib-compressed canonical JSON."""
    data = snapshot.to_dict() if isinstance(snapshot, Snapshot) else dict(snapshot)
    return zlib.compress(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8"), 6)


def decode_payload(value: bytes | bytearray | memoryview | str) -> dict:
    """Read compressed payloads and legacy plain-JSON text (v1 SQLite rows, LONGTEXT MySQL rows)."""
    try:
        if isinstance(value, memoryview | bytearray):
            value = bytes(value)
        if isinstance(value, bytes):
            try:
                value = zlib.decompress(value)
            except zlib.error:
                pass
            value = value.decode("utf-8")
        data = json.loads(value)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise AtlasError("invalid_snapshot", "快照数据无法解码。") from exc
    if not isinstance(data, dict):
        raise AtlasError("invalid_snapshot", "快照数据无法解码。")
    return data


def normalize_payload(value: bytes | bytearray | memoryview | str) -> bytes:
    """Imported payloads are re-encoded so every backend ends up with the compressed form."""
    return encode_payload(decode_payload(value))


def dump_workspace(payload: Mapping) -> str:
    if not isinstance(payload, Mapping):
        raise AtlasError("invalid_workspace", "工作区必须是 JSON 对象。")
    try:
        return json.dumps(dict(payload), ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise AtlasError("invalid_workspace", "工作区包含无法保存为 JSON 的值。") from exc


def load_workspace_payload(value: str | bytes | None) -> dict:
    if value is None:
        return {}
    try:
        data = json.loads(value.decode("utf-8") if isinstance(value, bytes) else value)
    except (ValueError, UnicodeError) as exc:
        raise AtlasError("invalid_workspace", "工作区数据已损坏。") from exc
    return data if isinstance(data, dict) else {}


def dump_tags(tags: Iterable[str] | None) -> str:
    return json.dumps([str(tag) for tag in tags or ()], ensure_ascii=False)


def load_tags(value: str | bytes | None) -> list[str]:
    try:
        data = json.loads(value.decode("utf-8") if isinstance(value, bytes) else value or "[]")
    except (ValueError, UnicodeError):
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def applicability(snapshot: Snapshot, node_key: str, fingerprint: str) -> str:
    """current: same code; stale: code changed; orphaned: node gone in a complete scan; else unknown_missing."""
    node = snapshot.by_key.get(node_key)
    if node is not None:
        return "current" if node.fingerprint == fingerprint else "stale"
    return "orphaned" if snapshot.coverage == "complete" else "unknown_missing"


def with_applicability(rows: Iterable[dict], snapshot: Snapshot, status: str | None, tags: bool = False) -> list[dict]:
    result = []
    for row in rows:
        row = dict(row)
        row["applicability"] = applicability(snapshot, row["node_key"], row["source_fingerprint"])
        if tags:
            row["tags"] = load_tags(row.get("tags"))
        if status is None or row["applicability"] == status:
            result.append(row)
    return result


def require_node(snapshot: Snapshot, node_key: str, code: str, message: str):
    node = snapshot.by_key.get(node_key)
    if node is None:
        raise AtlasError(code, message)
    return node


def check_annotation(markdown: str) -> None:
    if not isinstance(markdown, str) or not markdown.strip():
        raise AtlasError("invalid_annotation", "备注不能为空。")


def check_decision(decision: str, reason: str, knowledge_id: str) -> None:
    """Knowledge ids are validated by the service (built-in catalog + project knowledge pack)."""
    if decision not in {"confirmed", "rejected"} or not isinstance(reason, str) or not reason.strip():
        raise AtlasError("invalid_decision", "映射决策必须是 confirmed/rejected，且理由不能为空。")
    if not isinstance(knowledge_id, str) or not knowledge_id.strip():
        raise AtlasError("invalid_decision", "知识点 ID 不能为空。")


def check_reason(reason: str) -> None:
    if not isinstance(reason, str) or not reason.strip():
        raise AtlasError("invalid_reason", "重绑理由不能为空。")


def order_projects(rows: Iterable[dict]) -> list[dict]:
    """Most recently active first (latest run or creation), ties broken by project id."""
    items = [dict(row) for row in rows]
    items.sort(key=lambda row: row["project_id"])
    items.sort(key=lambda row: max(row.get("created_at") or "", row.get("last_run_at") or ""), reverse=True)
    return [{name: (int(row[name] or 0) if name == "runs" else row.get(name)) for name in PROJECT_FIELDS}
            for row in items]


def normalize_import_row(table: str, row: Mapping) -> dict:
    if table not in COLUMNS:
        raise AtlasError("invalid_import", f"未知数据表：{table}")
    if not isinstance(row, Mapping) or any(row.get(key) in (None, "") for key in PRIMARY_KEYS[table]):
        raise AtlasError("invalid_import", f"{table} 行缺少主键。")
    value = {name: row.get(name) for name in COLUMNS[table]}
    if table == "snapshots":
        value["payload"] = normalize_payload(value["payload"])
    elif table == "workspaces" and not isinstance(value["payload"], str):
        value["payload"] = dump_workspace(value["payload"] or {})
    elif table == "annotations" and isinstance(value["tags"], list | tuple):
        value["tags"] = dump_tags(value["tags"])
    if isinstance(value.get("tags"), bytes):
        value["tags"] = value["tags"].decode("utf-8")
    return value


def check_import_tables(rows: Mapping[str, list]) -> None:
    unknown = set(rows) - set(TABLES)
    if unknown:
        raise AtlasError("invalid_import", f"未知数据表：{', '.join(sorted(unknown))}")


class SnapshotCache:
    """Published snapshots are immutable, so decoded/validated objects are reused across calls."""

    def __init__(self, size: int = 4):
        self._items: OrderedDict[tuple[str, str], Snapshot] = OrderedDict()
        self._size = size

    def get(self, project_id: str, analysis_id: str) -> Snapshot | None:
        key = (project_id, analysis_id)
        item = self._items.get(key)
        if item is not None:
            self._items.move_to_end(key)
        return item

    def put(self, snapshot: Snapshot) -> None:
        self._items[(snapshot.project_id, snapshot.analysis_id)] = snapshot
        while len(self._items) > self._size:
            self._items.popitem(last=False)

    def drop(self, project_id: str | None = None) -> None:
        for key in [key for key in self._items if project_id is None or key[0] == project_id]:
            del self._items[key]


def load_snapshot(project_id: str, analysis_id: str, payload: bytes | str) -> Snapshot:
    snapshot = Snapshot.from_dict(decode_payload(payload))
    if snapshot.project_id != project_id or snapshot.analysis_id != analysis_id:
        raise AtlasError("invalid_snapshot", "快照与所属项目/分析版本不一致。")
    return snapshot


class Session(Protocol):
    def all(self, sql: str, params: Mapping | None = None) -> list[dict]: ...

    def one(self, sql: str, params: Mapping | None = None) -> dict | None: ...

    def run(self, sql: str, params: Mapping | None = None) -> int: ...


def _select(table: str) -> str:
    return f"SELECT {','.join(COLUMNS[table])} FROM {table}"


class SQLRepositoryBase:
    """Repository semantics shared by the SQL backends. Subclasses implement :meth:`_session`."""

    label: str = ""
    lock_clause: str = ""
    integrity_errors: tuple[type[BaseException], ...] = ()

    def __init__(self) -> None:
        self._cache = SnapshotCache()

    def _session(self, write: bool = False) -> AbstractContextManager[Session]:
        raise NotImplementedError

    def register_project(self, project_id: str, root: str, name: str | None = None) -> None:
        with self._session(True) as s:
            if s.one("SELECT project_id FROM projects WHERE project_id=:p", {"p": project_id}) is None:
                s.run("INSERT INTO projects(project_id,root,name,active_analysis_id,created_at) "
                      "VALUES(:p,:root,:name,NULL,:now)",
                      {"p": project_id, "root": root, "name": name or Path(root).name, "now": now()})

    def project(self, project_id: str) -> dict:
        with self._session() as s:
            row = s.one(_select("projects") + " WHERE project_id=:p", {"p": project_id})
        if row is None:
            raise AtlasError("unknown_project", "项目尚未初始化。")
        return row

    def list_projects(self) -> list[dict]:
        with self._session() as s:
            rows = s.all(
                "SELECT p.project_id, p.root, p.name, p.created_at, p.active_analysis_id, "
                "(SELECT MAX(r.ended_at) FROM analysis_runs r WHERE r.project_id=p.project_id "
                "AND r.status='succeeded') AS last_analyzed_at, "
                "(SELECT COUNT(*) FROM analysis_runs r WHERE r.project_id=p.project_id) AS runs, "
                "(SELECT MAX(r.started_at) FROM analysis_runs r WHERE r.project_id=p.project_id) AS last_run_at "
                "FROM projects p")
        return order_projects(rows)

    def delete_project(self, project_id: str) -> None:
        params = {"p": project_id}
        with self._session(True) as s:
            if s.one("SELECT project_id FROM projects WHERE project_id=:p" + self.lock_clause, params) is None:
                return
            s.run("UPDATE projects SET active_analysis_id=NULL WHERE project_id=:p", params)
            s.run("DELETE FROM annotation_history WHERE annotation_id IN "
                  "(SELECT annotation_id FROM annotations WHERE project_id=:p)", params)
            s.run("DELETE FROM decision_history WHERE decision_id IN "
                  "(SELECT decision_id FROM mapping_decisions WHERE project_id=:p)", params)
            for table in ("annotations", "mapping_decisions", "workspaces", "snapshots", "analysis_runs", "projects"):
                s.run(f"DELETE FROM {table} WHERE project_id=:p", params)
        self._cache.drop(project_id)

    def begin_run(self, project_id: str, parser_version: str, rules_version: str, config_digest: str) -> str:
        run_id = new_id()
        try:
            with self._session(True) as s:
                if s.one("SELECT project_id FROM projects WHERE project_id=:p" + self.lock_clause,
                         {"p": project_id}) is None:
                    raise AtlasError("unknown_project", "项目尚未初始化。")
                if s.one("SELECT analysis_id FROM analysis_runs WHERE project_id=:p AND status='running'",
                         {"p": project_id}) is not None:
                    raise AtlasError("analysis_in_progress", "项目正在分析，请稍后重试。")
                s.run("INSERT INTO analysis_runs(analysis_id,project_id,status,started_at,ended_at,error_code,"
                      "progress,parser_version,rules_version,config_digest) VALUES(:a,:p,'running',:now,NULL,NULL,"
                      "'scanning',:parser,:rules,:digest)",
                      {"a": run_id, "p": project_id, "now": now(), "parser": parser_version, "rules": rules_version,
                       "digest": config_digest})
        except self.integrity_errors as exc:
            raise AtlasError("analysis_in_progress", "项目正在分析，请稍后重试。") from exc
        return run_id

    def publish(self, snapshot: Snapshot) -> None:
        snapshot.validate()
        payload = encode_payload(snapshot)
        params = {"p": snapshot.project_id, "a": snapshot.analysis_id}
        try:
            with self._session(True) as s:
                row = s.one("SELECT status FROM analysis_runs WHERE project_id=:p AND analysis_id=:a"
                            + self.lock_clause, params)
                if row is None or row["status"] != "running":
                    raise AtlasError("invalid_run", "分析运行状态不允许发布。")
                s.run("INSERT INTO snapshots(project_id,analysis_id,payload,created_at) VALUES(:p,:a,:payload,:c)",
                      {**params, "payload": payload, "c": snapshot.created_at})
                s.run("UPDATE analysis_runs SET status='succeeded',ended_at=:now,progress='complete' "
                      "WHERE project_id=:p AND analysis_id=:a", {**params, "now": now()})
                s.run("UPDATE projects SET active_analysis_id=:a WHERE project_id=:p", params)
        except self.integrity_errors as exc:
            raise AtlasError("invalid_run", "分析运行状态不允许发布。") from exc
        self._cache.put(snapshot)

    def fail_run(self, project_id: str, analysis_id: str, code: str = "analysis_failed") -> None:
        with self._session(True) as s:
            s.run("UPDATE analysis_runs SET status='failed',ended_at=:now,error_code=:code,progress='failed' "
                  "WHERE project_id=:p AND analysis_id=:a AND status='running'",
                  {"now": now(), "code": code, "p": project_id, "a": analysis_id})

    def recover(self, project_id: str) -> int:
        with self._session(True) as s:
            return s.run("UPDATE analysis_runs SET status='interrupted',ended_at=:now,error_code='interrupted',"
                         "progress='interrupted' WHERE project_id=:p AND status='running'",
                         {"now": now(), "p": project_id})

    def get_snapshot(self, project_id: str, analysis_id: str | None = None) -> Snapshot:
        with self._session() as s:
            if analysis_id is None:
                row = s.one("SELECT active_analysis_id FROM projects WHERE project_id=:p", {"p": project_id})
                analysis_id = row["active_analysis_id"] if row else None
            if not analysis_id:
                raise AtlasError("no_snapshot", "项目还没有成功分析快照。")
            params = {"p": project_id, "a": analysis_id}
            cached = self._cache.get(project_id, analysis_id)
            if cached is not None:
                if s.one("SELECT analysis_id FROM snapshots WHERE project_id=:p AND analysis_id=:a", params):
                    return cached
                self._cache.drop(project_id)
                raise AtlasError("no_snapshot", "项目还没有成功分析快照。")
            row = s.one("SELECT payload FROM snapshots WHERE project_id=:p AND analysis_id=:a", params)
        if row is None:
            raise AtlasError("no_snapshot", "项目还没有成功分析快照。")
        snapshot = load_snapshot(project_id, analysis_id, row["payload"])
        self._cache.put(snapshot)
        return snapshot

    def list_runs(self, project_id: str) -> list[dict]:
        with self._session() as s:
            return s.all(_select("analysis_runs") + " WHERE project_id=:p ORDER BY started_at DESC, analysis_id DESC",
                         {"p": project_id})

    def save_annotation(self, project_id: str, analysis_id: str, node_key: str, markdown: str,
                        actor: str = "local-user", tags: list[str] | None = None,
                        annotation_id: str | None = None, expected_revision: int | None = None) -> str:
        check_annotation(markdown)
        snapshot = self.get_snapshot(project_id, analysis_id)
        node = require_node(snapshot, node_key, "unknown_node", "备注目标不属于所选分析版本。")
        annotation_id = annotation_id or new_id()
        params = {"id": annotation_id, "p": project_id, "node": node_key, "a": snapshot.analysis_id,
                  "fp": node.fingerprint, "md": markdown, "tags": dump_tags(tags), "actor": actor, "now": now()}
        with self._session(True) as s:
            row = s.one("SELECT project_id, revision FROM annotations WHERE annotation_id=:id" + self.lock_clause,
                        params)
            if row is not None and row["project_id"] != project_id:
                raise AtlasError("unknown_annotation", "备注不存在。")
            if row is None and expected_revision is not None:
                raise AtlasError("revision_conflict", "备注已被删除，请重新读取后再保存。")
            if row is not None:
                if expected_revision is None or int(row["revision"]) != expected_revision:
                    raise AtlasError("revision_conflict", "备注已被更新，请重新读取后再保存。")
                s.run("UPDATE annotations SET node_key=:node,origin_analysis_id=:a,origin_node_key=:node,"
                      "source_fingerprint=:fp,markdown=:md,tags=:tags,status='current',revision=revision+1,"
                      "actor=:actor,updated_at=:now WHERE annotation_id=:id AND project_id=:p", params)
            else:
                s.run("INSERT INTO annotations(annotation_id,project_id,node_key,origin_analysis_id,origin_node_key,"
                      "source_fingerprint,markdown,tags,status,revision,actor,updated_at) VALUES(:id,:p,:node,:a,"
                      ":node,:fp,:md,:tags,'current',1,:actor,:now)", params)
        return annotation_id

    def list_annotations(self, project_id: str, analysis_id: str | None = None,
                         status: str | None = None) -> list[dict]:
        snapshot = self.get_snapshot(project_id, analysis_id)
        with self._session() as s:
            rows = s.all(_select("annotations") + " WHERE project_id=:p ORDER BY updated_at DESC, annotation_id",
                         {"p": project_id})
        return with_applicability(rows, snapshot, status, tags=True)

    def delete_annotation(self, project_id: str, annotation_id: str) -> None:
        params = {"p": project_id, "id": annotation_id}
        with self._session(True) as s:
            if s.run("DELETE FROM annotations WHERE annotation_id=:id AND project_id=:p", params):
                s.run("DELETE FROM annotation_history WHERE annotation_id=:id", params)

    def rebind_annotation(self, project_id: str, annotation_id: str, target_analysis_id: str, target_node_key: str,
                          expected_revision: int, actor: str, reason: str) -> None:
        check_reason(reason)
        target = self.get_snapshot(project_id, target_analysis_id)
        node = require_node(target, target_node_key, "unknown_node", "重绑目标不存在或不属于本项目。")
        with self._session(True) as s:
            row = s.one("SELECT node_key, revision FROM annotations WHERE annotation_id=:id AND project_id=:p"
                        + self.lock_clause, {"id": annotation_id, "p": project_id})
            if row is None:
                raise AtlasError("unknown_annotation", "备注不存在。")
            if int(row["revision"]) != expected_revision:
                raise AtlasError("revision_conflict", "备注版本已变化，请重新读取。")
            stamp = now()
            s.run("UPDATE annotations SET node_key=:node,origin_analysis_id=:a,origin_node_key=:node,"
                  "source_fingerprint=:fp,status='current',revision=revision+1,actor=:actor,updated_at=:now "
                  "WHERE annotation_id=:id AND project_id=:p",
                  {"node": target_node_key, "a": target.analysis_id, "fp": node.fingerprint, "actor": actor,
                   "now": stamp, "id": annotation_id, "p": project_id})
            s.run("INSERT INTO annotation_history(history_id,annotation_id,old_node_key,new_node_key,actor,reason,"
                  "created_at) VALUES(:h,:id,:old,:new,:actor,:reason,:now)",
                  {"h": new_id(), "id": annotation_id, "old": row["node_key"], "new": target_node_key,
                   "actor": actor, "reason": reason, "now": stamp})

    def review_decision(self, project_id: str, analysis_id: str, node_key: str, knowledge_id: str,
                        decision: str, reason: str, actor: str = "local-user",
                        decision_id: str | None = None, expected_revision: int | None = None) -> str:
        check_decision(decision, reason, knowledge_id)
        snapshot = self.get_snapshot(project_id, analysis_id)
        node = require_node(snapshot, node_key, "invalid_decision", "节点不属于所选分析版本。")
        decision_id = decision_id or new_id()
        params = {"id": decision_id, "p": project_id, "node": node_key, "a": snapshot.analysis_id,
                  "k": knowledge_id, "fp": node.fingerprint, "d": decision, "reason": reason, "actor": actor,
                  "now": now()}
        with self._session(True) as s:
            row = s.one("SELECT project_id, revision FROM mapping_decisions WHERE decision_id=:id" + self.lock_clause,
                        params)
            if row is not None and row["project_id"] != project_id:
                raise AtlasError("unknown_decision", "映射决策不存在。")
            if row is None and expected_revision is not None:
                raise AtlasError("revision_conflict", "映射决策已被删除，请重新读取。")
            self._check_pair_free(s, params)
            if row is not None:
                if expected_revision is None or int(row["revision"]) != expected_revision:
                    raise AtlasError("revision_conflict", "映射决策已更新，请重新读取。")
                s.run("UPDATE mapping_decisions SET node_key=:node,origin_analysis_id=:a,knowledge_id=:k,"
                      "source_fingerprint=:fp,decision=:d,reason=:reason,revision=revision+1,actor=:actor,"
                      "updated_at=:now WHERE decision_id=:id AND project_id=:p", params)
            else:
                s.run("INSERT INTO mapping_decisions(decision_id,project_id,node_key,origin_analysis_id,knowledge_id,"
                      "source_fingerprint,decision,reason,revision,actor,updated_at) VALUES(:id,:p,:node,:a,:k,:fp,"
                      ":d,:reason,1,:actor,:now)", params)
        return decision_id

    def _check_pair_free(self, s: Session, params: Mapping) -> None:
        """One decision per (node, knowledge) pair; a second writer must re-read instead of duplicating."""
        other = s.one("SELECT decision_id FROM mapping_decisions WHERE project_id=:p AND node_key=:node "
                      "AND knowledge_id=:k AND decision_id<>:id", params)
        if other is not None:
            raise AtlasError("revision_conflict", "该映射已有人工决策，请重新读取后再保存。")

    def list_mapping_decisions(self, project_id: str, analysis_id: str | None = None,
                               status: str | None = None) -> list[dict]:
        snapshot = self.get_snapshot(project_id, analysis_id)
        with self._session() as s:
            rows = s.all(_select("mapping_decisions") + " WHERE project_id=:p ORDER BY updated_at DESC, decision_id",
                         {"p": project_id})
        return with_applicability(rows, snapshot, status)

    def delete_mapping_decision(self, project_id: str, decision_id: str) -> None:
        params = {"p": project_id, "id": decision_id}
        with self._session(True) as s:
            if s.run("DELETE FROM mapping_decisions WHERE decision_id=:id AND project_id=:p", params):
                s.run("DELETE FROM decision_history WHERE decision_id=:id", params)

    def rebind_mapping_decision(self, project_id: str, decision_id: str, target_analysis_id: str,
                                target_node_key: str, target_knowledge_id: str, expected_revision: int,
                                actor: str, reason: str) -> None:
        check_reason(reason)
        if not isinstance(target_knowledge_id, str) or not target_knowledge_id.strip():
            raise AtlasError("unknown_target", "重绑目标知识 ID 不能为空。")
        target = self.get_snapshot(project_id, target_analysis_id)
        node = require_node(target, target_node_key, "unknown_target", "重绑目标节点不存在。")
        params = {"id": decision_id, "p": project_id, "node": target_node_key, "a": target.analysis_id,
                  "k": target_knowledge_id, "fp": node.fingerprint, "actor": actor, "now": now()}
        with self._session(True) as s:
            row = s.one("SELECT node_key, knowledge_id, revision FROM mapping_decisions WHERE decision_id=:id "
                        "AND project_id=:p" + self.lock_clause, params)
            if row is None:
                raise AtlasError("unknown_decision", "映射决策不存在。")
            if int(row["revision"]) != expected_revision:
                raise AtlasError("revision_conflict", "映射决策版本已变化，请重新读取。")
            self._check_pair_free(s, params)
            s.run("UPDATE mapping_decisions SET node_key=:node,origin_analysis_id=:a,knowledge_id=:k,"
                  "source_fingerprint=:fp,revision=revision+1,actor=:actor,updated_at=:now "
                  "WHERE decision_id=:id AND project_id=:p", params)
            s.run("INSERT INTO decision_history(history_id,decision_id,old_node_key,new_node_key,old_knowledge_id,"
                  "new_knowledge_id,actor,reason,created_at) VALUES(:h,:id,:old_node,:node,:old_k,:k,:actor,"
                  ":reason,:now)",
                  {**params, "h": new_id(), "old_node": row["node_key"], "old_k": row["knowledge_id"],
                   "reason": reason})

    def load_workspace(self, project_id: str) -> dict:
        with self._session() as s:
            row = s.one("SELECT payload FROM workspaces WHERE project_id=:p", {"p": project_id})
        return load_workspace_payload(row["payload"]) if row else {}

    def save_workspace(self, project_id: str, payload: dict) -> None:
        params = {"p": project_id, "payload": dump_workspace(payload), "now": now()}
        with self._session(True) as s:
            if s.one("SELECT project_id FROM projects WHERE project_id=:p" + self.lock_clause, params) is None:
                raise AtlasError("unknown_project", "项目尚未初始化。")
            if s.one("SELECT revision FROM workspaces WHERE project_id=:p" + self.lock_clause, params) is None:
                s.run("INSERT INTO workspaces(project_id,payload,updated_at,revision) VALUES(:p,:payload,:now,1)",
                      params)
            else:
                s.run("UPDATE workspaces SET payload=:payload,updated_at=:now,revision=revision+1 "
                      "WHERE project_id=:p", params)

    def export_rows(self) -> dict[str, list[dict]]:
        with self._session() as s:
            return {table: s.all(_select(table) + " ORDER BY " + ",".join(PRIMARY_KEYS[table])) for table in TABLES}

    def import_rows(self, rows: dict[str, list[dict]], replace: bool = False) -> int:
        """Copy rows in FK order. ``replace`` overwrites rows with the same key, otherwise they are kept."""
        check_import_tables(rows)
        written = 0
        active: dict[str, str | None] = {}
        try:
            with self._session(True) as s:
                for table in TABLES:
                    for raw in rows.get(table, ()):
                        row = normalize_import_row(table, raw)
                        keys = PRIMARY_KEYS[table]
                        where = " AND ".join(f"{key}=:{key}" for key in keys)
                        exists = s.one(f"SELECT {keys[0]} FROM {table} WHERE {where}", row) is not None
                        if table == "projects":
                            if not exists or replace:
                                active[row["project_id"]] = row["active_analysis_id"]
                            row = {**row, "active_analysis_id": None}
                        if exists and not replace:
                            continue
                        if exists:
                            fields = [name for name in COLUMNS[table] if name not in keys
                                      and not (table == "projects" and name == "active_analysis_id")]
                            s.run(f"UPDATE {table} SET {','.join(f'{n}=:{n}' for n in fields)} WHERE {where}", row)
                        else:
                            s.run(f"INSERT INTO {table}({','.join(COLUMNS[table])}) "
                                  f"VALUES({','.join(':' + n for n in COLUMNS[table])})", row)
                        written += 1
                for project_id, analysis_id in active.items():
                    if analysis_id and s.one("SELECT analysis_id FROM snapshots WHERE project_id=:p AND analysis_id=:a",
                                             {"p": project_id, "a": analysis_id}):
                        s.run("UPDATE projects SET active_analysis_id=:a WHERE project_id=:p",
                              {"p": project_id, "a": analysis_id})
        except self.integrity_errors as exc:
            raise AtlasError("invalid_import", "导入数据违反约束（缺少关联的项目/分析/快照）。") from exc
        self._cache.drop()
        return written
