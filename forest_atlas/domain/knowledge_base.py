"""Project knowledge-base entries: curated notes, imported documents and saved answers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from forest_atlas.domain.contracts import AtlasError, digest

SOURCE_LABELS = {
    "manual": "手记",
    "code_answer": "代码解答",
    "qa_answer": "问答沉淀",
    "import": "导入资料",
}
SOURCES = frozenset(SOURCE_LABELS)
MAX_ENTRIES = 500
MAX_TITLE = 160
MAX_CONTENT = 40000
MAX_TAG = 40
MAX_TAGS = 12
FIELDS = ("id", "title", "content", "source", "tags", "node_key", "knowledge_id", "created_at", "updated_at")


@dataclass(frozen=True)
class KnowledgeEntry:
    id: str
    title: str
    content: str
    source: str = "manual"
    tags: tuple[str, ...] = ()
    node_key: str = ""
    knowledge_id: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "source": self.source,
            "tags": list(self.tags),
            "node_key": self.node_key,
            "knowledge_id": self.knowledge_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> KnowledgeEntry:
        values = _normalise(data, index=0)
        values["tags"] = tuple(values["tags"])
        return cls(**values)


def source_label(source: str) -> str:
    return SOURCE_LABELS.get(source, source)


def make_entry(title: str, content: str, source: str = "manual", tags: Iterable[str] = (),
               node_key: str = "", knowledge_id: str = "", now: str = "",
               entry_id: str | None = None) -> dict:
    title = str(title or "").strip()[:MAX_TITLE]
    content = str(content or "").strip()[:MAX_CONTENT]
    if not title:
        raise AtlasError("invalid_knowledge", "知识库条目标题不能为空。")
    if not content:
        raise AtlasError("invalid_knowledge", "知识库条目内容不能为空。")
    if source not in SOURCES:
        raise AtlasError("invalid_knowledge", "知识库条目来源无效。")
    identifier = entry_id or f"kb-{digest([title, content, source, now])[:12]}"
    return {
        "id": identifier,
        "title": title,
        "content": content,
        "source": source,
        "tags": _clean_tags(tags),
        "node_key": str(node_key or ""),
        "knowledge_id": str(knowledge_id or ""),
        "created_at": str(now or ""),
        "updated_at": str(now or ""),
    }


def validate_entries(raw: object) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AtlasError("invalid_workspace", "knowledge_base 必须是条目数组。")
    if len(raw) > MAX_ENTRIES:
        raise AtlasError("invalid_workspace", f"知识库最多保存 {MAX_ENTRIES} 条。")
    entries: list[dict] = []
    identifiers: set[str] = set()
    for index, item in enumerate(raw):
        entry = _normalise(item, index)
        if entry["id"] in identifiers:
            raise AtlasError("invalid_workspace", f"知识库条目 ID 重复：{entry['id']}")
        identifiers.add(entry["id"])
        entries.append(entry)
    return entries


def _normalise(item: object, index: int) -> dict:
    if not isinstance(item, Mapping):
        raise AtlasError("invalid_workspace", f"知识库第 {index + 1} 条不是对象。")
    unknown = set(item) - set(FIELDS)
    if unknown:
        raise AtlasError("invalid_workspace", f"知识库第 {index + 1} 条包含未知字段：{', '.join(sorted(unknown))}")
    position = index + 1
    for key in ("id", "title", "content"):
        if not isinstance(item.get(key), str) or not item[key].strip():
            raise AtlasError("invalid_workspace", f"知识库第 {position} 条缺少 {key}。")
    source = item.get("source", "manual")
    if source not in SOURCES:
        raise AtlasError("invalid_workspace", f"知识库第 {position} 条来源无效。")
    tags = item.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise AtlasError("invalid_workspace", f"知识库第 {position} 条 tags 必须是文本数组。")
    for key in ("node_key", "knowledge_id", "created_at", "updated_at"):
        if not isinstance(item.get(key, ""), str):
            raise AtlasError("invalid_workspace", f"知识库第 {position} 条 {key} 必须是文本。")
    return {
        "id": item["id"].strip(),
        "title": item["title"].strip()[:MAX_TITLE],
        "content": item["content"].strip()[:MAX_CONTENT],
        "source": source,
        "tags": _clean_tags(tags),
        "node_key": item.get("node_key", "").strip(),
        "knowledge_id": item.get("knowledge_id", "").strip(),
        "created_at": item.get("created_at", "").strip(),
        "updated_at": item.get("updated_at", "").strip(),
    }


def _clean_tags(tags: Iterable[str]) -> list[str]:
    cleaned: list[str] = []
    for tag in tags or ():
        text = str(tag).strip()[:MAX_TAG]
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= MAX_TAGS:
            break
    return cleaned
