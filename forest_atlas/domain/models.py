"""Backward-compatible exports for domain contracts.

New code should import the smallest contract module it needs. This module remains
as the stable compatibility surface for existing adapters, tests and integrations.
"""

from forest_atlas.domain.contracts import (
    EDGE_KINDS,
    FINGERPRINT_VERSION,
    NODE_KINDS,
    PARSER_VERSION,
    SNAPSHOT_VERSION,
    Applicability,
    AtlasError,
    Candidate,
    Diagnostic,
    Edge,
    Evidence,
    KnowledgePoint,
    MappingDecision,
    MappingResult,
    MappingSignal,
    Node,
    SourceFile,
    canonical,
    catalog_points,
    catalog_prerequisites,
    digest,
    edge_id,
    node_key,
)
from forest_atlas.domain.snapshot import Snapshot
from forest_atlas.domain.workspace import Workspace

__all__ = [
    "EDGE_KINDS",
    "FINGERPRINT_VERSION",
    "NODE_KINDS",
    "PARSER_VERSION",
    "SNAPSHOT_VERSION",
    "Applicability",
    "AtlasError",
    "Candidate",
    "Diagnostic",
    "Edge",
    "Evidence",
    "KnowledgePoint",
    "MappingDecision",
    "MappingResult",
    "MappingSignal",
    "Node",
    "Snapshot",
    "SourceFile",
    "Workspace",
    "canonical",
    "catalog_points",
    "catalog_prerequisites",
    "digest",
    "edge_id",
    "node_key",
]
