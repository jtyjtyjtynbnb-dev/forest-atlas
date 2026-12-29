from __future__ import annotations

from collections.abc import Mapping

from forest_atlas.domain.graph import CycleError, DiGraph, topological_order
from forest_atlas.domain.models import AtlasError, Candidate, Evidence, catalog_prerequisites, digest

PREDICATES = frozenset({"import", "call", "decorator", "syntax", "base"})
MATCH_MODES = frozenset({"exact", "prefix", "suffix"})
STATUSES = frozenset({"confirmed", "proposed", "rejected"})

NODE_REQUIRED = {"id", "name", "category", "difficulty"}
NODE_OPTIONAL = {"description", "keywords", "estimated_minutes"}
RULE_REQUIRED = {"id", "predicate", "value", "knowledge_id", "reason"}
RULE_OPTIONAL = {"weight", "match"}
EDGE_REQUIRED = {"prerequisite_id", "dependent_id", "source", "status"}
EDGE_OPTIONAL = {"weight"}


def topological(nodes: set[str], edges: list[tuple[str, str]], sort_key=None) -> list[str]:
    try:
        return topological_order(DiGraph(nodes, edges), sort_key)
    except CycleError as exc:
        raise AtlasError("knowledge_cycle", "知识前置环：" + " → ".join(exc.cycle)) from exc


def rule_matches(rule: Mapping, value: str) -> bool:
    expected = rule["value"]
    mode = rule.get("match", "exact")
    if mode == "prefix":
        return value == expected or value.startswith(expected + ".")
    if mode == "suffix":
        return value == expected or value.endswith("." + expected)
    return value == expected


def _check_fields(item: object, required: set[str], optional: set[str], message: str) -> None:
    if not isinstance(item, dict) or not required <= set(item) or not set(item) <= required | optional:
        raise AtlasError("invalid_catalog", message)


def validate_catalog(catalog: dict) -> None:
    def fail(message: str) -> None:
        raise AtlasError("invalid_catalog", message)

    if not isinstance(catalog, dict) or set(catalog) != {"schema_version", "rules_version", "nodes", "rules", "edges"}:
        fail("知识目录字段不符合 schema。")
    if catalog["schema_version"] not in {1, 2} or not isinstance(catalog["rules_version"], str) or not catalog["rules_version"].strip():
        fail("知识目录版本无效。")
    if any(not isinstance(catalog[key], list) for key in ("nodes", "rules", "edges")):
        fail("知识目录集合必须为数组。")
    node_ids: set[str] = set()
    for node in catalog["nodes"]:
        _check_fields(node, NODE_REQUIRED, NODE_OPTIONAL, "知识节点字段无效。")
        if any(not isinstance(node[k], str) or not node[k].strip() for k in ("id", "name", "category")):
            fail("知识节点 ID、名称、分类不能为空。")
        if node["id"] in node_ids:
            fail(f"重复知识 ID：{node['id']}")
        if type(node["difficulty"]) is not int or not 1 <= node["difficulty"] <= 5:
            fail(f"非法难度：{node['id']}")
        keywords = node.get("keywords", [])
        if not isinstance(keywords, list) or not all(isinstance(word, str) and word.strip() for word in keywords):
            fail(f"关键词必须是非空文本数组：{node['id']}")
        minutes = node.get("estimated_minutes", 30)
        if type(minutes) is not int or not 1 <= minutes <= 600:
            fail(f"预计时长无效：{node['id']}")
        if not isinstance(node.get("description", ""), str):
            fail(f"描述必须是文本：{node['id']}")
        node_ids.add(node["id"])
    rule_ids: set[str] = set()
    for rule in catalog["rules"]:
        _check_fields(rule, RULE_REQUIRED, RULE_OPTIONAL, "规则字段无效；不允许可执行谓词。")
        if any(not isinstance(rule[k], str) or not rule[k].strip() for k in RULE_REQUIRED):
            fail("规则字段必须是非空文本。")
        if rule["id"] in rule_ids:
            fail(f"重复规则 ID：{rule['id']}")
        if rule["knowledge_id"] not in node_ids or rule["predicate"] not in PREDICATES:
            fail(f"规则引用或谓词无效：{rule['id']}")
        if rule.get("match", "exact") not in MATCH_MODES:
            fail(f"规则匹配方式无效：{rule['id']}")
        weight = rule.get("weight", 0.9)
        if not isinstance(weight, int | float) or isinstance(weight, bool) or not 0 < weight <= 1:
            fail(f"规则权重必须在 (0, 1]：{rule['id']}")
        rule_ids.add(rule["id"])
    pairs: set[tuple[str, str]] = set()
    for edge in catalog["edges"]:
        _check_fields(edge, EDGE_REQUIRED, EDGE_OPTIONAL, "知识前置边字段无效。")
        if any(not isinstance(edge[k], str) or not edge[k].strip() for k in EDGE_REQUIRED):
            fail("知识前置边必须包含非空文本。")
        pair = (edge["prerequisite_id"], edge["dependent_id"])
        if pair[0] not in node_ids or pair[1] not in node_ids:
            fail(f"前置引用不存在：{pair}")
        if pair[0] == pair[1] or pair in pairs or edge["status"] not in STATUSES:
            fail(f"前置边自环、重复或状态无效：{pair}")
        weight = edge.get("weight", 1.0)
        if not isinstance(weight, int | float) or isinstance(weight, bool) or not 0 < weight <= 1:
            fail(f"前置边权重必须在 (0, 1]：{pair}")
        pairs.add(pair)
    topological(node_ids, [(a, b) for a, b, _ in catalog_prerequisites(catalog)])


