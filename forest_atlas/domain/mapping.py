"""Multi-signal knowledge mapping.

Each (node, knowledge) pair gets up to three independent signals, each read as the probability
that the node exercises the knowledge point, fused with a noisy-OR:

    rule        catalog rules over parser evidence; distinct rules combine as 1 − Π(1 − w_i)
    lexical     Okapi BM25 of the knowledge query (name + keywords) against the node's identifiers,
                qualified name and docstring, saturated as cap · (1 − exp(−s · score / ref)) where
                ref is a corpus quantile of positive scores (a score at ref reaches ≈95% of the cap)
    propagated  bottom-up containment as corroboration: 1 − Π(1 − α · c_i) over the children that
                carry the knowledge point. With α < threshold a single child cannot lift its parent on
                its own; two or more agreeing children (or one child plus own evidence) can.

    p = 1 − (1 − p_rule)(1 − p_lex)(1 − p_prop)

Complexity never enters the score. Manual ``confirmed`` decisions force a result in, ``rejected``
ones remove it before it can propagate upwards.

The lexical gate requires ``min_query_hits`` matched query terms, counted only over query terms that
occur in the corpus at all (a Chinese display name cannot match English identifiers), or one rare term.

Besides parser evidence the engine derives structural ``syntax`` evidence from the graph:
``ProjectInheritance`` (inherits edge), ``ExceptionSubclass`` (indirect subclass of an exception type),
``NestedFunction`` (function defining a function), ``SpecialMethod`` (operator/protocol dunder method),
``AsyncGenerator`` (coroutine that yields) and ``TestFunction`` (test_* in a test path).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields

from forest_atlas.domain.code_graph import is_test_path
from forest_atlas.domain.knowledge import rule_matches
from forest_atlas.domain.models import Edge, Evidence, MappingDecision, MappingResult, MappingSignal, Node
from forest_atlas.domain.text import content_tokens

PREDICATE_LABELS = {"call": "调用", "import": "导入", "decorator": "装饰器", "syntax": "语法", "base": "继承"}
MAX_LISTED_TERMS = 6
FUNCTION_KINDS = frozenset({"function", "async_function"})
CONSTRUCTORS = frozenset({"__init__", "__post_init__", "__new__", "__init_subclass__"})


@dataclass(frozen=True)
class MappingConfig:
    threshold: float = 0.5
    top_k: int = 8
    lexical_cap: float = 0.55
    lexical_scale_quantile: float = 0.9
    lexical_saturation: float = 3.0
    propagation_decay: float = 0.45
    bm25_k1: float = 1.2
    bm25_b: float = 0.75
    min_query_hits: float = 2.0
    strong_idf_ratio: float = 0.9
    default_rule_weight: float = 0.9

    @classmethod
    def from_mapping(cls, config: Mapping | None) -> MappingConfig:
        values = dict(config or {})
        return cls(**{item.name: (int if item.name == "top_k" else float)(values[item.name])
                      for item in fields(cls) if item.name in values})


@dataclass(frozen=True)
class _RuleHit:
    rule_id: str
    weight: float
    predicate: str
    value: str
    path: str
    line: int
    count: int = 1


@dataclass(frozen=True)
class _LexicalHit:
    confidence: float
    terms: tuple[str, ...]


def _is_cjk(token: str) -> bool:
    return "一" <= token[0] <= "鿿"


def query_terms(texts: Iterable[str]) -> dict[str, float]:
    """Query tokens with hit weights.

    A CJK phrase of n > 2 characters is matched through its n − 1 bigrams, each worth 1 / (n − 1),
    so a full phrase match counts as one query term like an English word does.
    """
    terms: dict[str, float] = {}
    for text in texts:
        pending = 0
        share = 1.0
        for token in content_tokens([text]):
            if _is_cjk(token) and len(token) > 2 and pending == 0:
                pending, share = len(token) - 1, 1.0 / (len(token) - 1)
                continue
            weight = share if pending else 1.0
            pending = max(0, pending - 1)
            if not pending:
                share = 1.0
            terms[token] = max(terms.get(token, 0.0), weight)
    return terms


def _is_exception_name(value: str) -> bool:
    name = value.rsplit(".", 1)[-1]
    return name in {"Exception", "BaseException"} or name.endswith(("Error", "Exception", "Warning"))


def structural_evidence(nodes: Sequence[Node], edges: Iterable[Edge],
                        evidence: Sequence[Evidence] = ()) -> list[Evidence]:
    by_key = {node.key: node for node in nodes}
    result: list[Evidence] = []
    bases: dict[str, list[tuple[str, int]]] = {}
    for edge in edges:
        source = by_key.get(edge.source)
        if edge.kind == "inherits" and source is not None and edge.target in by_key:
            result.append(Evidence(source.key, source.path, edge.line, "syntax", "ProjectInheritance", "derived"))
            bases.setdefault(source.key, []).append((edge.target, edge.line))
    raising = {item.node_key for item in evidence if item.predicate == "base" and _is_exception_name(item.value)}
    yielding = {item.node_key for item in evidence if item.predicate == "syntax" and item.value == "Yield"}
    for key in sorted(bases):
        if key in raising:
            continue
        seen, stack = {key}, [target for target, _ in bases[key]]
        while stack:
            current = stack.pop()
            if current in raising:
                node = by_key[key]
                result.append(Evidence(key, node.path, bases[key][0][1], "syntax", "ExceptionSubclass", "derived"))
                break
            if current not in seen:
                seen.add(current)
                stack.extend(target for target, _ in bases.get(current, ()))
    for node in nodes:
        if node.kind == "async_function" and node.key in yielding:
            result.append(Evidence(node.key, node.path, node.line, "syntax", "AsyncGenerator", "derived"))
        if node.kind not in FUNCTION_KINDS:
            continue
        parent = by_key.get(node.parent) if node.parent else None
        name = node.short_name
        if parent is not None and parent.kind in FUNCTION_KINDS:
            result.append(Evidence(parent.key, parent.path, node.line, "syntax", "NestedFunction", "derived"))
        if (parent is not None and parent.kind == "class" and len(name) > 4 and name.startswith("__")
                and name.endswith("__") and name not in CONSTRUCTORS):
            result.append(Evidence(node.key, node.path, node.line, "syntax", "SpecialMethod", "derived"))
        if name.startswith("test") and is_test_path(node.path):
            result.append(Evidence(node.key, node.path, node.line, "syntax", "TestFunction", "derived"))
    return result


class _RuleIndex:
    def __init__(self, rules: Iterable[Mapping], knowledge_ids: set[str]) -> None:
        self.buckets: dict[tuple[str, str, str], list[Mapping]] = {}
        for rule in sorted(rules, key=lambda item: item["id"]):
            if rule["knowledge_id"] in knowledge_ids:
                key = (rule.get("match", "exact"), rule["predicate"], rule["value"])
                self.buckets.setdefault(key, []).append(rule)

    def lookup(self, predicate: str, value: str) -> list[Mapping]:
        parts = value.split(".")
        keys = [("exact", predicate, value)]
        keys += [("prefix", predicate, ".".join(parts[:index])) for index in range(1, len(parts) + 1)]
        keys += [("suffix", predicate, ".".join(parts[index:])) for index in range(len(parts))]
        return [rule for key in keys for rule in self.buckets.get(key, ()) if rule_matches(rule, value)]


class MappingEngine:
    def __init__(self, config: Mapping | None = None) -> None:
        self.config = MappingConfig.from_mapping(config)

    def map(self, nodes: Sequence[Node], edges: Sequence[Edge], evidence: Sequence[Evidence],
            catalog: Mapping, decisions: Sequence[MappingDecision] = ()) -> tuple[MappingResult, ...]:
        config = self.config
        by_key = {node.key: node for node in nodes}
        knowledge_ids = {item["id"] for item in catalog.get("nodes", ())}
        combined = [*evidence, *structural_evidence(nodes, edges, evidence)]
        rules = self._rule_signals(by_key, combined, catalog.get("rules", ()), knowledge_ids)
        lexical = self._lexical_signals(nodes, catalog.get("nodes", ()))
        verdicts: dict[str, dict[str, MappingDecision]] = {}
        for item in decisions:
            if item.node_key in by_key and item.knowledge_id in knowledge_ids and item.decision in {
                    "confirmed", "rejected"}:
                verdicts.setdefault(item.node_key, {})[item.knowledge_id] = item
        propagated: dict[str, dict[str, list[tuple[float, Node]]]] = {}
        results: list[MappingResult] = []
        for node in self._bottom_up(nodes, by_key):
            own_rules = rules.get(node.key, {})
            own_lexical = lexical.get(node.key, {})
            own_propagated = propagated.get(node.key, {})
            own_verdicts = verdicts.get(node.key, {})
            confirmed = {kid for kid, item in own_verdicts.items() if item.decision == "confirmed"}
            forced: list[MappingResult] = []
            scored: list[MappingResult] = []
            for knowledge_id in sorted(set(own_rules) | set(own_lexical) | set(own_propagated) | confirmed):
                verdict = own_verdicts.get(knowledge_id)
                if verdict is not None and verdict.decision == "rejected":
                    continue
                result = self._fuse(node, knowledge_id, own_rules.get(knowledge_id, ()),
                                    own_lexical.get(knowledge_id), own_propagated.get(knowledge_id), verdict)
                if result.origin == "manual":
                    forced.append(result)
                elif result.confidence >= config.threshold:
                    scored.append(result)
            scored.sort(key=lambda item: (-item.confidence, item.knowledge_id))
            kept = forced + scored[:max(0, config.top_k - len(forced))]
            results.extend(kept)
            parent = by_key.get(node.parent) if node.parent else None
            if parent is None:
                continue
            bucket = propagated.setdefault(parent.key, {})
            for item in kept:
                bucket.setdefault(item.knowledge_id, []).append((item.confidence, node))
        results.sort(key=lambda item: (item.node_key, -item.confidence, item.knowledge_id))
        return tuple(results)

    def _fuse(self, node: Node, knowledge_id: str, hits: Sequence[_RuleHit], lexical: _LexicalHit | None,
              propagated: Sequence[tuple[float, Node]] | None, verdict: MappingDecision | None) -> MappingResult:
        decay = self.config.propagation_decay
        signals: list[MappingSignal] = []
        p_rule = 1.0 - math.prod(1.0 - hit.weight for hit in hits)
        for hit in sorted(hits, key=lambda item: (-item.weight, item.rule_id)):
            extra = f"，共 {hit.count} 处" if hit.count > 1 else ""
            signals.append(MappingSignal(
                "rule", round(hit.weight, 4),
                f"规则 {hit.rule_id}：{PREDICATE_LABELS.get(hit.predicate, hit.predicate)} {hit.value}"
                f"（第{hit.line}行{extra}）", hit.path, hit.line))
        p_lexical = lexical.confidence if lexical else 0.0
        if lexical:
            signals.append(MappingSignal("lexical", round(p_lexical, 4), f"词法 BM25：命中 {', '.join(lexical.terms)}",
                                         node.path, node.line))
        p_propagated = 0.0
        if propagated:
            children = sorted(propagated, key=lambda item: (-item[0], item[1].qualified_name))
            p_propagated = 1.0 - math.prod(1.0 - decay * confidence for confidence, _ in children)
            listed = "、".join(f"{child.short_name} {confidence:.2f}" for confidence, child in children[:3])
            more = f" 等 {len(children)} 个" if len(children) > 3 else f" {len(children)} 个"
            signals.append(MappingSignal(
                "propagated", round(p_propagated, 4),
                f"结构传播：{more.strip()}子节点（{listed}）× {decay:g} 合并", children[0][1].path, children[0][1].line))
        confidence = 1.0 - (1.0 - p_rule) * (1.0 - p_lexical) * (1.0 - p_propagated)
        origin = "propagated" if p_propagated > max(p_rule, p_lexical) else "automatic"
        if verdict is not None and verdict.decision == "confirmed":
            confidence = max(confidence, verdict.confidence)
            origin = "manual"
            signals.insert(0, MappingSignal("manual", round(verdict.confidence, 4),
                                            f"人工确认：{verdict.reason}" if verdict.reason else "人工确认",
                                            node.path, node.line))
        return MappingResult(node.key, knowledge_id, round(min(1.0, confidence), 4), tuple(signals), origin)

    @staticmethod
    def _bottom_up(nodes: Sequence[Node], by_key: Mapping[str, Node]) -> list[Node]:
        depth: dict[str, int] = {}
        for node in nodes:
            chain: list[str] = []
            current: Node | None = node
            while current is not None and current.key not in depth and current.key not in chain:
                chain.append(current.key)
                current = by_key.get(current.parent) if current.parent else None
            base = depth.get(current.key, -1) if current is not None else -1
            for offset, key in enumerate(reversed(chain), start=1):
                depth[key] = base + offset
        return sorted(by_key.values(), key=lambda node: (-depth[node.key], node.key))

    def _rule_signals(self, by_key: Mapping[str, Node], evidence: Sequence[Evidence], rules: Iterable[Mapping],
                      knowledge_ids: set[str]) -> dict[str, dict[str, list[_RuleHit]]]:
        index = _RuleIndex(rules, knowledge_ids)
        grouped: dict[tuple[str, str, str], list] = {}
        for item in sorted(evidence, key=lambda e: (e.node_key, e.line, e.predicate, e.value, e.context)):
            if item.node_key not in by_key:
                continue
            for rule in index.lookup(item.predicate, item.value):
                key = (item.node_key, rule["knowledge_id"], rule["id"])
                if key in grouped:
                    grouped[key][1] += 1
                else:
                    grouped[key] = [(rule, item), 1]
        result: dict[str, dict[str, list[_RuleHit]]] = {}
        for (node_key, knowledge_id, rule_id), ((rule, item), count) in grouped.items():
            weight = float(rule.get("weight", self.config.default_rule_weight))
            result.setdefault(node_key, {}).setdefault(knowledge_id, []).append(
                _RuleHit(rule_id, weight, item.predicate, item.value, item.path, item.line, count))
        return result

    def _lexical_signals(self, nodes: Sequence[Node], points: Iterable[Mapping]) -> dict[str, dict[str, _LexicalHit]]:
        """BM25 over an inverted index; one query per knowledge point, hits gated by query coverage."""
        config = self.config
        documents = [Counter(content_tokens([node.identifiers, node.qualified_name, node.docstring]))
                     for node in nodes]
        lengths = [sum(document.values()) for document in documents]
        total = len(documents)
        if not total or not any(lengths):
            return {}
        average = sum(lengths) / total
        postings: dict[str, list[tuple[int, int]]] = {}
        for position, document in enumerate(documents):
            for token, frequency in document.items():
                postings.setdefault(token, []).append((position, frequency))

        def idf(df: int) -> float:
            return math.log(1.0 + (total - df + 0.5) / (df + 0.5))

        strong = config.strong_idf_ratio * idf(1)
        k1, b = config.bm25_k1, config.bm25_b
        candidates: list[tuple[int, str, float, tuple[str, ...]]] = []
        for point in sorted(points, key=lambda item: item["id"]):
            terms = query_terms([*point.get("keywords", ()), point.get("name", "")])
            needed = min(config.min_query_hits, sum(weight for token, weight in terms.items() if token in postings))
            accumulated: dict[int, list] = {}
            for token, weight in terms.items():
                matches = postings.get(token)
                if not matches:
                    continue
                token_idf = idf(len(matches))
                for position, frequency in matches:
                    norm = k1 * (1.0 - b + b * lengths[position] / average)
                    entry = accumulated.setdefault(position, [0.0, 0.0, False, []])
                    entry[0] += weight * token_idf * frequency * (k1 + 1.0) / (frequency + norm)
                    entry[1] += weight
                    entry[2] = entry[2] or (weight == 1.0 and token_idf >= strong)
                    entry[3].append((-token_idf, token))
            for position, (score, hits, rare, matched) in accumulated.items():
                if score > 0 and (hits >= needed or rare):
                    listed = tuple(token for _, token in sorted(matched)[:MAX_LISTED_TERMS])
                    candidates.append((position, point["id"], score, listed))
        if not candidates:
            return {}
        scores = sorted(score for _, _, score, _ in candidates)
        scale = scores[min(len(scores) - 1, int(config.lexical_scale_quantile * (len(scores) - 1)))]
        result: dict[str, dict[str, _LexicalHit]] = {}
        for position, knowledge_id, score, listed in candidates:
            confidence = config.lexical_cap * (1.0 - math.exp(-config.lexical_saturation * score / scale))
            result.setdefault(nodes[position].key, {})[knowledge_id] = _LexicalHit(confidence, listed)
        return result
