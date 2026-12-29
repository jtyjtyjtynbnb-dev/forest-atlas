"""Knowledge-base RAG: build the local index and compose citation-backed answers."""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from forest_atlas.application.explain import KIND_LABELS, node_summary
from forest_atlas.domain.embedding import chunk_text
from forest_atlas.domain.knowledge_base import source_label
from forest_atlas.domain.retrieval import Document, Hit, SearchIndex, build_index, snippet

if TYPE_CHECKING:
    from forest_atlas.application.service import AtlasView

KIND_LABELS_FOR_SEARCH = {"knowledge_base": "知识库", "note": "团队备注", "code": "代码", "knowledge": "知识目录"}
MAX_CODE_DOCUMENTS = 800
MAX_KNOWLEDGE_DOCUMENTS = 400
CHUNK_SIZE = 480
CHUNK_OVERLAP = 60
IMPACT_WORDS = ("影响", "改动", "修改", "风险", "安全", "回归", "impact")


@dataclass(frozen=True)
class KnowledgeAnswer:
    question: str
    summary: str
    markdown: str
    hits: tuple[Hit, ...]
    elapsed_ms: float
    index_stats: dict


def knowledge_documents(view: AtlasView, include_code: bool = True, include_notes: bool = True,
                        include_knowledge: bool = True) -> tuple[Document, ...]:
    documents: list[Document] = []
    documents.extend(_entry_documents(view))
    if include_notes:
        documents.extend(_note_documents(view))
    if include_code:
        documents.extend(_code_documents(view))
    if include_knowledge:
        documents.extend(_knowledge_documents(view))
    return tuple(documents)


def knowledge_index(view: AtlasView, include_code: bool = True, include_notes: bool = True,
                    include_knowledge: bool = True) -> SearchIndex:
    return build_index(knowledge_documents(view, include_code, include_notes, include_knowledge))


def _entry_documents(view: AtlasView) -> list[Document]:
    documents: list[Document] = []
    for entry in view.workspace.knowledge_base:
        entry_id = str(entry.get("id", ""))
        title = str(entry.get("title", "")) or "未命名条目"
        source = source_label(str(entry.get("source", "manual")))
        tags = "、".join(entry.get("tags", []))
        for index, chunk in enumerate(chunk_text(str(entry.get("content", "")), CHUNK_SIZE, CHUNK_OVERLAP)):
            documents.append(Document(
                doc_id=f"kb:{entry_id}:{index}", kind="knowledge_base", title=title, text=chunk,
                ref=entry_id, meta=(("来源", source), ("标签", tags)),
            ))
    return documents


def _note_documents(view: AtlasView) -> list[Document]:
    documents: list[Document] = []
    for row in view.annotations:
        node = view.by_key.get(row.get("node_key", ""))
        title = f"团队备注 · {node.name}" if node else "团队备注"
        stale = row.get("applicability") not in (None, "current")
        text = str(row.get("markdown", "")).strip() + ("\n（代码已变化，这条备注需要复核）" if stale else "")
        if not text.strip():
            continue
        documents.append(Document(
            doc_id=f"note:{row.get('annotation_id', '')}", kind="note", title=title, text=text,
            ref=str(row.get("annotation_id", "")), path=node.path if node else "",
            line=node.line if node else 0, meta=(("来源", "团队备注"),),
        ))
    return documents


