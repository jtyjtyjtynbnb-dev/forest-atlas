"""Interactive SVG graphs for Streamlit.

Layout is computed in Python (Sugiyama-style): cycles are collapsed with the SCC
condensation, ``dag_levels`` gives each component a column (sources left), and a few
barycenter sweeps reorder every column to reduce edge crossings. The HTML template
only draws; all text reaches it as JSON and is escaped again in the browser.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from forest_atlas.domain.code_graph import module_of
from forest_atlas.domain.graph import DiGraph, condensation, dag_levels
from forest_atlas.domain.knowledge import PACK_CATEGORY
from forest_atlas.domain.models import catalog_prerequisites

TEMPLATE = Path(__file__).with_name("graph_view.html")
COLUMN_GAP = 270
ROW_GAP = 64
SWEEPS = 3
KIND_COLORS = {"module": "#0F766E", "class": "#2563EB", "function": "#D97706", "async_function": "#9333EA",
               "knowledge": "#0F766E", "business": "#C2410C"}
KIND_LABELS = {"module": "模块", "class": "类", "function": "函数", "async_function": "异步函数",
               "knowledge": "知识点", "business": "业务知识"}
LEVEL_LABELS = {"high": "高风险", "medium": "中风险", "low": "低风险"}
BUSINESS_CATEGORY = PACK_CATEGORY


@dataclass
class GraphData:
    title: str
    nodes: list[dict] = field(default_factory=list)
    edges: list[dict] = field(default_factory=list)
    note: str = ""
    total: int = 0


def _order_key(index: Mapping[str, int]):
    return lambda node: (index.get(node, 0), node)


def layered_layout(ids: Sequence[str], edges: Iterable[tuple[str, str]], sort_key=None,
                   sweeps: int = SWEEPS) -> dict[str, tuple[float, float]]:
    """Return ``{id: (x, y)}``: column = DAG level of the node's SCC, rows ordered by barycenters."""
    graph = DiGraph(ids)
    for source, target in edges:
        if source != target and source in graph and target in graph:
            graph.add_edge(source, target)
    dag = condensation(graph)
    component_level = dag_levels(dag.graph)
    level = {node: component_level[dag.membership[node]] for node in graph.nodes}
    rank = sort_key or (lambda node: node)
    layers: dict[int, list[str]] = {}
    for node in sorted(graph.nodes, key=lambda item: (rank(item), item)):
        layers.setdefault(level[node], []).append(node)
    columns = [layers[key] for key in sorted(layers)]
    position = {node: row for column in columns for row, node in enumerate(column)}

    def sweep(order: range, neighbours) -> None:
        for column_index in order:
            column = columns[column_index]
            scores = {}
            for node in column:
                linked = [position[other] for other in neighbours(node) if level[other] != level[node]]
                scores[node] = sum(linked) / len(linked) if linked else position[node]
            column.sort(key=lambda node: (scores[node], position[node], node))
            for row, node in enumerate(column):
                position[node] = row

    both = lambda node: [*graph.predecessors(node), *graph.successors(node)]
    for index in range(sweeps):
        if index % 2 == 0:
            sweep(range(1, len(columns)), lambda node: graph.predecessors(node) or both(node))
        else:
            sweep(range(len(columns) - 2, -1, -1), lambda node: graph.successors(node) or both(node))
    height = max((len(column) for column in columns), default=0)
    result: dict[str, tuple[float, float]] = {}
    for column_index, column in enumerate(columns):
        offset = (height - len(column)) * ROW_GAP / 2
        for row, node in enumerate(column):
            result[node] = (40 + column_index * COLUMN_GAP, 40 + offset + row * ROW_GAP)
    return result


def _scale(values: Mapping[str, float]) -> dict[str, float]:
    if not values:
        return {}
    low, high = min(values.values()), max(values.values())
    span = high - low
    return {key: (value - low) / span if span else 0.5 for key, value in values.items()}


def _dependency_pairs(view, keys: set[str]) -> list[dict]:
    seen: set[tuple[str, str, str]] = set()
    result = []
    for edge in view.edges:
        if edge.kind == "contains" or edge.source not in keys or edge.target not in keys:
            continue
        kind = "manual" if edge.method == "manual" else edge.kind
        identity = (edge.source, edge.target, kind)
        if identity not in seen:
            seen.add(identity)
            result.append({"source": edge.source, "target": edge.target, "kind": kind})
    return result


