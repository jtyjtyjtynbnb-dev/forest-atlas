"""Offline, evidence-based explanations of a code unit.

The explanation is assembled from static structure only: docstrings, dependency
edges, knowledge mappings, difficulty and risk factors.  It never executes code and
never calls a model, so every sentence can be traced back to analysis data.
"""

from __future__ import annotations

from forest_atlas.domain.contracts import AtlasError, Node

KIND_LABELS = {"module": "模块", "class": "类", "function": "函数", "async_function": "异步函数"}
LEVEL_LABELS = {"high": "高", "medium": "中", "low": "低"}
SIGNAL_LABELS = {"rule": "规则", "lexical": "词法", "propagated": "传播", "manual": "人工"}
SOURCE_LINE_LIMIT = 40


def node_summary(view, node: Node) -> str:
    doc = _first_paragraph(node.docstring)
    knowledge = [view.points[item.knowledge_id].name for item in view.mappings_by_node.get(node.key, ())[:4]
                 if item.knowledge_id in view.points]
    parts = [f"{KIND_LABELS.get(node.kind, node.kind)} `{node.name}`，位于 `{node.path}:{node.line}`。"]
    if doc:
        parts.append(doc)
    if knowledge:
        parts.append(f"静态映射到 {'、'.join(knowledge)} 等知识。")
    return " ".join(parts)


def explain_node(view, key: str) -> str:
    node = view.by_key.get(key)
    if node is None:
        raise AtlasError("unknown_node", "代码单元不在当前快照中，请重新分析项目。")
    risk = next((item for item in view.risks if item.node_key == key), None)
    lines = [
        f"#### 代码解答 · `{node.name}`",
        "",
        (
            f"**位置** `{node.path}:{node.line}-{node.end_line}` · **类型** {KIND_LABELS.get(node.kind, node.kind)} · "
            f"**圈复杂度** {node.complexity} · **代码行数** {node.loc} · "
            f"**阅读难度** {view.difficulty.get(key, 1.0):.1f} / 5"
        ),
        "",
        "**它负责什么**",
        "",
        _responsibility(view, node),
        "",
        "**依赖关系**",
        "",
        *_dependency_lines(view, key),
        "",
        "**涉及知识**",
        "",
        *_knowledge_lines(view, key),
        "",
        "**修改前注意**",
        "",
        _risk_line(risk),
        "",
    ]
    source = _source_excerpt(view, node)
    if source:
        lines += ["**源码摘录**", "", source, ""]
    lines.append(_disclaimer())
    return "\n".join(lines)


def _responsibility(view, node: Node) -> str:
    paragraph = _first_paragraph(node.docstring)
    if paragraph:
        return paragraph
    if node.kind == "module":
        children = sum(1 for item in view.nodes if item.parent == node.key)
        return f"模块没有 docstring。它对应 `{node.path}`，快照中包含约 {children or '若干'} 个下级代码单元。"
    return "源码没有 docstring。可以结合下方的依赖关系、涉及知识与源码摘录判断它的职责。"


def _dependency_lines(view, key: str) -> list[str]:
    outgoing = _neighbours(view, key, incoming=False)
    incoming = _neighbours(view, key, incoming=True)
    lines = []
    lines.append("- 直接依赖：" + (_names(view, outgoing) if outgoing else "没有解析到项目内依赖"))
    lines.append("- 被这些代码依赖：" + (_names(view, incoming) if incoming else "当前快照中没有直接依赖方"))
    node = view.by_key[key]
    parent = view.by_key.get(node.parent)
    if parent is not None:
        lines.append(f"- 所属定义：`{parent.name}`")
    return lines


def _neighbours(view, key: str, incoming: bool) -> list[str]:
    kinds = {"call", "import", "inherits"}
    result: list[str] = []
    for edge in view.edges:
        if edge.kind not in kinds:
            continue
        if incoming and edge.target == key and edge.source in view.by_key:
            result.append(edge.source)
        elif not incoming and edge.source == key and edge.target in view.by_key:
            result.append(edge.target)
    return list(dict.fromkeys(result))


def _names(view, keys: list[str], limit: int = 6) -> str:
    labels = [f"`{view.by_key[key].name}`" for key in keys[:limit]]
    more = f" 等 {len(keys)} 个" if len(keys) > limit else ""
    return "、".join(labels) + more


def _knowledge_lines(view, key: str) -> list[str]:
    mappings = view.mappings_by_node.get(key, ())
    if not mappings:
        return ["没有达到阈值的知识映射。可以在「映射」页人工确认，或在「业务知识」页补充关键词。"]
    lines = []
    for item in mappings[:5]:
        point = view.points.get(item.knowledge_id)
        if point is None:
            continue
        signals = "、".join(f"{SIGNAL_LABELS.get(signal.kind, signal.kind)} {signal.score:.2f}"
                            for signal in item.signals[:3])
        detail = f"：{point.description}" if point.description else ""
        lines.append(f"- **{point.name}**（{point.category} · 置信度 {item.confidence:.2f}；{signals}）{detail}")
    return lines or ["当前映射引用的知识点已不在知识目录中。"]


def _risk_line(risk) -> str:
    if risk is None:
        return "当前没有进入风险热点。修改前仍建议先看调用方与相关测试。"
    factors = "、".join(f"{factor.label} {factor.score:.2f}" for factor in risk.factors[:3])
    line = f"风险等级 **{LEVEL_LABELS.get(risk.level, risk.level)}**（{risk.score:.2f}）。{risk.recommendation}"
    if factors:
        line += f" 主要因素：{factors}。"
    return line


def _source_excerpt(view, node: Node) -> str:
    source = next((item for item in view.snapshot.files if item.path == node.path), None)
    if source is None:
        return ""
    lines = source.text.splitlines()[node.line - 1:node.end_line]
    if not lines:
        return ""
    shown = lines[:SOURCE_LINE_LIMIT]
    body = "\n".join(shown)
    if len(lines) > SOURCE_LINE_LIMIT:
        body += "\n# …（已截断）"
    return f"```python\n{body}\n```"


def _first_paragraph(text: str) -> str:
    paragraphs = [part.strip() for part in str(text or "").split("\n\n") if part.strip()]
    if not paragraphs:
        return ""
    return paragraphs[0].replace("\n", " ").strip()


def _disclaimer() -> str:
    return "> 本解答由本地静态分析与知识映射生成，不执行源码、不调用外部模型；请结合源码与测试判断。"
