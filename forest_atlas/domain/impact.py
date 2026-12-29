from __future__ import annotations

import heapq
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from forest_atlas.domain.code_graph import DEPENDENCY_WEIGHTS, dependency_graph, is_test_path
from forest_atlas.domain.models import AtlasError, MappingResult, Node, Snapshot

DEFAULTS: Mapping = {"decay": 0.7, "min_score": 0.05, "max_depth": 6, "edge_weights": dict(DEPENDENCY_WEIGHTS)}


@dataclass(frozen=True)
class NodeChange:
    kind: str
    node_key: str
    name: str
    path: str
    previous_key: str = ""


@dataclass(frozen=True)
class ImpactedNode:
    node_key: str
    name: str
    path: str
    distance: int
    score: float
    via: str
    is_test: bool


@dataclass(frozen=True)
class KnowledgeReview:
    knowledge_id: str
    node_key: str
    reason: str


@dataclass(frozen=True)
class ChangeImpact:
    baseline: str
    current: str
    scope_changed: bool
    changes: tuple[NodeChange, ...]
    impacted: tuple[ImpactedNode, ...]
    tests: tuple[ImpactedNode, ...]
    reviews: tuple[KnowledgeReview, ...]


class ChangeImpactAnalyzer:
    """Snapshot diff plus decayed impact propagation.

    Impact score of a dependent node = max over dependency paths of Π(edge weight) · decay^(hops−1),
    computed with a max-product best-first search (Dijkstra on −log weights) over reverse edges.
    """

    def __init__(self, config: Mapping | None = None) -> None:
        settings = dict(DEFAULTS)
        settings.update(config or {})
        self.decay = float(settings["decay"])
        self.min_score = float(settings["min_score"])
        self.max_depth = int(settings["max_depth"])
        self.edge_weights = dict(settings["edge_weights"])

    def analyze(self, old: Snapshot, new: Snapshot, old_mappings: Sequence[MappingResult] = (),
                new_mappings: Sequence[MappingResult] = ()) -> ChangeImpact:
        if old.project_id != new.project_id:
            raise AtlasError("project_mismatch", "只能比较同一项目的两个分析版本。")
        changes = self.diff(old.nodes, new.nodes)
        new_by_key, old_by_key = new.by_key, old.by_key
        new_graph = dependency_graph(new.nodes, new.edges, self.edge_weights)
        seeds: dict[str, str] = {}
        for change in changes:
            if change.kind != "deleted" and change.node_key in new_by_key:
                seeds.setdefault(change.node_key, change.name)
        old_graph = dependency_graph(old.nodes, old.edges, self.edge_weights)
        deleted_sources: dict[str, tuple[float, str]] = {}
        for change in changes:
            if change.kind != "deleted" or change.node_key not in old_graph:
                continue
            for dependent in old_graph.predecessors(change.node_key):
                if dependent in new_by_key:
                    weight = old_graph.weight(dependent, change.node_key)
                    if weight > deleted_sources.get(dependent, (0.0, ""))[0]:
                        deleted_sources[dependent] = (weight, change.name)
        changed_keys = {change.node_key for change in changes}
        impacted = self._propagate(new_graph, seeds, deleted_sources, changed_keys, new_by_key)
        tests = tuple(item for item in impacted if item.is_test)
        tests += tuple(
            ImpactedNode(key, new_by_key[key].name, new_by_key[key].path, 0, 1.0, "直接修改", True)
            for key in sorted(seeds) if is_test_path(new_by_key[key].path)
        )
        reviews = self._reviews(changes, old_mappings, new_mappings, old_by_key, new_by_key)
        return ChangeImpact(old.analysis_id, new.analysis_id, old.scope_digest != new.scope_digest,
                            changes, impacted, tests, reviews)

    @staticmethod
    def diff(old_nodes: Sequence[Node], new_nodes: Sequence[Node]) -> tuple[NodeChange, ...]:
        """added / deleted / modified by key; a deleted+added pair with the same kind and AST fingerprint is a move."""
        old_by, new_by = {n.key: n for n in old_nodes}, {n.key: n for n in new_nodes}
        added = sorted(key for key in new_by if key not in old_by)
        deleted = sorted(key for key in old_by if key not in new_by)
        pool: dict[tuple[str, str], list[str]] = {}
        for key in deleted:
            pool.setdefault((old_by[key].kind, old_by[key].fingerprint), []).append(key)
        moved: dict[str, str] = {}
        for key in added:
            candidates = pool.get((new_by[key].kind, new_by[key].fingerprint))
            if candidates:
                moved[key] = candidates.pop(0)
        moved_from = set(moved.values())
        changes: list[NodeChange] = []
        for key in sorted(set(old_by) | set(new_by)):
            if key in moved:
                node = new_by[key]
                changes.append(NodeChange("moved", key, node.name, node.path, moved[key]))
            elif key in new_by and key not in old_by:
                changes.append(NodeChange("added", key, new_by[key].name, new_by[key].path))
            elif key in old_by and key not in new_by:
                if key not in moved_from:
                    changes.append(NodeChange("deleted", key, old_by[key].name, old_by[key].path))
            elif old_by[key].fingerprint != new_by[key].fingerprint:
                changes.append(NodeChange("modified", key, new_by[key].name, new_by[key].path))
        return tuple(changes)

    def _propagate(self, graph, seeds: Mapping[str, str], deleted_sources: Mapping[str, tuple[float, str]],
                   changed: set[str], nodes: Mapping[str, Node]) -> tuple[ImpactedNode, ...]:
        best: dict[str, tuple[float, int, str]] = {}
        heap: list[tuple[float, int, str, str]] = []
        for key, name in seeds.items():
            heapq.heappush(heap, (-1.0, 0, key, name))
        for key, (weight, name) in deleted_sources.items():
            heapq.heappush(heap, (-weight, 1, key, name))
        settled: set[str] = set()
        while heap:
            negative, hops, key, via = heapq.heappop(heap)
            if key in settled:
                continue
            settled.add(key)
            score = -negative
            if hops > 0:
                best[key] = (score, hops, via)
            if hops >= self.max_depth or key not in graph:
                continue
            for dependent in graph.predecessors(key):
                if dependent in settled:
                    continue
                value = score * graph.weight(dependent, key) * (self.decay if hops >= 1 else 1.0)
                if value >= self.min_score:
                    heapq.heappush(heap, (-value, hops + 1, dependent, via))
        result = [
            ImpactedNode(key, nodes[key].name, nodes[key].path, hops, round(score, 4), via, is_test_path(nodes[key].path))
            for key, (score, hops, via) in best.items() if key not in changed and key in nodes
        ]
        return tuple(sorted(result, key=lambda item: (-item.score, item.distance, item.name, item.node_key)))

    @staticmethod
    def _reviews(changes: Sequence[NodeChange], old_mappings: Sequence[MappingResult],
                 new_mappings: Sequence[MappingResult], old_by: Mapping[str, Node],
                 new_by: Mapping[str, Node]) -> tuple[KnowledgeReview, ...]:
        changed = {change.node_key for change in changes} | {change.previous_key for change in changes if change.previous_key}
        old_pairs = {(m.node_key, m.knowledge_id) for m in old_mappings}
        new_pairs = {(m.node_key, m.knowledge_id) for m in new_mappings}
        reviews: dict[tuple[str, str], str] = {}
        for node_key, knowledge_id in sorted(old_pairs | new_pairs):
            if node_key in changed:
                reviews[(knowledge_id, node_key)] = "代码已变更，复核该知识点的讲解与证据"
        for node_key, knowledge_id in sorted(new_pairs - old_pairs):
            if node_key in old_by and node_key not in changed:
                reviews.setdefault((knowledge_id, node_key), "新出现的知识映射，确认是否需要补充讲解")
        for node_key, knowledge_id in sorted(old_pairs - new_pairs):
            if node_key in new_by and node_key not in changed:
                reviews.setdefault((knowledge_id, node_key), "该知识不再匹配，确认讲解材料是否过期")
        return tuple(KnowledgeReview(k, n, reason) for (k, n), reason in sorted(reviews.items()))
