from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from forest_atlas.domain.knowledge import validate_catalog
from forest_atlas.domain.mapping import MappingEngine, query_terms, structural_evidence
from forest_atlas.domain.models import Edge, Evidence, MappingDecision, Node, node_key

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "forest_atlas" / "config" / "knowledge.json"
GOLD_PATH = ROOT / "tests" / "data" / "example_gold.json"


def make_node(name: str, kind: str = "function", path: str = "pkg/m.py", parent: str = "", identifiers: str = "",
              docstring: str = "", complexity: int = 1) -> Node:
    return Node(node_key("p", path, kind, name), path, kind, name, 1, 5, "fp", docstring=docstring,
                complexity=complexity, loc=5, identifiers=identifiers, parent=parent)


def point(pid: str, keywords: tuple[str, ...] = (), name: str = "") -> dict:
    return {"id": pid, "name": name or pid, "category": "c", "difficulty": 2, "keywords": list(keywords)}


def rule(rid: str, predicate: str, value: str, knowledge: str, weight: float | None = None, match: str = "exact"):
    item = {"id": rid, "predicate": predicate, "value": value, "knowledge_id": knowledge, "reason": "r", "match": match}
    if weight is not None:
        item["weight"] = weight
    return item


def catalog(points: list[dict], rules: list[dict] = ()) -> dict:
    return {"schema_version": 2, "rules_version": "t", "nodes": points, "rules": list(rules), "edges": []}


def ev(node: Node, predicate: str, value: str, line: int = 2) -> Evidence:
    return Evidence(node.key, node.path, line, predicate, value)


def by_pair(results) -> dict[tuple[str, str], object]:
    return {(item.node_key, item.knowledge_id): item for item in results}


def test_distinct_rules_combine_with_noisy_or():
    node = make_node("save")
    cat = catalog([point("db")], [rule("a", "call", "sqlite3.connect", "db", 0.6),
                                  rule("b", "import", "sqlite3", "db", 0.5, "prefix")])
    [result] = MappingEngine().map([node], [], [ev(node, "call", "sqlite3.connect"), ev(node, "import", "sqlite3")],
                                   cat)
    assert result.confidence == pytest.approx(1 - 0.4 * 0.5)
    assert [signal.kind for signal in result.signals] == ["rule", "rule"]
    assert "sqlite3.connect" in result.signals[0].detail and "第2行" in result.signals[0].detail


def test_repeated_evidence_for_one_rule_counts_once():
    node = make_node("f")
    cat = catalog([point("k")], [rule("r", "syntax", "Try", "k", 0.6)])
    [result] = MappingEngine().map([node], [], [ev(node, "syntax", "Try", 2), ev(node, "syntax", "Try", 4)], cat)
    assert result.confidence == pytest.approx(0.6)
    assert "共 2 处" in result.signals[0].detail


def test_weak_rule_alone_stays_below_threshold():
    node = make_node("f")
    cat = catalog([point("redis")], [rule("r", "import", "redis", "redis", 0.4, "prefix")])
    assert MappingEngine().map([node], [], [ev(node, "import", "redis.client")], cat) == ()


def test_prefix_and_suffix_rules():
    node = make_node("f")
    cat = catalog([point("np"), point("sql")], [rule("a", "call", "numpy", "np", 0.9, "prefix"),
                                                rule("b", "call", "execute", "sql", 0.9, "suffix")])
    results = MappingEngine().map([node], [], [ev(node, "call", "numpy.linalg.norm"), ev(node, "call", "conn.execute"),
                                               ev(node, "call", "numpyish")], cat)
    assert {item.knowledge_id for item in results} == {"np", "sql"}


