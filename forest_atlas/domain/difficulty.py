from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence

from forest_atlas.domain.models import KnowledgePoint, MappingResult, Node

KNOWLEDGE_WEIGHT = 0.6
STRUCTURE_WEIGHT = 0.4


def complexity_percentiles(nodes: Iterable[Node]) -> dict[str, float]:
    """Empirical CDF of cyclomatic complexity among code units (modules excluded)."""
    units = [node for node in nodes if node.kind != "module"]
    values = sorted(node.complexity for node in units)
    if not values:
        return {}
    return {node.key: bisect_right(values, node.complexity) / len(values) for node in units}


def node_difficulty(node: Node, mappings: Sequence[MappingResult], points: Mapping[str, KnowledgePoint],
                    percentile: float) -> float:
    """1–5 reading difficulty = 0.6 · confidence-weighted knowledge difficulty + 0.4 · complexity band.

    Complexity is only a difficulty signal; it never changes mapping confidence.
    """
    weighted = [(item.confidence, points[item.knowledge_id].difficulty)
                for item in mappings if item.knowledge_id in points and item.confidence > 0]
    total = sum(confidence for confidence, _ in weighted)
    knowledge = sum(confidence * level for confidence, level in weighted) / total if total else 1.0
    structure = 1.0 + 4.0 * min(1.0, max(0.0, percentile))
    return round(max(1.0, min(5.0, KNOWLEDGE_WEIGHT * knowledge + STRUCTURE_WEIGHT * structure)), 2)
