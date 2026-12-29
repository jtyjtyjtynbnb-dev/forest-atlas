from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field

from forest_atlas.domain.contracts import (
    FINGERPRINT_VERSION,
    NODE_KINDS,
    PARSER_VERSION,
    SNAPSHOT_VERSION,
    AtlasError,
    Candidate,
    Diagnostic,
    Edge,
    Evidence,
    Node,
    SourceFile,
    digest,
    node_key,
)


@dataclass(frozen=True)
class Snapshot:
    project_id: str
    analysis_id: str
    created_at: str
    runtime_version: str
    config: dict
    catalog: dict
    files: tuple[SourceFile, ...]
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    diagnostics: tuple[Diagnostic, ...]
    evidence: tuple[Evidence, ...]
    candidates: tuple[Candidate, ...]
    counts: dict
    coverage: str
    import_environments: dict = field(default_factory=dict)
    parser_version: str = PARSER_VERSION
    fingerprint_version: str = FINGERPRINT_VERSION
    schema_version: int = SNAPSHOT_VERSION

    @property
    def scope_digest(self) -> str:
        return digest([self.config, self.parser_version, self.fingerprint_version, self.catalog])

    @property
    def by_key(self) -> dict[str, Node]:
        return {node.key: node for node in self.nodes}

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Snapshot:
        try:
            value = dict(data)
            for name, model in (("files", SourceFile), ("nodes", Node), ("edges", Edge),
                                ("diagnostics", Diagnostic), ("evidence", Evidence),
                                ("candidates", Candidate)):
                value[name] = tuple(model(**item) for item in value[name])
            result = cls(**value)
            result.validate()
            return result
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise AtlasError("invalid_snapshot", "快照结构或证据校验失败。") from exc

    def validate(self) -> None:
        from forest_atlas.domain.knowledge import validate_catalog

        def require(condition: bool) -> None:
            if not condition:
                raise AtlasError("invalid_snapshot", "快照结构或证据校验失败。")

        require(self.schema_version == SNAPSHOT_VERSION)
        require(self.coverage in {"complete", "partial"})
        validate_catalog(self.catalog)
        files = {f.path: f for f in self.files}
        nodes = self.by_key
        require(len(files) == len(self.files) and len(nodes) == len(self.nodes))
        for source in self.files:
            require(source.path != "" and not source.path.startswith("/"))
            require(".." not in source.path.split("/") and "\\" not in source.path)
            require(source.status in {"parsed", "syntax_error", "encoding_error"})
            if source.status != "encoding_error":
                try:
                    raw = source.text.encode(source.encoding)
                except (LookupError, UnicodeError) as exc:
                    raise AtlasError("invalid_snapshot", "快照编码校验失败。") from exc
                require(hashlib.sha256(raw).hexdigest() == source.raw_sha256)
        for node in self.nodes:
            require(node.path in files and files[node.path].status == "parsed")
            require(node.key == node_key(self.project_id, node.path, node.kind, node.qualified_name))
            require(node.kind in NODE_KINDS)
            require(1 <= node.line <= node.end_line <= max(1, len(files[node.path].text.splitlines())))
            require(node.complexity >= 1 and node.loc >= 0)
            require(node.parent == "" or node.parent in nodes)
        for edge in self.edges:
            require(edge.source in nodes and edge.target in nodes)
            require(edge.kind in {"call", "import", "contains", "inherits"})
            require(edge.path in files and edge.line >= 1)
        for item in self.evidence:
            require(item.node_key in nodes and item.path == nodes[item.node_key].path)
            require(1 <= item.line <= max(1, len(files[item.path].text.splitlines())))
        knowledge = {item["id"] for item in self.catalog["nodes"]}
        rules = {item["id"] for item in self.catalog["rules"]}
        for item in self.candidates:
            require(item.node_key in nodes and item.knowledge_id in knowledge)
            require(item.rule_id in rules and item.status == "candidate")
            require(item.path == nodes[item.node_key].path and item.line >= 1)
        require(self.counts.get("parsed", 0) > 0)
