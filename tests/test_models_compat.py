from __future__ import annotations

from forest_atlas.domain.contracts import Edge, Node
from forest_atlas.domain.models import Edge as LegacyEdge
from forest_atlas.domain.models import Node as LegacyNode
from forest_atlas.domain.models import Snapshot as LegacySnapshot
from forest_atlas.domain.models import Workspace as LegacyWorkspace
from forest_atlas.domain.snapshot import Snapshot
from forest_atlas.domain.workspace import Workspace


def test_legacy_models_module_reexports_split_contracts() -> None:
    assert LegacyNode is Node
    assert LegacyEdge is Edge
    assert LegacySnapshot is Snapshot
    assert LegacyWorkspace is Workspace