PACK_CATEGORY = "项目业务知识"


def merge_catalog(base: dict, pack: Mapping | None) -> dict:
    """Overlay a project knowledge pack on the built-in catalog.

    Pack items may not redefine built-in ids; pack nodes default to the business
    category and difficulty 2, and pack edges default to confirmed. The merged
    catalog is fully re-validated (including prerequisite cycles).
    """
    if not pack or not any(pack.get(key) for key in ("nodes", "rules", "edges")):
        return base
    base_nodes = {item["id"] for item in base["nodes"]}
    base_rules = {item["id"] for item in base["rules"]}
    nodes = []
    for item in pack.get("nodes", ()):
        node = {"category": PACK_CATEGORY, "difficulty": 2, **{k: v for k, v in item.items() if v not in (None, "")}}
        if node.get("id") in base_nodes:
            raise AtlasError("invalid_catalog", f"知识包不能覆盖内置知识点：{node.get('id')}")
        nodes.append(node)
    rules = []
    for item in pack.get("rules", ()):
        if item.get("id") in base_rules:
            raise AtlasError("invalid_catalog", f"知识包不能覆盖内置规则：{item.get('id')}")
        rules.append(dict(item))
    edges = [{"source": "项目知识包", "status": "confirmed", **dict(item)} for item in pack.get("edges", ())]
    merged = {
        "schema_version": base["schema_version"],
        "rules_version": f"{base['rules_version']}+pack-{digest([nodes, rules, edges])[:8]}",
        "nodes": [*base["nodes"], *nodes],
        "rules": [*base["rules"], *rules],
        "edges": [*base["edges"], *edges],
    }
    validate_catalog(merged)
    return merged


def rule_fingerprint(catalog: dict, knowledge_id: str, environment: str) -> str:
    return digest({"knowledge": [n for n in catalog["nodes"] if n["id"] == knowledge_id],
                   "rules": [r for r in catalog["rules"] if r["knowledge_id"] == knowledge_id],
                   "environment": environment})


def map_evidence(catalog: dict, evidence: tuple[Evidence, ...], environments: dict) -> tuple[Candidate, ...]:
    """Deterministic rule hits frozen into the snapshot (auditable, no scoring)."""
    validate_catalog(catalog)
    by_predicate: dict[str, list[dict]] = {}
    for rule in catalog["rules"]:
        by_predicate.setdefault(rule["predicate"], []).append(rule)
    fingerprints: dict[tuple[str, str], str] = {}
    result = set()
    for item in evidence:
        for rule in by_predicate.get(item.predicate, ()):
            if not rule_matches(rule, item.value):
                continue
            environment = environments.get(item.node_key, "")
            cache_key = (rule["knowledge_id"], environment)
            if cache_key not in fingerprints:
                fingerprints[cache_key] = rule_fingerprint(catalog, rule["knowledge_id"], environment)
            result.add(Candidate(item.node_key, rule["knowledge_id"], rule["id"], fingerprints[cache_key],
                                 item.line, item.path, rule["reason"]))
    return tuple(sorted(result, key=lambda x: (x.node_key, x.knowledge_id, x.line, x.rule_id)))
