from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from forest_atlas.domain.contracts import AtlasError
from forest_atlas.domain.knowledge_base import validate_entries


@dataclass
class Workspace:
    """Per-project human input: curated edges, mastery, custom knowledge pack, knowledge base and progress."""

    manual_edges: list[dict] = field(default_factory=list)
    disabled_edges: list[str] = field(default_factory=list)
    mastery: dict[str, float] = field(default_factory=dict)
    knowledge_pack: dict = field(default_factory=dict)
    progress: dict[str, str] = field(default_factory=dict)
    knowledge_base: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "manual_edges": [dict(item) for item in self.manual_edges],
            "disabled_edges": list(dict.fromkeys(self.disabled_edges)),
            "mastery": {key: float(value) for key, value in self.mastery.items()},
            "knowledge_pack": {key: [dict(item) for item in self.knowledge_pack.get(key, [])]
                               for key in ("nodes", "rules", "edges") if self.knowledge_pack.get(key)},
            "progress": dict(self.progress),
            "knowledge_base": [dict(item) for item in self.knowledge_base],
        }

    @classmethod
    def from_dict(cls, data: Mapping | None) -> Workspace:
        if not data:
            return cls()
        if not isinstance(data, Mapping):
            raise AtlasError("invalid_workspace", "工作区必须是 JSON 对象。")
        manual = data.get("manual_edges", [])
        disabled = data.get("disabled_edges", [])
        mastery = data.get("mastery", {})
        if not isinstance(manual, list) or any(
            not isinstance(item, Mapping)
            or not all(isinstance(item.get(key), str) and item.get(key) for key in ("source", "target", "kind"))
            or item["kind"] not in {"call", "import"}
            for item in manual
        ):
            raise AtlasError("invalid_workspace", "manual_edges 需要 source/target/kind，kind 仅支持 call/import。")
        if not isinstance(disabled, list) or not all(isinstance(item, str) for item in disabled):
            raise AtlasError("invalid_workspace", "disabled_edges 必须是字符串列表。")
        if not isinstance(mastery, Mapping) or not all(
            isinstance(key, str) and isinstance(value, int | float) and 0 <= value <= 1
            for key, value in mastery.items()
        ):
            raise AtlasError("invalid_workspace", "mastery 必须是知识点到 0~1 熟练度的映射。")
        pack = data.get("knowledge_pack", {}) or {}
        if not isinstance(pack, Mapping) or not set(pack) <= {"nodes", "rules", "edges"} or any(
            not isinstance(pack[key], list) or not all(isinstance(item, Mapping) for item in pack[key]) for key in pack
        ):
            raise AtlasError("invalid_workspace", "knowledge_pack 只能包含 nodes/rules/edges 三个对象数组。")
        progress = data.get("progress", {}) or {}
        if not isinstance(progress, Mapping) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in progress.items()
        ):
            raise AtlasError("invalid_workspace", "progress 必须是学习步骤到完成时间的映射。")
        knowledge_base = validate_entries(data.get("knowledge_base", []))
        return cls(
            manual_edges=[{"source": item["source"], "target": item["target"], "kind": item["kind"],
                           "reason": str(item.get("reason", "人工补充"))} for item in manual],
            disabled_edges=list(dict.fromkeys(disabled)),
            mastery={key: float(value) for key, value in mastery.items()},
            knowledge_pack={key: [dict(item) for item in pack[key]] for key in pack},
            progress=dict(progress),
            knowledge_base=knowledge_base,
        )