def _module_edges(view, modules: set[str]) -> list[dict]:
    owner = module_of(view.nodes)
    weights: dict[tuple[str, str], dict[str, int]] = {}
    for edge in view.edges:
        if edge.kind == "contains":
            continue
        a, b = owner.get(edge.source), owner.get(edge.target)
        if a == b or a not in modules or b not in modules:
            continue
        kinds = weights.setdefault((a, b), {})
        kind = "manual" if edge.method == "manual" else edge.kind
        kinds[kind] = kinds.get(kind, 0) + 1
    order = ("inherits", "call", "manual", "import")
    return [{"source": a, "target": b, "kind": next(k for k in order if k in kinds), "count": sum(kinds.values())}
            for (a, b), kinds in sorted(weights.items())]


def _risk_by_node(view) -> dict[str, object]:
    return {item.node_key: item for item in view.risks}


def _code_node(view, node, importance: float, risks: Mapping, position: tuple[float, float]) -> dict:
    mappings = view.mappings_by_node.get(node.key, ())
    risk = risks.get(node.key)
    knowledge = [{"name": view.points[m.knowledge_id].name, "confidence": round(m.confidence, 2),
                  "business": view.points[m.knowledge_id].category == BUSINESS_CATEGORY}
                 for m in mappings[:6] if m.knowledge_id in view.points]
    return {
        "id": node.key, "label": node.short_name if node.kind != "module" else node.qualified_name or node.path,
        "full": node.name, "kind": node.kind, "kindLabel": KIND_LABELS.get(node.kind, node.kind),
        "color": KIND_COLORS.get(node.kind, "#64748B"), "sub": f"{node.path}:{node.line}",
        "difficulty": view.difficulty.get(node.key, 1.0), "complexity": node.complexity, "loc": node.loc,
        "risk": LEVEL_LABELS.get(risk.level, "") if risk else "", "riskLevel": risk.level if risk else "",
        "knowledge": knowledge, "size": round(importance, 3), "x": position[0], "y": position[1],
    }


def _cap(keys: list[str], scores: Mapping[str, float], limit: int, pinned: Iterable[str] = ()) -> list[str]:
    if len(keys) <= limit:
        return keys
    keep = [key for key in pinned if key in keys]
    ranked = sorted((key for key in keys if key not in keep), key=lambda key: (-scores.get(key, 0.0), key))
    return keep + ranked[: max(0, limit - len(keep))]


def _importance(view, keys: Sequence[str], pairs: Sequence[dict]) -> dict[str, float]:
    degree = {key: 0.0 for key in keys}
    for pair in pairs:
        degree[pair["source"]] = degree.get(pair["source"], 0.0) + 1
        degree[pair["target"]] = degree.get(pair["target"], 0.0) + 1.5
    structural = _scale(degree)
    difficulty = _scale({key: view.difficulty.get(key, 1.0) for key in keys})
    return {key: 0.6 * structural.get(key, 0.5) + 0.4 * difficulty.get(key, 0.5) for key in keys}


def _neighbourhood(view, focus: str, depth: int) -> list[str]:
    adjacent: dict[str, set[str]] = {}
    for edge in view.edges:
        adjacent.setdefault(edge.source, set()).add(edge.target)
        adjacent.setdefault(edge.target, set()).add(edge.source)
    frontier, seen = {focus}, {focus}
    for _ in range(depth):
        frontier = {other for key in frontier for other in adjacent.get(key, ())} - seen
        seen |= frontier
    return sorted(seen)


