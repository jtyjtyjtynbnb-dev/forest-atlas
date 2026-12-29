from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from forest_atlas.domain.code_graph import DEPENDENCY_WEIGHTS, dependency_graph, is_test_path
from forest_atlas.domain.difficulty import complexity_percentiles
from forest_atlas.domain.graph import DiGraph, betweenness_centrality, bfs_distances, pagerank
from forest_atlas.domain.models import Edge, KnowledgePoint, MappingResult, Node

CODE_UNITS = frozenset({"class", "function", "async_function"})
ENTRYPOINT_NAMES = frozenset({"main", "cli", "run"})

DEFAULTS: Mapping = {
    "weights": {
        "blast_radius": 0.28,
        "centrality": 0.14,
        "complexity": 0.20,
        "knowledge_difficulty": 0.14,
        "test_gap": 0.12,
        "doc_gap": 0.05,
        "knowledge_island": 0.07,
    },
    "thresholds": {"high": 0.6, "medium": 0.4, "low": 0.25},
    "blast_decay": 0.5,
    "blast_scale": 5.0,
    "blast_max_depth": 8,
    "complexity_scale": 6.0,
    "betweenness_weight": 0.3,
    "betweenness_sample_above": 500,
    "betweenness_sample": 128,
    "test_hops": 3,
    "island_min_difficulty": 4,
    "report_isolated": True,
    "max_items": 200,
    "edge_weights": dict(DEPENDENCY_WEIGHTS),
}

LABELS: Mapping[str, str] = {
    "blast_radius": "影响半径",
    "centrality": "结构中心性",
    "complexity": "圈复杂度",
    "knowledge_difficulty": "知识难度",
    "test_gap": "测试缺口",
    "doc_gap": "文档缺口",
    "knowledge_island": "冷门高难知识孤岛",
    "isolated": "孤立节点",
}

ADVICE: Mapping[str, str] = {
    "test_gap": "修改前补充回归测试",
    "blast_radius": "先查看变更影响页的下游范围",
    "centrality": "作为核心枢纽应保持接口稳定并经评审再改",
    "complexity": "拆分复杂分支以降低圈复杂度",
    "knowledge_difficulty": "先学习相关高难知识点再动手",
    "knowledge_island": "安排知识分享以免高难知识只有一处可参考",
    "doc_gap": "补充 docstring 或备注说明设计意图",
}
ADVICE_ORDER = tuple(ADVICE)
ISOLATED_ADVICE = "确认它是否为入口或经动态方式调用；若确实无人使用可考虑删除。"


@dataclass(frozen=True)
class RiskFactor:
    code: str
    label: str
    value: float
    score: float
    detail: str


@dataclass(frozen=True)
class RiskItem:
    node_key: str
    name: str
    path: str
    line: int
    level: str
    score: float
    factors: tuple[RiskFactor, ...]
    recommendation: str


def _settings(config: Mapping | None) -> dict:
    merged = {key: dict(value) if isinstance(value, Mapping) else value for key, value in DEFAULTS.items()}
    for key, value in (config or {}).items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def _rank_percentiles(values: Mapping[str, float], reference: Sequence[float]) -> dict[str, float]:
    """Share of reference values strictly below each value. Ties share the lower rank, so a flat
    distribution maps to 0 instead of inflating every tied node."""
    ordered = sorted(round(value, 12) for value in reference)
    if len(ordered) < 2:
        return dict.fromkeys(values, 0.0)
    return {key: min(1.0, bisect_left(ordered, round(value, 12)) / (len(ordered) - 1)) for key, value in values.items()}


def _saturate(value: float, scale: float) -> float:
    return 1.0 - math.exp(-max(0.0, value) / scale) if scale > 0 else float(value > 0)


