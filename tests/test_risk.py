from __future__ import annotations

from forest_atlas.domain.models import Edge, KnowledgePoint, MappingResult, Node, node_key
from forest_atlas.domain.risk import RiskAnalyzer


def make_node(name: str, path: str = "pkg/core.py", kind: str = "function", complexity: int = 1,
              docstring: str = "", parent: str = "", decorated: bool = False) -> Node:
    return Node(node_key("p", path, kind, name), path, kind, name, 1, 10, name, docstring, complexity - 1,
                decorated, complexity, 10, name, parent)


def call(a: Node, b: Node) -> Edge:
    return Edge(a.key, b.key, "call", a.path, 1)


def test_hub_outranks_leaf_and_levels_follow_thresholds():
    hub = make_node("hub", complexity=15)
    callers = [make_node(f"c{i}") for i in range(8)]
    leaf = make_node("leaf")
    edges = [call(c, hub) for c in callers] + [call(callers[0], leaf)]
    risks = {item.name: item for item in RiskAnalyzer().analyze([hub, leaf, *callers], edges, [], {})}
    assert risks["hub"].score > risks.get("leaf", risks["hub"]).score or "leaf" not in risks
    assert risks["hub"].level in {"high", "medium"}
    factors = {factor.code: factor for factor in risks["hub"].factors}
    assert factors["blast_radius"].score > 0.7 and "8 个节点" in factors["blast_radius"].detail
    assert "回归测试" in risks["hub"].recommendation or "下游" in risks["hub"].recommendation


def test_test_gap_depends_on_test_reachability():
    covered = make_node("covered", complexity=12)
    uncovered = make_node("uncovered", complexity=12)
    test = make_node("test_covered", path="tests/test_core.py")
    analyzer = RiskAnalyzer({"thresholds": {"high": 0.9, "medium": 0.8, "low": 0.0}})
    items = {item.name: item for item in analyzer.analyze([covered, uncovered, test], [call(test, covered)], [], {})}
    gap = {name: next(f for f in item.factors if f.code == "test_gap").score for name, item in items.items()}
    assert gap == {"covered": 0.0, "uncovered": 1.0}
    no_tests = analyzer.analyze([covered], [], [], {})
    assert next(f for f in no_tests[0].factors if f.code == "test_gap").detail == "项目未发现测试"


def test_doc_gap_respects_annotations_and_knowledge_island():
    node = make_node("pay", complexity=6)
    point = KnowledgePoint("dp", "动态规划", "算法", 5)
    mapping = MappingResult(node.key, "dp", 0.9)
    analyzer = RiskAnalyzer({"thresholds": {"low": 0.0}})
    plain = analyzer.analyze([node], [], [mapping], {"dp": point})[0]
    documented = analyzer.analyze([node], [], [mapping], {"dp": point}, annotated={node.key})[0]
    factor = {f.code: f for f in plain.factors}
    assert factor["doc_gap"].score == 1.0 and factor["knowledge_island"].score > 0.8
    assert next(f for f in documented.factors if f.code == "doc_gap").score == 0.0
    assert documented.score < plain.score


def test_isolation_skips_entrypoints_dunders_and_decorated():
    lonely = make_node("lonely")
    main = make_node("main")
    route = make_node("route", decorated=True)
    cls = make_node("Box", kind="class")
    dunder = make_node("Box.__init__", parent=cls.key)
    user = make_node("user")
    items = RiskAnalyzer().analyze([lonely, main, route, cls, dunder, user], [call(user, cls)], [], {})
    isolated = {item.name for item in items if any(f.code == "isolated" for f in item.factors)}
    assert isolated == {"lonely"}


def test_risk_is_deterministic_and_excludes_tests():
    nodes = [make_node(f"n{i}", complexity=i + 1) for i in range(6)] + [make_node("test_x", path="tests/test_a.py")]
    edges = [call(nodes[i], nodes[i + 1]) for i in range(5)]
    first = RiskAnalyzer({"thresholds": {"low": 0.0}}).analyze(nodes, edges, [], {})
    second = RiskAnalyzer({"thresholds": {"low": 0.0}}).analyze(list(reversed(nodes)), list(reversed(edges)), [], {})
    assert first == second
    assert all(not item.path.startswith("tests/") for item in first)