def test_lexical_signal_is_capped_and_needs_two_terms():
    nodes = [make_node("OrderCache.lookup", identifiers="cache lookup memoize order"),
             make_node("render", identifiers="render order page"),
             *[make_node(f"filler{i}", identifiers=f"alpha{i} beta{i}") for i in range(8)]]
    cat = catalog([point("memo", ("cache", "memoize", "lru"))])
    results = MappingEngine({"threshold": 0.1}).map(nodes, [], [], cat)
    [hit] = [item for item in results if item.knowledge_id == "memo"]
    assert hit.node_key == nodes[0].key
    assert 0 < hit.confidence <= 0.55
    assert hit.signals[0].kind == "lexical" and "cache" in hit.signals[0].detail


def test_bm25_idf_suppresses_ubiquitous_terms():
    nodes = [make_node(f"n{i}", identifiers=f"order service unit{i}") for i in range(10)]
    nodes.append(make_node("coupon", identifiers="coupon discount order service"))
    cat = catalog([point("orders", ("order", "service")), point("coupons", ("coupon", "discount"))])
    results = by_pair(MappingEngine({"threshold": 0.0}).map(nodes, [], [], cat))
    common = max(item.confidence for (key, kid), item in results.items() if kid == "orders")
    rare = results[(nodes[-1].key, "coupons")].confidence
    assert rare > common


def test_query_terms_weight_cjk_bigrams_as_one_term():
    terms = query_terms(["动态规划", "dp"])
    assert terms["dp"] == 1.0
    assert sum(value for key, value in terms.items() if key != "dp") == pytest.approx(1.0)


def test_single_child_does_not_lift_parent_but_agreeing_children_do():
    cls = make_node("Repo", kind="class")
    one = make_node("Repo.save", parent=cls.key)
    two = make_node("Repo.load", parent=cls.key)
    module = make_node("pkg.m", kind="module")
    cls = Node(**{**cls.__dict__, "parent": module.key})
    cat = catalog([point("db")], [rule("r", "call", "sqlite3.connect", "db", 0.9)])
    engine = MappingEngine({"propagation_decay": 0.45})
    single = by_pair(engine.map([module, cls, one], [], [ev(one, "call", "sqlite3.connect")], cat))
    assert (cls.key, "db") not in single
    both = by_pair(engine.map([module, cls, one, two], [], [ev(one, "call", "sqlite3.connect"),
                                                           ev(two, "call", "sqlite3.connect")], cat))
    parent = both[(cls.key, "db")]
    assert parent.confidence == pytest.approx(1 - (1 - 0.45 * 0.9) ** 2, abs=1e-4)
    assert parent.origin == "propagated" and parent.signals[0].kind == "propagated"
    assert (module.key, "db") not in both


def test_complexity_never_changes_confidence():
    simple = make_node("f", complexity=1)
    complex_ = make_node("f", complexity=40)
    cat = catalog([point("k")], [rule("r", "syntax", "Try", "k")])
    first = MappingEngine().map([simple], [], [ev(simple, "syntax", "Try")], cat)
    second = MappingEngine().map([complex_], [], [ev(complex_, "syntax", "Try")], cat)
    assert [item.confidence for item in first] == [item.confidence for item in second]


def test_manual_confirm_and_reject():
    node = make_node("f")
    cat = catalog([point("k"), point("other")], [rule("r", "syntax", "Try", "k")])
    decisions = [MappingDecision(node.key, "k", "rejected", "误报"),
                 MappingDecision(node.key, "other", "confirmed", "代码评审确认"),
                 MappingDecision("unknown", "k", "confirmed", "x"),
                 MappingDecision(node.key, "missing", "confirmed", "x")]
    [result] = MappingEngine().map([node], [], [ev(node, "syntax", "Try")], cat, decisions)
    assert (result.knowledge_id, result.origin, result.confidence) == ("other", "manual", 0.9)
    assert result.signals[0].kind == "manual" and "代码评审确认" in result.signals[0].detail


