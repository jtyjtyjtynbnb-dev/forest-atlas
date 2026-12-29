"""Dependency-free directed graph algorithms used by every domain module.

All algorithms are deterministic: ties are broken by node id so the same
input graph always yields the same order, components and scores.
"""

from __future__ import annotations

import heapq
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass


class CycleError(ValueError):
    def __init__(self, cycle: list[str]):
        self.cycle = cycle
        super().__init__(" → ".join(cycle))


class DiGraph:
    """Simple weighted digraph. Parallel edges collapse to the maximum weight."""

    def __init__(self, nodes: Iterable[str] = (), edges: Iterable[tuple] = ()) -> None:
        self._succ: dict[str, dict[str, float]] = {}
        self._pred: dict[str, dict[str, float]] = {}
        for node in nodes:
            self.add_node(node)
        for edge in edges:
            self.add_edge(edge[0], edge[1], float(edge[2]) if len(edge) > 2 else 1.0)

    def add_node(self, node: str) -> None:
        if node not in self._succ:
            self._succ[node] = {}
            self._pred[node] = {}

    def add_edge(self, source: str, target: str, weight: float = 1.0) -> None:
        self.add_node(source)
        self.add_node(target)
        value = max(weight, self._succ[source].get(target, float("-inf")))
        self._succ[source][target] = value
        self._pred[target][source] = value

    def remove_edge(self, source: str, target: str) -> None:
        self._succ.get(source, {}).pop(target, None)
        self._pred.get(target, {}).pop(source, None)

    def __contains__(self, node: object) -> bool:
        return node in self._succ

    def __len__(self) -> int:
        return len(self._succ)

    def __iter__(self):
        return iter(self._succ)

    @property
    def nodes(self) -> list[str]:
        return list(self._succ)

    def edges(self) -> list[tuple[str, str, float]]:
        return [(source, target, weight) for source, targets in self._succ.items() for target, weight in targets.items()]

    def has_edge(self, source: str, target: str) -> bool:
        return target in self._succ.get(source, {})

    def weight(self, source: str, target: str) -> float:
        return self._succ[source][target]

    def successors(self, node: str) -> list[str]:
        return list(self._succ[node])

    def predecessors(self, node: str) -> list[str]:
        return list(self._pred[node])

    def out_weights(self, node: str) -> Mapping[str, float]:
        return self._succ[node]

    def in_degree(self, node: str) -> int:
        return len(self._pred[node])

    def out_degree(self, node: str) -> int:
        return len(self._succ[node])

    def copy(self) -> DiGraph:
        return DiGraph(self.nodes, self.edges())

    def subgraph(self, keep: Iterable[str]) -> DiGraph:
        selected = [node for node in keep if node in self._succ]
        members = set(selected)
        return DiGraph(selected, ((s, t, w) for s, t, w in self.edges() if s in members and t in members))

    def reversed(self) -> DiGraph:
        return DiGraph(self.nodes, ((t, s, w) for s, t, w in self.edges()))


