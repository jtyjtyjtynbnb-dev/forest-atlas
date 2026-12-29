from __future__ import annotations

from forest_atlas.application.scope import is_auxiliary_path, is_test_path, product_nodes, risk_nodes
from forest_atlas.domain.models import Node


def node(path: str, key: str) -> Node:
    return Node(key, path, "function", key, 1, 1, f"fingerprint-{key}")


def test_scope_separates_product_tests_and_auxiliary_code() -> None:
    nodes = [
        node("forest_atlas/domain/models.py", "product"),
        node("tests/test_scope.py", "test"),
        node("example/bookstore/models.py", "example"),
        node("scripts/check.py", "script"),
    ]
    assert [item.key for item in product_nodes(nodes)] == ["product"]
    assert [item.key for item in risk_nodes(nodes)] == ["product", "test"]


def test_scope_path_matching_is_case_insensitive() -> None:
    assert is_test_path("Tests\\test_app.py")
    assert is_auxiliary_path("Example\\bookstore\\models.py")
    assert not is_auxiliary_path("forest_atlas/domain/models.py")