def code_graph(view, mode: str = "overview", focus: str | None = None, query: str = "", limit: int = 120,
               depth: int = 1) -> GraphData:
    """Build the code map. ``mode``: ``overview`` (modules), ``symbols`` (all definitions) or ``focus``."""
    source_nodes = view.product_nodes
    source_keys = {node.key for node in source_nodes}
    query = query.strip().lower()
    if mode == "focus" and focus in source_keys:
        keys = _neighbourhood(view, focus, depth)
        keys = [key for key in keys if key in source_keys]
        title = f"聚焦：{view.by_key[focus].name}"
    elif mode == "symbols":
        keys = [node.key for node in source_nodes if node.kind != "module"]
        title = "全部符号"
    else:
        mode = "overview"
        keys = [node.key for node in source_nodes if node.kind == "module"]
        title = "模块概览"
    if query:
        keys = [key for key in keys if query in view.by_key[key].name.lower() or query in view.by_key[key].path.lower()]
    total = len(keys)
    member = set(keys)
    pairs = _module_edges(view, member) if mode == "overview" else _dependency_pairs(view, member)
    importance = _importance(view, keys, pairs)
    keys = _cap(keys, importance, limit, [focus] if focus else ())
    member = set(keys)
    pairs = [pair for pair in pairs if pair["source"] in member and pair["target"] in member]
    by_key = view.by_key
    position = layered_layout(keys, ((p["source"], p["target"]) for p in pairs),
                              sort_key=lambda key: (by_key[key].path, by_key[key].line))
    risks = _risk_by_node(view)
    nodes = [_code_node(view, by_key[key], importance.get(key, 0.5), risks, position[key]) for key in keys]
    for item in nodes:
        item["focus"] = item["id"] == focus
    note = f"节点较多，已按重要度显示前 {len(keys)} / {total} 个。可切换「聚焦节点及邻居」或用检索缩小范围。" \
        if total > len(keys) else ""
    if source_nodes and len(source_nodes) < len(view.nodes):
        scope_note = "主图仅展示产品源码；测试、示例和脚本保留在分析结果中，不混入产品结构图。"
        note = f"{note} {scope_note}".strip()
    return GraphData(title, nodes, pairs, note, total)


def knowledge_graph(view, ids: Iterable[str] | None = None, limit: int = 150) -> GraphData:
    """Prerequisite forest: prerequisites on the left, dependents to the right."""
    points = view.points
    keys = sorted(ids if ids is not None else points)
    keys = [key for key in keys if key in points]
    total = len(keys)
    usage = {key: float(len(view.nodes_by_knowledge.get(key, ()))) for key in keys}
    keys = _cap(keys, usage, limit)
    member = set(keys)
    pairs = [{"source": a, "target": b, "kind": "prerequisite"}
             for a, b, _ in catalog_prerequisites(view.catalog) if a in member and b in member]
    position = layered_layout(keys, ((p["source"], p["target"]) for p in pairs),
                              sort_key=lambda key: (points[key].category, points[key].difficulty, key))
    size = _scale({key: usage[key] + points[key].difficulty for key in keys})
    nodes = []
    for key in keys:
        point = points[key]
        business = point.category == BUSINESS_CATEGORY
        examples = [view.by_key[m.node_key].name for m in view.nodes_by_knowledge.get(key, ())[:5]
                    if m.node_key in view.by_key]
        nodes.append({
            "id": key, "label": point.name, "full": point.name, "kind": "business" if business else "knowledge",
            "kindLabel": KIND_LABELS["business" if business else "knowledge"], "sub": point.category,
            "color": KIND_COLORS["business" if business else "knowledge"], "difficulty": point.difficulty,
            "description": point.description, "minutes": point.estimated_minutes,
            "prerequisites": [points[p].name for p in point.prerequisites if p in points],
            "mapped": int(usage[key]), "examples": examples, "size": round(size.get(key, 0.5), 3),
            "x": position[key][0], "y": position[key][1], "knowledge": [],
        })
    note = f"已按关联代码数量显示前 {len(keys)} / {total} 个知识点。" if total > len(keys) else ""
    return GraphData("知识森林", nodes, pairs, note, total)


def render_html(data: GraphData, height: int = 560) -> str:
    """Inline the payload into the template. ``<``/``>``/``&`` are unicode-escaped against script breakout."""
    payload = json.dumps({"title": data.title, "nodes": data.nodes, "edges": data.edges, "note": data.note,
                          "height": height}, ensure_ascii=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    payload = payload.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return TEMPLATE.read_text(encoding="utf-8").replace("__GRAPH_DATA__", payload)


def show(data: GraphData, height: int = 560) -> None:
    """Embed the graph. The template is ours and all project text is escaped, so the iframe is trusted."""
    import streamlit as st

    html = render_html(data, height)
    if hasattr(st, "iframe"):
        st.iframe(html, height=height + 100)
    else:
        import streamlit.components.v1 as components

        components.html(html, height=height + 100, scrolling=False)
