"""双依赖 JIT 学习路径规划 (dual-dependency just-in-time learning path planner).

Two dependency structures drive the order:

* **code dependencies** (``dependency_graph``: ``a → b`` means *a depends on b*) — a code step is read only after
  every step it depends on. Strongly connected components are condensed into one joint step ("联合阅读").
* **knowledge prerequisites** (``KnowledgePoint.prerequisites``) — every unmastered knowledge point a code step needs
  is inserted *just in time*, directly before the first code step that needs it, after its own unmet prerequisites.

Granularity: one code step per top-level definition. A class step covers its methods and nested definitions (listed
in ``node_keys``, knowledge unioned); a top-level function step covers its nested definitions; a module becomes a
step only when the module node itself carries mapped knowledge or is the target. Test files never enter the path.
Step keys are stable: the knowledge id for knowledge steps, the smallest member node key for code steps.

Pipeline:

1. Scope — with a target: the reading units of the target and everything it contains, plus their transitive
   dependencies (unit level, so a class is read as a whole). Without a target: every non-test unit.
2. Importance — personalized PageRank over the step graph oriented dependent → dependency, so rank flows to
   depended-on code (endorsement along "used-by"). Teleport mass sits on the target's own units, else uniform.
3. Order — condensation + priority topological sort; among ready steps: easier first, then more important, then name.
4. Knowledge — ``needed(k) ⇔ mastery[k] < mastery_threshold``; a step needs its needed mapped knowledge plus the
   unmet prerequisite closure (traversal stops at mastered points). Knowledge cycles are broken by a light feedback
   arc set and reported.
5. Skim — steps needing no knowledge with difficulty ≤ ``skim_difficulty`` get ``minutes × skim_factor``.
6. Minutes — knowledge: ``estimated_minutes × (1 − mastery)``; code: ``clamp(a + b·loc^e·(0.6 + 0.2·difficulty))``.
7. Budget — greedy dependency-closed selection by importance gained / marginal minutes (the step, its unchosen
   dependencies and their still-missing knowledge). ``coverage`` = chosen importance / scope importance.
8. Stages — optimal contiguous 1-D segmentation (DP, minimum within-stage squared deviation of difficulty; ties go
   to balanced stage sizes). Above ``segmentation_max_items`` steps the DP runs over equal-size blocks of steps,
   i.e. boundaries are restricted to block edges while costs stay exact.

Everything is deterministic: all ties are broken by name and node key.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from forest_atlas.domain.code_graph import dependency_graph, is_test_path
from forest_atlas.domain.graph import DiGraph, bfs_distances, break_cycles, condensation, pagerank, topological_order
from forest_atlas.domain.models import AtlasError, Edge, KnowledgePoint, MappingResult, Node

DEFAULT_CONFIG: Mapping[str, object] = {
    "mastery_threshold": 0.7,
    "skim_difficulty": 2.0,
    "skim_factor": 0.3,
    "min_confidence": 0.0,
    "code_minutes": {"base": 2.0, "scale": 0.35, "exponent": 0.85, "min": 3, "max": 120},
    "max_stages": 3,
    "min_stage_size": 2,
    "stage_names": ["入门", "进阶", "深入"],
    "segmentation_max_items": 400,
    "pagerank_damping": 0.85,
}


@dataclass(frozen=True)
class LearningStep:
    kind: str
    key: str
    title: str
    stage: int
    stage_name: str
    difficulty: float
    minutes: int
    files: tuple[str, ...]
    knowledge_ids: tuple[str, ...]
    node_keys: tuple[str, ...]
    reason: str
    skim: bool = False


@dataclass(frozen=True)
class LearningPlan:
    steps: tuple[LearningStep, ...]
    stage_names: tuple[str, ...]
    total_minutes: int
    removed_prerequisites: tuple[tuple[str, str, float], ...]
    warnings: tuple[str, ...]
    truncated: bool
    coverage: float


@dataclass(frozen=True)
class _CodeStep:
    key: str
    title: str
    members: tuple[str, ...]
    node_keys: tuple[str, ...]
    files: tuple[str, ...]
    knowledge: frozenset[str]
    needed: frozenset[str]
    difficulty: float
    minutes: int
    importance: float
    skim: bool
    is_target: bool


def fallback_difficulty(node: Node) -> float:
    return 1.0 + min(4.0, (max(1, node.complexity) - 1) / 5.0)


def code_minutes(loc: int, difficulty: float, base: float = 2.0, scale: float = 0.35, exponent: float = 0.85,
                 low: float = 3, high: float = 120) -> int:
    value = base + scale * max(1, loc) ** exponent * (0.6 + 0.2 * difficulty)
    return round(min(high, max(low, value)))


def segment_stages(values: Sequence[float], max_stages: int = 3, min_size: int = 1,
                   max_items: int = 400) -> tuple[int, ...]:
    """Optimal contiguous segmentation of ``values`` into at most ``max_stages`` stages; returns each value's stage.

    Minimises total within-stage squared deviation (ties: smaller sum of squared stage sizes, i.e. balanced).
    SSE never increases with more stages, so the largest feasible count ``≤ min(max_stages, n // min_size)`` is used.
    For more than ``max_items`` values, boundaries are restricted to edges of ``ceil(n / max_items)``-sized blocks.
    """
    count = len(values)
    if count == 0:
        return ()
    min_size = max(1, min_size)
    stages = max(1, min(max_stages, count // min_size))
    block = max(1, math.ceil(count / max(1, max_items)))
    cuts = list(range(0, count, block)) + [count]
    first = [0.0]
    second = [0.0]
    for value in values:
        first.append(first[-1] + value)
        second.append(second[-1] + value * value)

    def cost(a: int, b: int) -> tuple[float, int]:
        i, j = cuts[a], cuts[b]
        size = j - i
        total = first[j] - first[i]
        return second[j] - second[i] - total * total / size, size * size

    last = len(cuts) - 1
    best: list[dict[int, tuple[tuple[float, int], int]]] = [{0: ((0.0, 0), -1)}]
    for _ in range(stages):
        current: dict[int, tuple[tuple[float, int], int]] = {}
        for b in range(1, last + 1):
            choice: tuple[tuple[float, int], int] | None = None
            for a, (previous, _parent) in best[-1].items():
                if a >= b or cuts[b] - cuts[a] < min_size:
                    continue
                piece = cost(a, b)
                value = (round(previous[0] + piece[0], 9), previous[1] + piece[1])
                if choice is None or value < choice[0]:
                    choice = (value, a)
            if choice is not None:
                current[b] = choice
        best.append(current)
    used = next((layer for layer in range(stages, 0, -1) if last in best[layer]), 0)
    if used == 0:
        return (0,) * count
    labels = [0] * count
    b = last
    for layer in range(used, 0, -1):
        a = best[layer][b][1]
        for index in range(cuts[a], cuts[b]):
            labels[index] = layer - 1
        b = a
    return tuple(labels)


class LearningPathPlanner:
    def __init__(self, config: Mapping | None = None) -> None:
        merged = {**DEFAULT_CONFIG, **(config or {})}
        minutes = {**DEFAULT_CONFIG["code_minutes"], **(merged.get("code_minutes") or {})}  # type: ignore[dict-item]
        self.mastery_threshold = float(merged["mastery_threshold"])
        self.skim_difficulty = float(merged["skim_difficulty"])
        self.skim_factor = float(merged["skim_factor"])
        self.min_confidence = float(merged["min_confidence"])
        self.max_stages = max(1, int(merged["max_stages"]))
        self.min_stage_size = max(1, int(merged["min_stage_size"]))
        self.stage_names = tuple(str(name) for name in merged["stage_names"])  # type: ignore[attr-defined]
        self.segmentation_max_items = max(1, int(merged["segmentation_max_items"]))
        self.damping = float(merged["pagerank_damping"])
        self.minute_args = tuple(float(minutes[name]) for name in ("base", "scale", "exponent", "min", "max"))

    def plan(self, nodes: Iterable[Node], edges: Iterable[Edge], points: Mapping[str, KnowledgePoint],
             mappings: Sequence[MappingResult], mastery: Mapping[str, float] | None = None, target: str | None = None,
             budget_minutes: int | None = None, difficulty: Mapping[str, float] | None = None) -> LearningPlan:
        nodes = tuple(nodes)
        edges = tuple(edges)
        by_key = {node.key: node for node in nodes}
        target = target or None
        if target is not None and target not in by_key:
            raise AtlasError("unknown_target", "学习目标不在当前快照中，请重新选择代码节点。")
        level = {key: min(1.0, max(0.0, float(value))) for key, value in (mastery or {}).items()}
        warnings: list[str] = []

        knowledge_graph, removed = self._knowledge_graph(points)
        if removed:
            shown = "、".join(f"{source}→{dependent}" for source, dependent, _ in removed[:5])
            warnings.append(f"知识前置关系存在环，已移除 {len(removed)} 条前置边：{shown}。")
        knowledge_rank = {kid: index for index, kid in enumerate(
            topological_order(knowledge_graph, key=lambda kid: (points[kid].difficulty, kid)))}

        tests = {node.key for node in nodes if is_test_path(node.path)}
        if tests:
            warnings.append(f"已排除 {len(tests)} 个测试代码节点，测试文件不进入阅读路径。")
        unit_of = self._units(nodes, by_key)
        members: dict[str, list[str]] = {}
        for node in sorted(nodes, key=lambda item: (item.path, item.line, item.key)):
            members.setdefault(unit_of[node.key], []).append(node.key)
        own: dict[str, set[str]] = {}
        for item in mappings:
            if item.knowledge_id in points and item.node_key in by_key and item.confidence >= self.min_confidence:
                own.setdefault(item.node_key, set()).add(item.knowledge_id)

        unit_graph = DiGraph(members)
        for source, dependency, weight in dependency_graph(nodes, edges).edges():
            a, b = unit_of[source], unit_of[dependency]
            if a != b:
                unit_graph.add_edge(a, b, weight)

        def is_step(unit: str) -> bool:
            return unit not in tests and (by_key[unit].kind != "module" or unit == target or bool(own.get(unit)))

        seed: set[str] = set()
        if target is None:
            scope = [unit for unit in members if is_step(unit)]
        else:
            contained = bfs_distances(self._containment_graph(nodes, by_key), [target])
            seed = {unit_of[key] for key in contained}
            if target in tests:
                warnings.append("学习目标位于测试文件，仅规划它所依赖的业务代码。")
            scope = [unit for unit in bfs_distances(unit_graph, seed) if is_step(unit)]
        if not scope:
            return LearningPlan((), (), 0, tuple(removed), tuple(warnings), False, 1.0)

        step_graph = unit_graph.subgraph(sorted(scope))
        personal = {unit: 1.0 for unit in seed if unit in step_graph} or None
        importance = pagerank(step_graph, damping=self.damping, personalization=personal, tol=1e-9)
        closure = self._needed_closure(knowledge_graph, level)
        nested_loc: dict[str, int] = {}
        for node in nodes:
            parent = by_key.get(node.parent)
            if parent is not None and parent.kind == "module" and node.kind != "module":
                nested_loc[parent.key] = nested_loc.get(parent.key, 0) + node.loc

        def unit_difficulty(unit: str) -> float:
            return max(difficulty[key] if difficulty and key in difficulty else fallback_difficulty(by_key[key])
                       for key in members[unit])

        def unit_loc(unit: str) -> int:
            node = by_key[unit]
            loc = node.loc or node.end_line - node.line + 1
            return max(1, loc - nested_loc.get(unit, 0) if node.kind == "module" else loc)

        condensed = condensation(step_graph)
        steps: dict[str, _CodeStep] = {}
        for component, units in condensed.components.items():
            node_keys = tuple(key for unit in units for key in members[unit])
            knowledge = frozenset(kid for key in node_keys for kid in own.get(key, ()))
            direct = [kid for kid in knowledge if level.get(kid, 0.0) < self.mastery_threshold]
            needed = frozenset(direct).union(*(closure(kid) for kid in direct))
            hardness = max(unit_difficulty(unit) for unit in units)
            minutes = sum(code_minutes(unit_loc(unit), unit_difficulty(unit), *self.minute_args) for unit in units)
            skim = not needed and hardness <= self.skim_difficulty
            if skim:
                minutes = max(1, round(minutes * self.skim_factor))
            titles = [by_key[unit].name for unit in units]
            title = titles[0] if len(units) == 1 else " ⇄ ".join(titles[:4]) + (" 等" if len(units) > 4 else "")
            if len(units) > 1:
                warnings.append(f"循环依赖：{'、'.join(titles[:6])} 互相依赖，已合并为一个联合阅读步骤。")
            steps[component] = _CodeStep(
                key=component, title=title, members=units, node_keys=node_keys,
                files=tuple(sorted({by_key[key].path for key in node_keys})), knowledge=knowledge, needed=needed,
                difficulty=round(hardness, 2), minutes=minutes, importance=sum(importance[unit] for unit in units),
                skim=skim, is_target=any(unit in seed for unit in units))

        dag = condensed.graph
        order = topological_order(dag.reversed(), key=lambda c: (steps[c].difficulty, -steps[c].importance,
                                                                  steps[c].title, c))
        knowledge_minutes = {kid: max(1, round(points[kid].estimated_minutes * (1.0 - level.get(kid, 0.0))))
                             for kid in points}
        truncated = False
        coverage = 1.0
        if budget_minutes is not None:
            chosen = self._select(order, dag, steps, knowledge_minutes, max(0, int(budget_minutes)))
            truncated = len(chosen) < len(order)
            if truncated:
                total_importance = sum(step.importance for step in steps.values())
                gained = sum(steps[c].importance for c in chosen)
                coverage = gained / total_importance if total_importance > 0 else len(chosen) / len(order)
                warnings.append(f"时间预算 {budget_minutes} 分钟内保留 {len(chosen)}/{len(order)} 个代码步骤，"
                                f"重要度覆盖 {coverage:.0%}。")
            order = [c for c in order if c in chosen]

        drafts = self._drafts(order, dag, steps, points, own, by_key, knowledge_graph, knowledge_rank,
                              knowledge_minutes)
        labels = segment_stages([draft["difficulty"] for draft in drafts], self.max_stages, self.min_stage_size,
                                self.segmentation_max_items)
        used = (max(labels) + 1) if labels else 0
        names = tuple(self.stage_names[index] if index < len(self.stage_names) else f"阶段{index + 1}"
                      for index in range(used))
        result = tuple(LearningStep(stage=label, stage_name=names[label], **draft)
                       for draft, label in zip(drafts, labels))
        return LearningPlan(result, names, sum(step.minutes for step in result), tuple(removed), tuple(warnings),
                            truncated, round(coverage, 4))

    def _drafts(self, order: Sequence[str], dag: DiGraph, steps: Mapping[str, _CodeStep],
                points: Mapping[str, KnowledgePoint], own: Mapping[str, set[str]], by_key: Mapping[str, Node],
                knowledge_graph: DiGraph, knowledge_rank: Mapping[str, int],
                knowledge_minutes: Mapping[str, int]) -> list[dict]:
        """Code steps in order, each preceded just in time by the knowledge it is first to need."""
        position = {c: index for index, c in enumerate(order)}
        related: dict[str, list[str]] = {}
        for component in order:
            for key in steps[component].node_keys:
                for kid in own.get(key, ()):
                    related.setdefault(kid, []).append(key)
        drafts: list[dict] = []
        introduced: set[str] = set()
        for component in order:
            step = steps[component]
            fresh = sorted(step.needed - introduced, key=knowledge_rank.__getitem__)
            for kid in fresh:
                point = points[kid]
                if kid in step.knowledge:
                    why = f"为阅读 {step.title} 需要：该代码直接涉及「{point.name}」。"
                else:
                    dependents = sorted((other for other in knowledge_graph.successors(kid) if other in step.needed),
                                        key=knowledge_rank.__getitem__)
                    why = (f"为阅读 {step.title} 需要：「{point.name}」是「{points[dependents[0]].name}」的前置知识。"
                           if dependents else f"为阅读 {step.title} 需要「{point.name}」。")
                keys = tuple(sorted(related.get(kid, ())))
                drafts.append({
                    "kind": "knowledge", "key": kid, "title": point.name, "difficulty": float(point.difficulty),
                    "minutes": knowledge_minutes[kid], "files": tuple(sorted({by_key[key].path for key in keys})),
                    "knowledge_ids": (kid,), "node_keys": keys, "reason": why, "skim": False})
            introduced.update(fresh)
            drafts.append({
                "kind": "code", "key": step.key, "title": step.title, "difficulty": step.difficulty,
                "minutes": step.minutes, "files": step.files, "knowledge_ids": tuple(sorted(step.knowledge)),
                "node_keys": step.node_keys, "reason": self._code_reason(step, dag, steps, position, points),
                "skim": step.skim})
        return drafts

    @staticmethod
    def _units(nodes: Sequence[Node], by_key: Mapping[str, Node]) -> dict[str, str]:
        """Node → its reading unit: the outermost definition below the module (modules are their own unit)."""
        unit: dict[str, str] = {}
        for node in nodes:
            current = node
            for _ in range(len(by_key)):
                parent = by_key.get(current.parent)
                if current.kind == "module" or parent is None or parent.kind == "module":
                    break
                current = parent
            unit[node.key] = current.key
        return unit

    @staticmethod
    def _containment_graph(nodes: Sequence[Node], by_key: Mapping[str, Node]) -> DiGraph:
        graph = DiGraph(by_key)
        for node in nodes:
            if node.parent in by_key:
                graph.add_edge(node.parent, node.key)
        return graph

    @staticmethod
    def _knowledge_graph(points: Mapping[str, KnowledgePoint]) -> tuple[DiGraph, list[tuple[str, str, float]]]:
        """Prerequisite → dependent DAG; cycles are broken by a light feedback arc set."""
        graph = DiGraph(sorted(points))
        for kid in sorted(points):
            for prerequisite in points[kid].prerequisites:
                if prerequisite in points:
                    graph.add_edge(prerequisite, kid, 1.0)
        acyclic, removed = break_cycles(graph)
        return acyclic, removed

    def _needed_closure(self, graph: DiGraph, level: Mapping[str, float]) -> Callable[[str], frozenset[str]]:
        cache: dict[str, frozenset[str]] = {}

        def closure(kid: str) -> frozenset[str]:
            if kid not in cache:
                found: set[str] = set()
                stack = [kid]
                while stack:
                    for prerequisite in graph.predecessors(stack.pop()):
                        if prerequisite not in found and level.get(prerequisite, 0.0) < self.mastery_threshold:
                            found.add(prerequisite)
                            stack.append(prerequisite)
                cache[kid] = frozenset(found)
            return cache[kid]

        return closure

    @staticmethod
    def _select(order: Sequence[str], dag: DiGraph, steps: Mapping[str, _CodeStep],
                knowledge_minutes: Mapping[str, int], budget: int) -> set[str]:
        """Greedy dependency-closed selection by importance per marginal minute (ties: reading order)."""
        closure: dict[str, frozenset[str]] = {}
        for component in order:
            closure[component] = frozenset({component}).union(*(closure[d] for d in dag.successors(component)))
        needs = {c: frozenset().union(*(steps[x].needed for x in closure[c])) for c in order}
        rank = {c: index for index, c in enumerate(order)}
        chosen: set[str] = set()
        learned: set[str] = set()
        spent = 0
        cache: dict[str, tuple[float, int, frozenset[str], frozenset[str]]] = {}

        def evaluate(component: str) -> tuple[float, int, frozenset[str], frozenset[str]]:
            extra = closure[component] - chosen
            fresh = frozenset().union(*(steps[x].needed for x in extra)) - learned
            cost = sum(steps[x].minutes for x in extra) + sum(knowledge_minutes[kid] for kid in fresh)
            return sum(steps[x].importance for x in extra), cost, extra, fresh

        while True:
            best: tuple[float, int, str] | None = None
            for component in order:
                if component in chosen:
                    continue
                if component not in cache:
                    cache[component] = evaluate(component)
                gain, cost, _, _ = cache[component]
                if spent + cost > budget:
                    continue
                candidate = (-gain / max(1, cost), rank[component], component)
                if best is None or candidate < best:
                    best = candidate
            if best is None:
                return chosen
            _, cost, extra, fresh = cache[best[2]]
            chosen |= extra
            learned |= fresh
            spent += cost
            for component in list(cache):
                stale = not closure[component].isdisjoint(extra) or not needs[component].isdisjoint(fresh)
                if component in chosen or stale:
                    del cache[component]

    @staticmethod
    def _code_reason(step: _CodeStep, dag: DiGraph, steps: Mapping[str, _CodeStep], position: Mapping[str, int],
                     points: Mapping[str, KnowledgePoint]) -> str:
        parts: list[str] = []
        if step.is_target:
            parts.append("学习目标")
        if len(step.members) > 1:
            parts.append(f"{len(step.members)} 个代码单元循环依赖，需联合阅读")
        dependencies = sorted((d for d in dag.successors(step.key) if d in position), key=position.__getitem__)
        if dependencies:
            names = "、".join(steps[d].title for d in dependencies[:3]) + (" 等" if len(dependencies) > 3 else "")
            parts.append(f"在其依赖 {names} 之后阅读")
        else:
            parts.append("不依赖路径中的其他代码，可直接阅读")
        users = sum(1 for d in dag.predecessors(step.key) if d in position)
        if users:
            parts.append(f"被路径中 {users} 个后续步骤依赖")
        if step.needed:
            names = "、".join(points[kid].name for kid in sorted(step.needed & step.knowledge)) or "前置知识"
            parts.append(f"需要掌握 {names}")
        elif step.knowledge:
            parts.append("所需知识均已掌握")
        if step.skim:
            parts.append("难度低，建议略读")
        return "；".join(parts) + "。"