def strongly_connected_components(graph: DiGraph) -> list[tuple[str, ...]]:
    """Iterative Tarjan. Components are returned in topological order (sources first)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[tuple[str, ...]] = []
    counter = 0
    for root in sorted(graph.nodes):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(sorted(graph.successors(root))))]
        while work:
            node, successors = work[-1]
            advanced = False
            for successor in successors:
                if successor not in index:
                    index[successor] = low[successor] = counter
                    counter += 1
                    stack.append(successor)
                    on_stack.add(successor)
                    work.append((successor, iter(sorted(graph.successors(successor)))))
                    advanced = True
                    break
                if successor in on_stack:
                    low[node] = min(low[node], index[successor])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                result.append(tuple(sorted(component)))
    result.reverse()
    return result


@dataclass(frozen=True)
class Condensation:
    """DAG of strongly connected components. Component id = smallest member id."""

    graph: DiGraph
    components: dict[str, tuple[str, ...]]
    membership: dict[str, str]

    def is_cyclic(self, component: str, original: DiGraph) -> bool:
        members = self.components[component]
        return len(members) > 1 or original.has_edge(members[0], members[0])


def condensation(graph: DiGraph) -> Condensation:
    components: dict[str, tuple[str, ...]] = {}
    membership: dict[str, str] = {}
    for component in strongly_connected_components(graph):
        component_id = component[0]
        components[component_id] = component
        for member in component:
            membership[member] = component_id
    dag = DiGraph(components)
    for source, target, weight in graph.edges():
        a, b = membership[source], membership[target]
        if a != b:
            dag.add_edge(a, b, weight)
    return Condensation(dag, components, membership)


def find_cycle(graph: DiGraph) -> list[str] | None:
    """Return one cycle as [a, b, ..., a], or None when the graph is acyclic."""
    color: dict[str, int] = {}
    parent: dict[str, str] = {}
    for root in sorted(graph.nodes):
        if color.get(root):
            continue
        color[root] = 1
        stack = [(root, iter(sorted(graph.successors(root))))]
        while stack:
            node, successors = stack[-1]
            for successor in successors:
                state = color.get(successor, 0)
                if state == 0:
                    color[successor] = 1
                    parent[successor] = node
                    stack.append((successor, iter(sorted(graph.successors(successor)))))
                    break
                if state == 1:
                    path = [node]
                    current = node
                    while current != successor:
                        current = parent[current]
                        path.append(current)
                    path.reverse()
                    return path + [successor]
            else:
                color[node] = 2
                stack.pop()
    return None


def topological_order(graph: DiGraph, key: Callable[[str], object] | None = None) -> list[str]:
    """Kahn's algorithm with a priority queue: among ready nodes the smallest key goes first."""
    rank = key or (lambda node: node)
    remaining = {node: graph.in_degree(node) for node in graph.nodes}
    ready = [(rank(node), node) for node, degree in remaining.items() if degree == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        _, node = heapq.heappop(ready)
        order.append(node)
        for successor in graph.successors(node):
            remaining[successor] -= 1
            if remaining[successor] == 0:
                heapq.heappush(ready, (rank(successor), successor))
    if len(order) != len(graph):
        blocked = graph.subgraph(node for node, degree in remaining.items() if degree > 0)
        raise CycleError(find_cycle(blocked) or sorted(blocked.nodes))
    return order


def _eades_order(graph: DiGraph) -> list[str]:
    """Eades–Lin–Smyth greedy vertex sequence using weighted degree difference."""
    remaining = set(graph.nodes)
    left: list[str] = []
    right: list[str] = []
    while remaining:
        changed = True
        while changed:
            changed = False
            sinks = sorted(n for n in remaining if not any(s in remaining for s in graph.successors(n)))
            for node in sinks:
                right.append(node)
                remaining.discard(node)
                changed = True
            sources = sorted(n for n in remaining if not any(p in remaining for p in graph.predecessors(n)))
            for node in sources:
                left.append(node)
                remaining.discard(node)
                changed = True
        if remaining:
            def delta(node: str) -> float:
                out = sum(w for s, w in graph.out_weights(node).items() if s in remaining)
                inn = sum(graph.weight(p, node) for p in graph.predecessors(node) if p in remaining)
                return out - inn

            best = max(sorted(remaining), key=delta)
            left.append(best)
            remaining.discard(best)
    return left + right[::-1]


def feedback_arc_set(graph: DiGraph) -> list[tuple[str, str, float]]:
    """Heuristic minimum-weight feedback arc set (the exact problem is NP-hard).

    Each strongly connected component is linearised with Eades–Lin–Smyth; arcs
    pointing backwards in that order are removed. Removing the returned arcs
    always leaves an acyclic graph, and light arcs are preferred for removal.
    """
    removed: list[tuple[str, str, float]] = []
    for component in strongly_connected_components(graph):
        for node in component:
            if graph.has_edge(node, node):
                removed.append((node, node, graph.weight(node, node)))
        if len(component) == 1:
            continue
        sub = graph.subgraph(component)
        for node in component:
            sub.remove_edge(node, node)
        position = {node: index for index, node in enumerate(_eades_order(sub))}
        removed.extend((s, t, w) for s, t, w in sub.edges() if position[s] > position[t])
    return sorted(removed, key=lambda item: (item[0], item[1]))


def break_cycles(graph: DiGraph) -> tuple[DiGraph, list[tuple[str, str, float]]]:
    acyclic = graph.copy()
    removed = feedback_arc_set(graph)
    for source, target, _ in removed:
        acyclic.remove_edge(source, target)
    return acyclic, removed


def dag_levels(graph: DiGraph) -> dict[str, int]:
    """Longest-path level from any source (ASAP schedule). Requires an acyclic graph."""
    level = {node: 0 for node in graph.nodes}
    for node in topological_order(graph):
        for successor in graph.successors(node):
            level[successor] = max(level[successor], level[node] + 1)
    return level


def bfs_distances(graph: DiGraph, sources: Iterable[str], *, reverse: bool = False,
                  max_depth: int | None = None) -> dict[str, int]:
    """Hop distance from the nearest source (sources are distance 0)."""
    distance: dict[str, int] = {}
    queue: deque[str] = deque()
    for source in sorted(set(sources)):
        if source in graph:
            distance[source] = 0
            queue.append(source)
    while queue:
        node = queue.popleft()
        if max_depth is not None and distance[node] >= max_depth:
            continue
        neighbours = graph.predecessors(node) if reverse else graph.successors(node)
        for neighbour in sorted(neighbours):
            if neighbour not in distance:
                distance[neighbour] = distance[node] + 1
                queue.append(neighbour)
    return distance


def descendants(graph: DiGraph, node: str) -> set[str]:
    return set(bfs_distances(graph, [node])) - {node}


def ancestors(graph: DiGraph, node: str) -> set[str]:
    return set(bfs_distances(graph, [node], reverse=True)) - {node}


def pagerank(graph: DiGraph, damping: float = 0.85, personalization: Mapping[str, float] | None = None,
             weighted: bool = True, tol: float = 1e-10, max_iter: int = 200) -> dict[str, float]:
    """Power-iteration PageRank with dangling-node redistribution and optional personalization."""
    nodes = sorted(graph.nodes)
    count = len(nodes)
    if count == 0:
        return {}
    teleport = {node: 1.0 / count for node in nodes}
    if personalization:
        total = sum(max(0.0, float(personalization.get(node, 0.0))) for node in nodes)
        if total > 0:
            teleport = {node: max(0.0, float(personalization.get(node, 0.0))) / total for node in nodes}
    out_total = {
        node: sum(graph.out_weights(node).values()) if weighted else float(graph.out_degree(node))
        for node in nodes
    }
    rank = {node: 1.0 / count for node in nodes}
    for _ in range(max_iter):
        dangling = sum(rank[node] for node in nodes if out_total[node] <= 0)
        updated = {node: (1.0 - damping) * teleport[node] + damping * dangling * teleport[node] for node in nodes}
        for node in nodes:
            if out_total[node] <= 0:
                continue
            share = damping * rank[node] / out_total[node]
            for successor, weight in graph.out_weights(node).items():
                updated[successor] += share * (weight if weighted else 1.0)
        error = sum(abs(updated[node] - rank[node]) for node in nodes)
        rank = updated
        if error < count * tol:
            break
    return rank


def betweenness_centrality(graph: DiGraph, normalized: bool = True, sample: int | None = None) -> dict[str, float]:
    """Brandes' algorithm (unweighted). ``sample`` uses every k-th source for large graphs."""
    nodes = sorted(graph.nodes)
    count = len(nodes)
    score = dict.fromkeys(nodes, 0.0)
    sources = nodes
    if sample is not None and 0 < sample < count:
        step = count / sample
        sources = [nodes[int(index * step)] for index in range(sample)]
    for source in sources:
        stack: list[str] = []
        predecessors: dict[str, list[str]] = {node: [] for node in nodes}
        paths = dict.fromkeys(nodes, 0.0)
        paths[source] = 1.0
        distance = {source: 0}
        queue: deque[str] = deque([source])
        while queue:
            node = queue.popleft()
            stack.append(node)
            for successor in graph.successors(node):
                if successor not in distance:
                    distance[successor] = distance[node] + 1
                    queue.append(successor)
                if distance[successor] == distance[node] + 1:
                    paths[successor] += paths[node]
                    predecessors[successor].append(node)
        dependency = dict.fromkeys(nodes, 0.0)
        while stack:
            node = stack.pop()
            for predecessor in predecessors[node]:
                dependency[predecessor] += paths[predecessor] / paths[node] * (1.0 + dependency[node])
            if node != source:
                score[node] += dependency[node]
    scale = count / len(sources) if sources and len(sources) < count else 1.0
    if normalized and count > 2:
        scale /= (count - 1) * (count - 2)
    return {node: value * scale for node, value in score.items()}
