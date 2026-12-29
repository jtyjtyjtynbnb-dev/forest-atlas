from __future__ import annotations

import pytest

from forest_atlas.domain.knowledge import merge_catalog
from forest_atlas.domain.models import AtlasError, Node, Workspace, node_key
from forest_atlas.domain.terms import mine_terms

BASE = {
    "schema_version": 2, "rules_version": "v1",
    "nodes": [{"id": "caching", "name": "缓存", "category": "存储", "difficulty": 2, "keywords": ["cache"]}],
    "rules": [], "edges": [],
}


def unit(name: str, path: str, identifiers: str) -> Node:
    return Node(node_key("p", path, "function", name), path, "function", name, 1, 5, name, identifiers=identifiers)


def test_mining_surfaces_business_terms_and_skips_generic_or_covered_words():
    nodes = [
        unit("create_refund", "shop/refund.py", "create_refund order refund_amount coupon cache"),
        unit("approve_refund", "shop/refund.py", "approve_refund refund reviewer cache"),
        unit("apply_coupon", "shop/coupon.py", "apply_coupon coupon order discount_rate"),
        unit("ship_order", "shop/shipment.py", "ship_order order shipment carrier"),
        unit("track_shipment", "shop/shipment.py", "track_shipment shipment carrier"),
        unit("load_config", "shop/util.py", "load_config config path"),
        unit("test_refund", "tests/test_refund.py", "refund refund refund"),
    ]
    terms = {item.term: item for item in mine_terms(nodes, BASE, min_df=2, max_df=0.9)}
    assert {"refund", "coupon", "shipment", "carrier", "order"} <= set(terms)
    assert "cache" not in terms and "config" not in terms and "load" not in terms
    assert terms["refund"].suggested_id == "biz-refund"
    assert terms["coupon"].file_count == 2 and "apply_coupon" in terms["coupon"].examples


def test_merge_catalog_overlays_pack_and_validates():
    pack = {
        "nodes": [{"id": "biz-refund", "name": "退款流程", "keywords": ["refund", "退款"]}],
        "edges": [{"prerequisite_id": "caching", "dependent_id": "biz-refund", "weight": 0.5}],
    }
    merged = merge_catalog(BASE, pack)
    point = next(item for item in merged["nodes"] if item["id"] == "biz-refund")
    assert point["category"] == "项目业务知识" and point["difficulty"] == 2
    assert merged["edges"][-1]["status"] == "confirmed" and merged["rules_version"].startswith("v1+pack-")
    assert merge_catalog(BASE, {}) is BASE
    with pytest.raises(AtlasError):
        merge_catalog(BASE, {"nodes": [{"id": "caching", "name": "重复"}]})
    with pytest.raises(AtlasError):
        merge_catalog(BASE, {"edges": [{"prerequisite_id": "caching", "dependent_id": "missing"}]})


def test_workspace_round_trips_pack_and_progress():
    workspace = Workspace(mastery={"caching": 1.0}, knowledge_pack={"nodes": [{"id": "biz-a", "name": "A"}]},
                          progress={"knowledge:caching": "2026-09-27"})
    restored = Workspace.from_dict(workspace.to_dict())
    assert restored == workspace
    with pytest.raises(AtlasError):
        Workspace.from_dict({"knowledge_pack": {"nodes": "bad"}})