def test_top_k_keeps_manual_results():
    node = make_node("f")
    points = [point(f"k{i}") for i in range(5)]
    rules = [rule(f"r{i}", "call", f"lib{i}.x", f"k{i}") for i in range(5)]
    results = MappingEngine({"top_k": 2}).map([node], [], [ev(node, "call", f"lib{i}.x") for i in range(5)],
                                              catalog(points + [point("manual")], rules),
                                              [MappingDecision(node.key, "manual", "confirmed", "ok")])
    assert len(results) == 2 and any(item.origin == "manual" for item in results)


def test_structural_evidence():
    base = make_node("Base", kind="class")
    error = make_node("AppError", kind="class")
    child = make_node("NotFound", kind="class")
    outer = make_node("outer")
    inner = make_node("outer.inner", parent=outer.key)
    dunder = make_node("Base.__add__", parent=base.key)
    agen = make_node("stream", kind="async_function")
    test = make_node("test_it", path="tests/test_m.py")
    edges = [Edge(child.key, error.key, "inherits", child.path, 3)]
    derived = structural_evidence([base, error, child, outer, inner, dunder, agen, test], edges,
                                  [ev(error, "base", "Exception"), ev(agen, "syntax", "Yield")])
    values = {(item.node_key, item.value) for item in derived}
    assert {(child.key, "ProjectInheritance"), (child.key, "ExceptionSubclass"), (outer.key, "NestedFunction"),
            (dunder.key, "SpecialMethod"), (agen.key, "AsyncGenerator"), (test.key, "TestFunction")} <= values


def test_deterministic_regardless_of_input_order():
    nodes = [make_node(f"n{i}", identifiers=f"cache lookup memo{i % 3}") for i in range(12)]
    evidence = [ev(node, "syntax", "Try") for node in nodes[::2]]
    cat = catalog([point("memo", ("cache", "lookup")), point("err")], [rule("r", "syntax", "Try", "err")])
    first = MappingEngine().map(nodes, [], evidence, cat)
    second = MappingEngine().map(list(reversed(nodes)), [], list(reversed(evidence)), cat)
    assert first == second
    assert list(first) == sorted(first, key=lambda item: (item.node_key, -item.confidence, item.knowledge_id))


def test_scales_to_thousands_of_nodes():
    nodes = [make_node(f"m{i // 20}.f{i}", path=f"pkg/m{i // 20}.py", identifiers=f"order item{i % 50} cache")
             for i in range(5000)]
    evidence = [ev(node, "call", "sqlite3.connect") for node in nodes[::7]]
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    started = time.perf_counter()
    MappingEngine().map(nodes, [], evidence, cat)
    assert time.perf_counter() - started < 5


def test_builtin_catalog_is_valid_and_rich():
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    validate_catalog(cat)
    assert cat["schema_version"] == 2 and len(cat["nodes"]) >= 40
    assert not any(item["id"].startswith("biz-") for item in cat["nodes"])
    assert "python-basics" in {item["id"] for item in cat["nodes"]}


def test_example_project_quality_against_gold():
    from forest_atlas.adapters.python_parser import PythonParser
    from forest_atlas.config.settings import load_rules_config
    from forest_atlas.domain.evaluation import evaluate

    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    gold = [(item["node"], item["knowledge_id"]) for item in json.loads(GOLD_PATH.read_text(encoding="utf-8"))]
    result = PythonParser(ROOT / "example", project_id="example").parse()
    names = {node.key: node.qualified_name or node.path for node in result.nodes}
    assert {name for name, _ in gold} <= set(names.values()), "gold labels must name real nodes"
    assert {kid for _, kid in gold} <= {item["id"] for item in cat["nodes"]}
    mappings = MappingEngine(load_rules_config()["mapping"]).map(result.nodes, result.edges, result.evidence, cat)
    report = evaluate(((names[item.node_key], item.knowledge_id) for item in mappings), gold)
    print(f"example mapping quality: P={report.precision} R={report.recall} F1={report.f1} (gold={report.support})")
    assert report.f1 >= 0.6 and report.precision >= 0.75
