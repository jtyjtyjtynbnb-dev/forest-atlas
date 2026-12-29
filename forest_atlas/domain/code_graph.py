from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from forest_atlas.domain.graph import DiGraph
from forest_atlas.domain.models import Edge, Node, Workspace, edge_id

DEPENDENCY_WEIGHTS: Mapping[str, float] = {"call": 1.0, "inherits": 0.8, "import": 0.5}


def apply_workspace(nodes: Sequence[Node], edges: Iterable[Edge], workspace: Workspace | None) -> tuple[Edge, ...]:
    """Automatic edges minus disabled ones, plus manual edges between known nodes."""
    if workspace is None:
        return tuple(edges)
    disabled = set(workspace.disabled_edges)
    by_key = {node.key: node for node in nodes}
    result = [edge for edge in edges if edge.id not in disabled]
    existing = {edge.id for edge in result}
    for item in workspace.manual_edges:
        source, target, kind = item["source"], item["target"], item["kind"]
        identity = edge_id(source, target, kind)
        if source not in by_key or target not in by_key or source == target:
            continue
        if identity in existing or identity in disabled:
            continue
        node = by_key[source]
        result.append(Edge(source, target, kind, node.path, node.line, context="manual", method="manual",
                           confidence="manual"))
        existing.add(identity)
    return tuple(result)


def dependency_graph(nodes: Sequence[Node], edges: Iterable[Edge],
                     weights: Mapping[str, float] = DEPENDENCY_WEIGHTS) -> DiGraph:
    """Edge ``a → b`` means *a depends on b* (caller → callee, importer → imported, subclass → base).

    ``contains`` edges are structural, not dependencies, and are excluded.
    """
    graph = DiGraph(node.key for node in nodes)
    for edge in edges:
        weight = weights.get(edge.kind)
        if weight is None or edge.source not in graph or edge.target not in graph:
            continue
        graph.add_edge(edge.source, edge.target, weight)
    return graph


def containment(nodes: Sequence[Node]) -> dict[str, list[str]]:
    """Parent key → direct children keys, derived from ``Node.parent``."""
    children: dict[str, list[str]] = {node.key: [] for node in nodes}
    for node in nodes:
        if node.parent and node.parent in children:
            children[node.parent].append(node.key)
    return children


def module_of(nodes: Sequence[Node]) -> dict[str, str]:
    """Node key → key of the module node of the same file."""
    modules = {node.path: node.key for node in nodes if node.kind == "module"}
    return {node.key: modules.get(node.path, node.key) for node in nodes}


def is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return any(part in {"tests", "test"} for part in parts[:-1]) or name.startswith("test_") or name.endswith("_test.py")