class RiskAnalyzer:
    """Explainable multi-factor structural risk.

    Every factor is normalised to 0..1; the node score is the weighted sum divided by the sum of all
    configured weights, so it does not depend on which optional factors happen to apply. Test files are
    excluded from scoring and from the production graph used for blast radius and centrality.
    """

    def __init__(self, config: Mapping | None = None) -> None:
        self.settings = _settings(config)
        self.weights = {key: float(value) for key, value in self.settings["weights"].items()}
        thresholds = self.settings["thresholds"]
        self.levels = tuple((name, float(thresholds[name])) for name in ("high", "medium", "low"))

    def analyze(self, nodes: Sequence[Node], edges: Sequence[Edge], mappings: Sequence[MappingResult],
                points: Mapping[str, KnowledgePoint], annotated: Collection[str] = ()) -> tuple[RiskItem, ...]:
        settings = self.settings
        edge_weights = settings["edge_weights"]
        edges = tuple(edges)
        full = dependency_graph(nodes, edges, edge_weights)
        tests = sorted(node.key for node in nodes if is_test_path(node.path))
        test_keys = set(tests)
        production_nodes = [node for node in nodes if node.key not in test_keys]
        production = dependency_graph(production_nodes, edges, edge_weights)
        units = [node for node in production_nodes if node.kind in CODE_UNITS]

        by_node: dict[str, list[MappingResult]] = {}
        for item in mappings:
            if item.knowledge_id in points and item.confidence > 0:
                by_node.setdefault(item.node_key, []).append(item)
        candidates = sorted(
            (node for node in production_nodes
             if node.kind in CODE_UNITS or (node.kind == "module" and node.key in by_node)),
            key=lambda node: node.key,
        )

        centrality = self._centrality(production, units)
        percentiles = complexity_percentiles(production_nodes)
        reached = bfs_distances(full, tests, max_depth=int(settings["test_hops"])) if tests else {}
        islands = self._islands(by_node, points, set(production.nodes))
        annotated = set(annotated)
        isolated = self._isolated(production_nodes, full) if settings["report_isolated"] else set()
        total = sum(self.weights.values()) or 1.0

        items: list[RiskItem] = []
        for node in candidates:
            factors = [
                self._blast(production, node),
                centrality.get(node.key),
                self._complexity(node, percentiles.get(node.key, 0.0)),
                self._knowledge(by_node.get(node.key, ()), points),
                self._test_gap(node, bool(tests), reached),
                self._doc_gap(node, annotated),
                islands.get(node.key),
            ]
            ranked = sorted((factor for factor in factors if factor is not None),
                            key=lambda f: (-self.weights.get(f.code, 0.0) * f.score, f.code))
            score = round(sum(self.weights.get(f.code, 0.0) * f.score for f in ranked) / total, 4)
            if node.key in isolated:
                ranked.insert(0, self._isolation_factor())
            level = next((name for name, threshold in self.levels if score >= threshold), "")
            if level:
                items.append(self._item(node, level, score, ranked, self._recommend(ranked)))
            elif node.key in isolated:
                items.append(self._item(node, "low", max(score, 0.0), ranked, ISOLATED_ADVICE))
        items.sort(key=lambda item: (-item.score, item.name, item.node_key))
        return tuple(items[: int(settings["max_items"])])

    @staticmethod
    def _item(node: Node, level: str, score: float, factors: list[RiskFactor], recommendation: str) -> RiskItem:
        return RiskItem(node.key, node.name, node.path, node.line, level, score, tuple(factors), recommendation)

    def _blast(self, graph: DiGraph, node: Node) -> RiskFactor:
        """Decayed reverse reachability: Σ decay^(d−1) over transitive dependents, saturated to 0..1."""
        distance = bfs_distances(graph, [node.key], reverse=True, max_depth=int(self.settings["blast_max_depth"]))
        distance.pop(node.key, None)
        decay = float(self.settings["blast_decay"])
        value = sum(decay ** (d - 1) for d in distance.values())
        direct = sum(1 for d in distance.values() if d == 1)
        detail = (f"{len(distance)} 个节点直接/间接依赖它（直接 {direct} 个，最远 {max(distance.values())} 跳）"
                  if distance else "没有其他生产代码依赖它")
        return RiskFactor("blast_radius", LABELS["blast_radius"], round(value, 4),
                          round(_saturate(value, float(self.settings["blast_scale"])), 4), detail)

    def _centrality(self, graph: DiGraph, units: Sequence[Node]) -> dict[str, RiskFactor]:
        """PageRank (rank flows to depended-on nodes) as a percentile among code units, blended with the
        betweenness percentile. Betweenness is source-sampled on large graphs."""
        if not len(graph):
            return {}
        rank = pagerank(graph)
        unit_keys = [node.key for node in units]
        rank_pct = _rank_percentiles(rank, [rank[key] for key in unit_keys])
        blend = min(1.0, max(0.0, float(self.settings["betweenness_weight"])))
        between_pct: dict[str, float] = {}
        if blend > 0:
            large = len(graph) > int(self.settings["betweenness_sample_above"])
            between = betweenness_centrality(graph, sample=int(self.settings["betweenness_sample"]) if large else None)
            between_pct = _rank_percentiles(between, [between[key] for key in unit_keys])
        result = {}
        for key in graph.nodes:
            score = (1 - blend) * rank_pct[key] + blend * between_pct.get(key, 0.0)
            detail = f"PageRank 高于 {rank_pct[key]:.0%} 的代码单元"
            if blend > 0:
                detail += f"，介数中心性高于 {between_pct.get(key, 0.0):.0%}"
            result[key] = RiskFactor("centrality", LABELS["centrality"], round(rank[key] * len(graph), 4),
                                     round(score, 4), detail)
        return result

    def _complexity(self, node: Node, percentile: float) -> RiskFactor:
        """Percentile × absolute band 1 − e^(−(c−1)/scale), so trivially simple code never ranks high just
        because the rest of the project is equally simple."""
        band = _saturate(node.complexity - 1, float(self.settings["complexity_scale"]))
        return RiskFactor("complexity", LABELS["complexity"], float(node.complexity), round(percentile * band, 4),
                          f"McCabe 复杂度 {node.complexity}，位于项目第 {percentile:.0%} 分位")

    @staticmethod
    def _knowledge(mappings: Sequence[MappingResult], points: Mapping[str, KnowledgePoint]) -> RiskFactor | None:
        total = sum(item.confidence for item in mappings)
        if not total:
            return None
        mean = sum(item.confidence * points[item.knowledge_id].difficulty for item in mappings) / total
        hardest = max(mappings, key=lambda item: (points[item.knowledge_id].difficulty, item.confidence,
                                                  item.knowledge_id))
        detail = f"涉及 {len(mappings)} 个知识点，置信度加权难度 {mean:.1f}/5（最难：{points[hardest.knowledge_id].name}）"
        return RiskFactor("knowledge_difficulty", LABELS["knowledge_difficulty"], round(mean, 4),
                          round(min(1.0, max(0.0, (mean - 1) / 4)), 4), detail)

    def _test_gap(self, node: Node, has_tests: bool, reached: Mapping[str, int]) -> RiskFactor:
        if not has_tests:
            return RiskFactor("test_gap", LABELS["test_gap"], 0.5, 0.5, "项目未发现测试")
        if node.key in reached:
            return RiskFactor("test_gap", LABELS["test_gap"], float(reached[node.key]), 0.0,
                              f"测试在 {reached[node.key]} 跳内触达")
        return RiskFactor("test_gap", LABELS["test_gap"], -1.0, 1.0,
                          f"{int(self.settings['test_hops'])} 跳内没有测试调用或导入它")

    @staticmethod
    def _doc_gap(node: Node, annotated: set[str]) -> RiskFactor:
        missing = node.key not in annotated and not node.docstring.strip()
        return RiskFactor("doc_gap", LABELS["doc_gap"], float(missing), float(missing),
                          "缺少 docstring 与有效备注" if missing else "已有 docstring 或备注")

    def _islands(self, by_node: Mapping[str, list[MappingResult]], points: Mapping[str, KnowledgePoint],
                 production: set[str]) -> dict[str, RiskFactor]:
        """Knowledge concentration: a hard knowledge point evidenced by exactly one production node means
        the codebase offers no second place to learn it from — a static proxy for a low bus factor."""
        holders: dict[str, list[MappingResult]] = {}
        for key in sorted(by_node):
            if key in production:
                for item in by_node[key]:
                    holders.setdefault(item.knowledge_id, []).append(item)
        minimum = int(self.settings["island_min_difficulty"])
        best: dict[str, tuple[float, KnowledgePoint]] = {}
        for knowledge_id in sorted(holders):
            point = points[knowledge_id]
            if len({item.node_key for item in holders[knowledge_id]}) != 1 or point.difficulty < minimum:
                continue
            item = max(holders[knowledge_id], key=lambda m: m.confidence)
            score = item.confidence * (point.difficulty - 1) / 4
            if item.node_key not in best or score > best[item.node_key][0]:
                best[item.node_key] = (score, point)
        return {
            key: RiskFactor("knowledge_island", LABELS["knowledge_island"], float(point.difficulty),
                            round(min(1.0, score), 4), f"难度 {point.difficulty} 的知识「{point.name}」全项目只在此处出现")
            for key, (score, point) in best.items()
        }

    @staticmethod
    def _isolated(nodes: Sequence[Node], graph: DiGraph) -> set[str]:
        """Code units with no dependency edge on themselves or any nested definition, minus likely
        entrypoints: module-level main/cli/run, dunder methods, decorated (framework-registered)
        definitions, and methods of referenced classes (reachable through dynamic dispatch)."""
        by_key = {node.key: node for node in nodes}
        touched = {key for key in graph.nodes if graph.in_degree(key) or graph.out_degree(key)}
        for key in sorted(touched):
            parent = by_key[key].parent if key in by_key else ""
            while parent in by_key and parent not in touched:
                touched.add(parent)
                parent = by_key[parent].parent
        result = set()
        for node in nodes:
            if node.kind not in CODE_UNITS or node.key in touched or node.decorated:
                continue
            name = node.short_name
            parent = by_key.get(node.parent)
            if name.startswith("__") and name.endswith("__"):
                continue
            if name in ENTRYPOINT_NAMES and (parent is None or parent.kind == "module"):
                continue
            if parent is not None and parent.kind == "class" and parent.key in touched:
                continue
            result.add(node.key)
        return result

    @staticmethod
    def _isolation_factor() -> RiskFactor:
        return RiskFactor("isolated", LABELS["isolated"], 0.0, 1.0,
                          "静态分析未发现任何调用、导入或继承关系；getattr/反射/框架注册/字符串路由等动态调用可能未被识别")

    @staticmethod
    def _recommend(factors: Sequence[RiskFactor]) -> str:
        top = [factor.code for factor in factors if factor.code in ADVICE and factor.score > 0][:2]
        if not top:
            return "修改时关注代码评审。"
        return "，并".join(ADVICE[code] for code in sorted(top, key=ADVICE_ORDER.index)) + "。"
