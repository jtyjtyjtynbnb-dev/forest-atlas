from __future__ import annotations

import pytest

from forest_atlas.domain.impact import ChangeImpactAnalyzer
from forest_atlas.domain.models import AtlasError, Edge, MappingResult, Node, Snapshot, node_key

CATALOG = {"schema_version": 2, "rules_version": "t", "nodes": [], "rules": [], "edges": []}


def make_node(name: str, fingerprint: str = "", path: str = "pkg/a.py") -> Node:
    return Node(node_key("p", path, "function", name), path, "function", name, 1, 2, fingerprint or name)


def snapshot(analysis_id: str, nodes: list[Node], edges: list[tuple[Node, Node]], project: str = "p") -> Snapshot:
    return Snapshot(project, analysis_id, "t", "3.12", {}, CATALOG, (), tuple(nodes),
                    tuple(Edge(a.key, b.key, "call", a.path, 1) for a, b in edges), (), (), (), {"parsed": 1},
                    "complete")


def test_diff_detects_added_deleted_modified_and_moved():
    a, b, gone = make_node("a"), make_node("b"), make_node("gone")
    old_move = make_node("mover", "same-ast", "pkg/old.py")
    new_move = make_node("mover", "same-ast", "pkg/new.py")
    fresh = make_node("fresh")
    old = snapshot("s1", [a, b, gone, old_move], [])
    new = snapshot("s2", [a, make_node("b", "changed"), new_move, fresh], [])
    kinds = {(c.kind, c.name) for c in ChangeImpactAnalyzer().analyze(old, new).changes}
    assert kinds == {("modified", "b"), ("deleted", "gone"), ("moved", "mover"), ("added", "fresh")}


def test_decayed_max_product_propagation_and_tests():
    core, mid, top, far = make_node("core"), make_node("mid"), make_node("top"), make_node("far")
    test = make_node("test_top", path="tests/test_top.py")
    edges = [(mid, core), (top, mid), (far, top), (test, top)]
    old = snapshot("s1", [core, mid, top, far, test], edges)
    changed = make_node("core", "v2")
    new = snapshot("s2", [changed, mid, top, far, test], edges)
    impact = ChangeImpactAnalyzer({"decay": 0.5, "max_depth": 3}).analyze(old, new)
    scores = {item.name: (item.distance, item.score) for item in impact.impacted}
    assert scores["mid"] == (1, 1.0) and scores["top"] == (2, 0.5)
    assert scores["far"] == (3, 0.25) and scores["test_top"] == (3, 0.25)
    assert [item.name for item in impact.tests] == ["test_top"]
    assert all(item.via == "core" for item in impact.impacted)
    shallow = ChangeImpactAnalyzer({"decay": 0.5, "max_depth": 1}).analyze(old, new)
    assert [item.name for item in shallow.impacted] == ["mid"]


def test_deleted_node_impacts_its_former_callers():
    lib, user = make_node("lib"), make_node("user")
    old = snapshot("s1", [lib, user], [(user, lib)])
    new = snapshot("s2", [user], [])
    impact = ChangeImpactAnalyzer().analyze(old, new)
    assert [(item.name, item.via) for item in impact.impacted] == [("user", "lib")]


def test_knowledge_reviews_for_changed_and_remapped_nodes():
    a, b = make_node("a"), make_node("b")
    old = snapshot("s1", [a, b], [])
    new = snapshot("s2", [make_node("a", "v2"), b], [])
    reviews = ChangeImpactAnalyzer().analyze(
        old, new, [MappingResult(a.key, "k1", 0.9), MappingResult(b.key, "k2", 0.9)],
        [MappingResult(a.key, "k1", 0.9), MappingResult(b.key, "k3", 0.8)]).reviews
    assert {(r.knowledge_id, r.node_key) for r in reviews} == {("k1", a.key), ("k2", b.key), ("k3", b.key)}


def test_project_mismatch_is_rejected():
    with pytest.raises(AtlasError):
        ChangeImpactAnalyzer().analyze(snapshot("s1", [], []), snapshot("s2", [], [], project="q"))