def _code_documents(view: AtlasView) -> list[Document]:
    risks = {item.node_key: item for item in view.risks}
    ordered = sorted(
        (node for node in view.product_nodes if node.kind != "module"),
        key=lambda node: (0 if node.key in view.mappings_by_node else 1,
                          -risks[node.key].score if node.key in risks else 0.0,
                          -node.complexity, node.path, node.line),
    )[:MAX_CODE_DOCUMENTS]
    documents: list[Document] = []
    for node in ordered:
        knowledge = [view.points[item.knowledge_id].name for item in view.mappings_by_node.get(node.key, ())
                     if item.knowledge_id in view.points]
        risk = risks.get(node.key)
        summary = node.docstring.strip() or f"{KIND_LABELS.get(node.kind, node.kind)}，位于 {node.path}:{node.line}。"
        text = "\n".join(part for part in (
            summary,
            f"路径：{node.path}",
            node.identifiers[:400],
            "涉及知识：" + "、".join(knowledge) if knowledge else "",
            risk.recommendation if risk else "",
        ) if part)
        if not text.strip():
            continue
        documents.append(Document(
            doc_id=f"code:{node.key}", kind="code", title=node.name, text=text, ref=node.key,
            path=node.path, line=node.line,
            meta=(("类型", KIND_LABELS.get(node.kind, node.kind)), ("知识", "、".join(knowledge[:5]))),
        ))
    return documents


def _knowledge_documents(view: AtlasView) -> list[Document]:
    used = {item.knowledge_id for item in view.mappings}
    used |= {str(item.get("id")) for item in view.workspace.knowledge_pack.get("nodes", [])}
    points = [point for key, point in view.points.items() if key in used]
    points.sort(key=lambda point: (point.category, point.difficulty, point.name))
    documents: list[Document] = []
    for point in points[:MAX_KNOWLEDGE_DOCUMENTS]:
        text = "\n".join(part for part in (
            f"分类：{point.category} · 难度：{point.difficulty}",
            point.description,
            "关键词：" + "、".join(point.keywords) if point.keywords else "",
            "前置知识：" + "、".join(view.points[key].name for key in point.prerequisites if key in view.points)
            if point.prerequisites else "",
        ) if part)
        documents.append(Document(
            doc_id=f"knowledge:{point.id}", kind="knowledge", title=point.name, text=text, ref=point.id,
            meta=(("分类", point.category), ("难度", str(point.difficulty))),
        ))
    return documents


def answer_question(view: AtlasView, index: SearchIndex, question: str, top_k: int = 6) -> KnowledgeAnswer:
    question = str(question or "").strip()
    started = time.perf_counter()
    hits = index.search(question, top_k=top_k)
    elapsed = (time.perf_counter() - started) * 1000.0
    if not hits:
        markdown = ("#### 没有检索到相关内容\n\n"
                    "本地知识库与当前代码快照里都没有足够相关的片段。可以：\n\n"
                    "- 换用更具体的代码名、模块名或业务术语；\n"
                    "- 在下方「知识条目」里手动补充一条说明；\n"
                    "- 到「代码图谱」选择具体代码单元生成一份代码解答并加入知识库。")
        return KnowledgeAnswer(question, "没有检索到相关内容。", markdown, (), elapsed, index.stats())
    summary = _summary(view, hits[0], question)
    lines = ["#### 检索式解答", "", f"**问题** {question}", "", "**结论**", "", summary, ""]
    code_hit = next((hit for hit in hits if hit.document.kind == "code"), None)
    if code_hit:
        node = view.by_key.get(code_hit.document.ref)
        if node is not None:
            lines += _code_facts(view, node.key, question)
    lines += ["**依据**", ""]
    for position, hit in enumerate(hits, 1):
        lines += _citation(position, hit, question)
    labels = Counter(KIND_LABELS_FOR_SEARCH.get(document.kind, document.kind) for document in index.documents)
    scanned = "、".join(f"{label} {count}" for label, count in labels.items())
    lines += [
        "**检索说明**", "",
        (
            f"本地混合检索：{index.dim} 维哈希 embedding（余弦相似度）+ BM25 词法排序；"
            f"扫描 {len(index)} 个文档块（{scanned}），用时 {elapsed:.0f} ms。"
            "回答由检索到的原文拼合而成，未调用外部模型；请按引用核对源码。"
        ),
    ]
    return KnowledgeAnswer(question, summary, "\n".join(lines), hits, elapsed, index.stats())


