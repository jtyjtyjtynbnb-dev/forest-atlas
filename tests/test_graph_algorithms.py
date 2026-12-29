from __future__ import annotations

import pytest

from forest_atlas.domain.graph import (
    CycleError,
    DiGraph,
    betweenness_centrality,
    break_cycles,
    condensation,
    dag_levels,
    feedback_arc_set,
    find_cycle,
    pagerank,
    strongly_connected_components,
    topological_order,
)


def test_scc_is_topologically_ordered_and_condensation_is_acyclic():
    graph = DiGraph("abcde", [("a", "b"), ("b", "c"), ("c", "b"), ("c", "d"), ("e", "e")])
    components = strongly_connected_components(graph)
    assert ("b", "c") in components and ("e",) in components
    order = [c[0] for c in components]
    assert order.index("a") < order.index("b") < order.index("d")
    cond = condensation(graph)
    assert cond.membership["c"] == "b"
    assert find_cycle(cond.graph) is None
    assert cond.is_cyclic("b", graph) and cond.is_cyclic("e", graph) and not cond.is_cyclic("a", graph)


def test_priority_topological_order_and_cycle_error():
    graph = DiGraph("abcd", [("a", "d"), ("b", "d"), ("c", "d")])
    assert topological_order(graph, key=lambda n: {"a": 3, "b": 1, "c": 2, "d": 0}[n]) == ["b", "c", "a", "d"]
    with pytest.raises(CycleError) as info:
        topological_order(DiGraph("xy", [("x", "y"), ("y", "x")]))
    assert info.value.cycle[0] == info.value.cycle[-1]


def test_feedback_arc_set_prefers_light_edges_and_leaves_dag():
    graph = DiGraph("abc", [("a", "b", 1.0), ("b", "c", 1.0), ("c", "a", 0.1), ("a", "a", 0.5)])
    removed = feedback_arc_set(graph)
    assert ("c", "a", 0.1) in removed and ("a", "a", 0.5) in removed
    assert all(edge[:2] != ("a", "b") for edge in removed)
    acyclic, _ = break_cycles(graph)
    assert find_cycle(acyclic) is None
    assert dag_levels(acyclic) == {"a": 0, "b": 1, "c": 2}


def test_pagerank_matches_known_values_and_sums_to_one():
    graph = DiGraph("abc", [("a", "b"), ("b", "c"), ("c", "a"), ("a", "c")])
    rank = pagerank(graph)
    assert sum(rank.values()) == pytest.approx(1.0)
    assert rank["c"] > rank["b"]
    assert rank["a"] == pytest.approx(0.3878, abs=1e-3)


def test_betweenness_of_path_middle():
    graph = DiGraph("abc", [("a", "b"), ("b", "c")])
    score = betweenness_centrality(graph)
    assert score["b"] == pytest.approx(0.5) and score["a"] == 0 and score["c"] == 0
