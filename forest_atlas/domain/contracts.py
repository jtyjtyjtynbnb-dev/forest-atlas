from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

PARSER_VERSION = "python-ast-v2"
FINGERPRINT_VERSION = "ast-dump-v1"
SNAPSHOT_VERSION = 2

NODE_KINDS = frozenset({"module", "class", "function", "async_function"})
EDGE_KINDS = frozenset({"call", "import", "contains", "inherits"})


class AtlasError(Exception):
    """Safe error code/message. Never put raw filesystem or parser exceptions here."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class Applicability(StrEnum):
    CURRENT = "current"
    STALE = "stale"
    ORPHANED = "orphaned"
    UNKNOWN_MISSING = "unknown_missing"


def canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def node_key(project_id: str, path: str, kind: str, qualified_name: str) -> str:
    return digest([project_id, path, kind, qualified_name])


def edge_id(source: str, target: str, kind: str) -> str:
    return f"{source}|{target}|{kind}"


@dataclass(frozen=True)
class SourceFile:
    path: str
    raw_sha256: str
    encoding: str
    text: str
    status: str = "parsed"


@dataclass(frozen=True)
class Node:
    key: str
    path: str
    kind: str
    qualified_name: str
    line: int
    end_line: int
    fingerprint: str
    docstring: str = ""
    branches: int = 0
    decorated: bool = False
    complexity: int = 1
    loc: int = 0
    identifiers: str = ""
    parent: str = ""

    @property
    def name(self) -> str:
        return self.qualified_name or self.path

    @property
    def short_name(self) -> str:
        return self.qualified_name.rsplit(".", 1)[-1] if self.qualified_name else self.path


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    kind: str
    path: str
    line: int
    context: str = "body"
    method: str = PARSER_VERSION
    confidence: str = "static_binding"

    @property
    def id(self) -> str:
        return edge_id(self.source, self.target, self.kind)


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    code: str
    message: str
    node_key: str = ""


@dataclass(frozen=True)
class Evidence:
    node_key: str
    path: str
    line: int
    predicate: str
    value: str
    context: str = "body"


@dataclass(frozen=True)
class Candidate:
    node_key: str
    knowledge_id: str
    rule_id: str
    rule_fingerprint: str
    line: int
    path: str
    reason: str
    status: str = "candidate"


@dataclass(frozen=True)
class KnowledgePoint:
    id: str
    name: str
    category: str
    difficulty: int
    description: str = ""
    keywords: tuple[str, ...] = ()
    estimated_minutes: int = 30
    prerequisites: tuple[str, ...] = ()


def catalog_prerequisites(catalog: Mapping) -> list[tuple[str, str, float]]:
    """Confirmed prerequisite edges as (prerequisite_id, dependent_id, weight)."""
    return [
        (item["prerequisite_id"], item["dependent_id"], float(item.get("weight", 1.0)))
        for item in catalog.get("edges", ())
        if item.get("status") == "confirmed"
    ]


def catalog_points(catalog: Mapping) -> dict[str, KnowledgePoint]:
    prerequisites: dict[str, list[str]] = {}
    for prerequisite, dependent, _ in catalog_prerequisites(catalog):
        prerequisites.setdefault(dependent, []).append(prerequisite)
    points: dict[str, KnowledgePoint] = {}
    for item in catalog.get("nodes", ()):
        difficulty = int(item["difficulty"])
        points[item["id"]] = KnowledgePoint(
            id=item["id"], name=item["name"], category=item["category"], difficulty=difficulty,
            description=item.get("description", ""), keywords=tuple(item.get("keywords", ())),
            estimated_minutes=int(item.get("estimated_minutes", difficulty * 20)),
            prerequisites=tuple(sorted(prerequisites.get(item["id"], ()))),
        )
    return points


@dataclass(frozen=True)
class MappingSignal:
    kind: str
    score: float
    detail: str
    path: str = ""
    line: int = 0


@dataclass(frozen=True)
class MappingResult:
    node_key: str
    knowledge_id: str
    confidence: float
    signals: tuple[MappingSignal, ...] = ()
    origin: str = "automatic"


@dataclass(frozen=True)
class MappingDecision:
    node_key: str
    knowledge_id: str
    decision: str
    reason: str
    confidence: float = 0.9