def _summary(view: AtlasView, hit: Hit, question: str) -> str:
    document = hit.document
    if document.kind == "code":
        node = view.by_key.get(document.ref)
        return node_summary(view, node) if node else _hit_text(hit, question, 260)
    if document.kind == "knowledge":
        point = view.points.get(document.ref)
        if point:
            detail = f"它属于「{point.category}」，难度 {point.difficulty} / 5。"
            return f"{point.description or point.name} {detail}".strip()
    if document.kind == "note":
        return "团队备注：" + snippet(document, question, 260)
    return snippet(document, question, 300)


def _hit_text(hit: Hit, question: str, size: int = 220) -> str:
    document = hit.document
    if document.kind == "code":
        lines = [line for line in document.text.splitlines() if line.strip()]
        text = " · ".join(lines[:2])
        return text if len(text) <= size else text[:size - 1] + "…"
    return snippet(document, question, size)


def _code_facts(view: AtlasView, key: str, question: str) -> list[str]:
    node = view.by_key[key]
    lines = ["**相关代码事实**", "",
             f"- 位置：`{node.path}:{node.line}-{node.end_line}` · 阅读难度 {view.difficulty.get(key, 1.0):.1f} / 5"]
    knowledge = [view.points[item.knowledge_id].name for item in view.mappings_by_node.get(key, ())[:4]
                 if item.knowledge_id in view.points]
    if knowledge:
        lines.append("- 涉及知识：" + "、".join(knowledge))
    outgoing = _related(view, key, incoming=False)
    incoming = _related(view, key, incoming=True)
    if outgoing:
        lines.append("- 它依赖：" + "、".join(f"`{view.by_key[item].name}`" for item in outgoing[:5]))
    if incoming:
        lines.append("- 被这些代码依赖：" + "、".join(f"`{view.by_key[item].name}`" for item in incoming[:5]))
    if _has(question, IMPACT_WORDS):
        downstream = _downstream(view, key, depth=2)
        if downstream:
            lines.append("- 反向影响范围（最多 2 层）：" + "、".join(
                f"`{view.by_key[item].name}`（第 {depth} 层）" for depth, item in downstream[:8]))
        risk = next((item for item in view.risks if item.node_key == key), None)
        if risk:
            lines.append(f"- 修改提示：{risk.recommendation}")
    lines.append("")
    return lines


def _related(view: AtlasView, key: str, incoming: bool, limit: int = 10) -> list[str]:
    kinds = {"call", "import", "inherits"}
    result: list[str] = []
    for edge in view.edges:
        if edge.kind not in kinds:
            continue
        candidate = edge.source if incoming and edge.target == key else (
            edge.target if not incoming and edge.source == key else "")
        if candidate and candidate in view.by_key and candidate != key and candidate not in result:
            result.append(candidate)
    return result[:limit]


def _downstream(view: AtlasView, key: str, depth: int = 2) -> list[tuple[int, str]]:
    kinds = {"call", "import", "inherits"}
    seen = {key}
    frontier = {key}
    result: list[tuple[int, str]] = []
    for level in range(1, depth + 1):
        following: set[str] = set()
        for edge in view.edges:
            if edge.kind in kinds and edge.target in frontier and edge.source not in seen:
                following.add(edge.source)
        for item in sorted(following):
            seen.add(item)
            result.append((level, item))
        frontier = following
    return result


def _citation(position: int, hit: Hit, question: str) -> list[str]:
    document = hit.document
    label = KIND_LABELS_FOR_SEARCH.get(document.kind, document.kind)
    where = f" · `{document.path}:{document.line}`" if document.path else ""
    source = " · ".join(value for key, value in document.meta if key in {"来源", "分类", "类型"} and value)
    source = f" · {source}" if source else ""
    lines = [f"{position}. **{label}** `{document.title}` · 相关度 {hit.score:.0%}{where}{source}", ""]
    lines += ["> " + line for line in _hit_text(hit, question).splitlines()]
    tags = " · ".join(value for key, value in document.meta if key == "标签" and value)
    if tags:
        lines.append(f"> *标签：{tags}*")
    lines.append("")
    return lines


def _has(question: str, words: tuple[str, ...]) -> bool:
    lowered = str(question or "").lower()
    return any(word in lowered for word in words)
