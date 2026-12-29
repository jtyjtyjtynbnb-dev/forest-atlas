"""Project scope projections used by application-facing views."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from forest_atlas.domain.models import Node

AUXILIARY_ROOTS = frozenset({
    "benchmark", "benchmarks", "demo", "demos", "example", "examples", "script", "scripts",
})
TEST_ROOTS = frozenset({"test", "tests"})


def path_parts(path: str) -> tuple[str, ...]:
    return tuple(part.casefold() for part in path.replace("\\", "/").split("/") if part)


def is_test_path(path: str) -> bool:
    parts = path_parts(path)
    filename = parts[-1] if parts else ""
    return bool(parts and (any(part in TEST_ROOTS for part in parts[:-1])
                           or filename.startswith("test_") or filename.endswith("_test.py")))


def is_auxiliary_path(path: str) -> bool:
    parts = path_parts(path)
    return bool(parts and parts[0] in AUXILIARY_ROOTS)


def product_nodes(nodes: Sequence[Node]) -> tuple[Node, ...]:
    """Return production nodes while retaining tests for separate coverage calculations."""
    return tuple(node for node in nodes if not is_auxiliary_path(node.path) and not is_test_path(node.path))


def risk_nodes(nodes: Sequence[Node]) -> tuple[Node, ...]:
    """Return production and test nodes, excluding demo and script code from risk ranking."""
    return tuple(node for node in nodes if not is_auxiliary_path(node.path))


def keys(nodes: Iterable[Node]) -> frozenset[str]:
    return frozenset(node.key for node in nodes)
