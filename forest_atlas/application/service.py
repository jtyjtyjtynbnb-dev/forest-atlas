from __future__ import annotations

import json
import platform
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from forest_atlas.adapters.locks import ProjectLock
from forest_atlas.adapters.python_parser import ParserConfig, PythonParser
from forest_atlas.adapters.repository_factory import open_repository
from forest_atlas.application import explain, knowledge
from forest_atlas.application.scope import product_nodes, risk_nodes
from forest_atlas.config.settings import load_rules_config
from forest_atlas.domain.code_graph import apply_workspace
from forest_atlas.domain.difficulty import complexity_percentiles, node_difficulty
from forest_atlas.domain.evaluation import EvaluationReport, evaluate
from forest_atlas.domain.impact import ChangeImpact, ChangeImpactAnalyzer
from forest_atlas.domain.knowledge import map_evidence, merge_catalog, validate_catalog
from forest_atlas.domain.knowledge_base import MAX_ENTRIES, make_entry
from forest_atlas.domain.learning_path import LearningPathPlanner, LearningPlan
from forest_atlas.domain.mapping import MappingEngine
from forest_atlas.domain.models import (
    PARSER_VERSION,
    AtlasError,
    Edge,
    KnowledgePoint,
    MappingDecision,
    MappingResult,
    Node,
    Snapshot,
    Workspace,
    catalog_points,
    digest,
)
from forest_atlas.domain.retrieval import SearchIndex
from forest_atlas.domain.risk import RiskAnalyzer, RiskItem
from forest_atlas.domain.terms import TermSuggestion, mine_terms
from forest_atlas.ports import Progress, Repository

DEFAULT_CATALOG = Path(__file__).parents[1] / "config" / "knowledge.json"


def load_catalog(path: str | Path | None = None) -> dict:
    catalog = json.loads(Path(path or DEFAULT_CATALOG).read_text(encoding="utf-8"))
    validate_catalog(catalog)
    return catalog


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class AtlasView:
    """Everything the UI/CLI needs for one snapshot, derived once and reused by every page."""

    snapshot: Snapshot
    workspace: Workspace
    catalog: dict
    edges: tuple[Edge, ...]
    points: dict[str, KnowledgePoint]
    mappings: tuple[MappingResult, ...]
    decisions: tuple[MappingDecision, ...]
    difficulty: dict[str, float]
    risks: tuple[RiskItem, ...]
    annotations: tuple[dict, ...] = field(default=())

    @property
    def nodes(self) -> tuple[Node, ...]:
        return self.snapshot.nodes

    @property
    def product_nodes(self) -> tuple[Node, ...]:
        return product_nodes(self.snapshot.nodes)

    @property
    def risk_nodes(self) -> tuple[Node, ...]:
        return risk_nodes(self.snapshot.nodes)

    @cached_property
    def by_key(self) -> dict[str, Node]:
        return self.snapshot.by_key

    @cached_property
    def mappings_by_node(self) -> dict[str, tuple[MappingResult, ...]]:
        grouped: dict[str, list[MappingResult]] = {}
        for item in self.mappings:
            grouped.setdefault(item.node_key, []).append(item)
        return {key: tuple(value) for key, value in grouped.items()}

    @cached_property
    def nodes_by_knowledge(self) -> dict[str, tuple[MappingResult, ...]]:
        grouped: dict[str, list[MappingResult]] = {}
        for item in self.mappings:
            grouped.setdefault(item.knowledge_id, []).append(item)
        return {key: tuple(sorted(value, key=lambda m: (-m.confidence, m.node_key))) for key, value in grouped.items()}


class AtlasService:
    """Application facade. UI and CLI call only this class; it wires ports to domain algorithms."""

    def __init__(self, data_dir: str | Path | None = None, database_url: str | None = None,
                 repository: Repository | None = None, catalog_path: str | Path | None = None,
                 rules_path: str | Path | None = None):
        self.data_dir = Path(data_dir or Path.home() / ".forest-atlas").expanduser().resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.repo: Repository = repository or open_repository(database_url, self.data_dir)
        self.catalog = load_catalog(catalog_path)
        self.rules_config = load_rules_config(rules_path)
        self.mapping_engine = MappingEngine(self.rules_config.get("mapping"))
        self.planner = LearningPathPlanner(self.rules_config.get("learning"))
        self.risk_analyzer = RiskAnalyzer(self.rules_config.get("risk"))
        self.impact_analyzer = ChangeImpactAnalyzer(self.rules_config.get("impact"))

    @property
    def storage_label(self) -> str:
        return getattr(self.repo, "label", type(self.repo).__name__)

    def init_project(self, root: str | Path, project_id: str | None = None, name: str | None = None) -> str:
        root = Path(root).expanduser().resolve()
        if not root.is_dir():
            raise AtlasError("invalid_project", "项目目录不存在或不是目录。")
        project_id = project_id or digest(str(root))[:16]
        if any(char in project_id for char in ("/", "\\", "..")) or not project_id.strip():
            raise AtlasError("invalid_project", "项目 ID 只能包含安全的标识字符。")
        self.repo.register_project(project_id, str(root), name or root.name)
        return project_id

    def list_projects(self) -> list[dict]:
        return self.repo.list_projects()

    def delete_project(self, project_id: str) -> None:
        self.repo.delete_project(project_id)

    def analyze(self, project_id: str, progress: Progress | None = None) -> Snapshot:
        project = self.repo.project(project_id)
        with ProjectLock(self.data_dir / "locks", project_id):
            self.repo.recover(project_id)
            run_id = self.repo.begin_run(project_id, PARSER_VERSION, self.catalog["rules_version"], digest(self.catalog))
            try:
                parser_rules = self.rules_config.get("parser", {})
                parser = PythonParser(project["root"], project_id=project_id, config=ParserConfig(
                    max_files=int(parser_rules.get("max_files", 500)),
                    max_file_bytes=int(parser_rules.get("max_file_bytes", 25 * 1024 * 1024)),
                    max_total_bytes=int(parser_rules.get("max_total_bytes", 20 * 1024 * 1024)),
                    excluded_dirs=frozenset(parser_rules.get("excluded_dirs", ())) or ParserConfig().excluded_dirs,
                ))
                result = parser.parse(progress=progress)
                if any(d.code == "unstable_source" for d in result.diagnostics):
                    raise AtlasError("source_changed", "分析期间源码发生变化，请重新分析；旧快照保持不变。")
                if not result.counts.get("parsed"):
                    raise AtlasError("no_sources", "项目中没有可解析的 Python 源码。")
                snapshot = Snapshot(
                    project_id=project_id, analysis_id=run_id, created_at=_now(),
                    runtime_version=platform.python_version(),
                    config={"parser": parser_rules}, catalog=self.catalog,
                    files=result.files, nodes=result.nodes, edges=result.edges,
                    diagnostics=result.diagnostics, evidence=result.evidence,
                    candidates=map_evidence(self.catalog, result.evidence, result.import_environments),
                    counts=result.counts, coverage=result.coverage,
                    import_environments=result.import_environments,
                )
                snapshot.validate()
                self.repo.publish(snapshot)
                return snapshot
            except Exception as exc:
                self.repo.fail_run(project_id, run_id, exc.code if isinstance(exc, AtlasError) else "analysis_failed")
                if isinstance(exc, AtlasError):
                    raise
                raise AtlasError("analysis_failed", "分析未完成，旧快照保持不变。") from exc

    def snapshot(self, project_id: str, analysis_id: str | None = None) -> Snapshot:
        return self.repo.get_snapshot(project_id, analysis_id)

    def list_runs(self, project_id: str) -> list[dict]:
        return self.repo.list_runs(project_id)

    def workspace(self, project_id: str) -> Workspace:
        return Workspace.from_dict(self.repo.load_workspace(project_id))

    def save_workspace(self, project_id: str, workspace: Workspace) -> None:
        self.repo.save_workspace(project_id, workspace.to_dict())

    def decisions(self, snapshot: Snapshot) -> tuple[MappingDecision, ...]:
        rows = self.repo.list_mapping_decisions(snapshot.project_id, snapshot.analysis_id)
        return tuple(
            MappingDecision(row["node_key"], row["knowledge_id"], row["decision"], row["reason"])
            for row in rows if row.get("applicability") in {"current", "stale"}
        )

    def view(self, snapshot: Snapshot, workspace: Workspace | None = None) -> AtlasView:
        """Derive mappings, difficulty and risks. The project knowledge pack is applied here, so
        editing the pack takes effect immediately without re-analysing the source code."""
        workspace = workspace if workspace is not None else self.workspace(snapshot.project_id)
        catalog = merge_catalog(snapshot.catalog, workspace.knowledge_pack)
        edges = apply_workspace(snapshot.nodes, snapshot.edges, workspace)
        points = catalog_points(catalog)
        decisions = tuple(item for item in self.decisions(snapshot) if item.knowledge_id in points)
        mappings = self.mapping_engine.map(snapshot.nodes, edges, snapshot.evidence, catalog, decisions)
        grouped: dict[str, list[MappingResult]] = {}
        for item in mappings:
            grouped.setdefault(item.node_key, []).append(item)
        percentiles = complexity_percentiles(snapshot.nodes)
        difficulty = {
            node.key: node_difficulty(node, grouped.get(node.key, ()), points, percentiles.get(node.key, 0.0))
            for node in snapshot.nodes
        }
        annotations = tuple(self.repo.list_annotations(snapshot.project_id, snapshot.analysis_id))
        annotated = {node.key for node in snapshot.nodes if node.docstring.strip()}
        annotated |= {row["node_key"] for row in annotations if row.get("applicability") == "current"}
        risks = self.risk_analyzer.analyze(risk_nodes(snapshot.nodes), edges, mappings, points, annotated)
        return AtlasView(snapshot, workspace, catalog, edges, points, mappings, decisions, difficulty, risks,
                         annotations)

    def learning_plan(self, view: AtlasView, mastery: Mapping[str, float] | None = None, target: str | None = None,
                      budget_minutes: int | None = None) -> LearningPlan:
        merged = dict(view.workspace.mastery)
        merged.update(mastery or {})
        return self.planner.plan(view.nodes, view.edges, view.points, view.mappings, merged, target,
                                 budget_minutes, view.difficulty)

    def compare(self, project_id: str, baseline_id: str, current_id: str) -> ChangeImpact:
        old, new = self.snapshot(project_id, baseline_id), self.snapshot(project_id, current_id)
        workspace = self.workspace(project_id)
        old_view, new_view = self.view(old, workspace), self.view(new, workspace)
        return self.impact_analyzer.analyze(old, new, old_view.mappings, new_view.mappings)

    def save_annotation(self, view: AtlasView, node_key: str, markdown: str, annotation_id: str | None = None,
                        expected_revision: int | None = None) -> str:
        return self.repo.save_annotation(view.snapshot.project_id, view.snapshot.analysis_id, node_key, markdown,
                                         annotation_id=annotation_id, expected_revision=expected_revision)

    def delete_annotation(self, project_id: str, annotation_id: str) -> None:
        self.repo.delete_annotation(project_id, annotation_id)

    def review_mapping(self, view: AtlasView, node_key: str, knowledge_id: str, decision: str, reason: str) -> str:
        if knowledge_id not in view.points:
            raise AtlasError("invalid_decision", "知识点不存在于当前目录或项目知识包。")
        existing = next((row for row in self.repo.list_mapping_decisions(view.snapshot.project_id, view.snapshot.analysis_id)
                         if row["node_key"] == node_key and row["knowledge_id"] == knowledge_id), None)
        return self.repo.review_decision(
            view.snapshot.project_id, view.snapshot.analysis_id, node_key, knowledge_id, decision, reason,
            decision_id=existing["decision_id"] if existing else None,
            expected_revision=existing["revision"] if existing else None,
        )

    def list_mapping_decisions(self, view: AtlasView) -> list[dict]:
        return self.repo.list_mapping_decisions(view.snapshot.project_id, view.snapshot.analysis_id)

    def delete_mapping_decision(self, project_id: str, decision_id: str) -> None:
        self.repo.delete_mapping_decision(project_id, decision_id)

    def evaluate_mappings(self, view: AtlasView, gold: Iterable[tuple[str, str]]) -> EvaluationReport:
        """Gold pairs use qualified names; predictions are converted to the same identity."""
        names = {node.key: node.qualified_name or node.path for node in view.nodes}
        return evaluate(((names[m.node_key], m.knowledge_id) for m in view.mappings), gold)

    def suggest_terms(self, view: AtlasView, limit: int = 30) -> tuple[TermSuggestion, ...]:
        """Candidate business concepts mined from identifiers, excluding what the catalog already covers."""
        return mine_terms(view.nodes, view.catalog, limit=limit)

    def save_knowledge_pack(self, project_id: str, pack: Mapping) -> Workspace:
        """Validate the pack against the built-in catalog, then persist it in the project workspace."""
        workspace = self.workspace(project_id)
        merge_catalog(self.catalog, pack)
        workspace.knowledge_pack = Workspace.from_dict({"knowledge_pack": dict(pack)}).knowledge_pack
        self.save_workspace(project_id, workspace)
        return workspace

    def explain_node(self, view: AtlasView, node_key: str) -> str:
        """Deterministic, evidence-based explanation for one code unit."""
        return explain.explain_node(view, node_key)

    def knowledge_index(self, view: AtlasView, include_code: bool = True, include_notes: bool = True,
                        include_knowledge: bool = True) -> SearchIndex:
        """Build the local embedding + BM25 index over the project knowledge base and snapshot."""
        return knowledge.knowledge_index(view, include_code, include_notes, include_knowledge)

    def answer_question(self, view: AtlasView, index: SearchIndex, question: str,
                        top_k: int = 6) -> knowledge.KnowledgeAnswer:
        """Retrieve local evidence and return a citation-backed answer."""
        return knowledge.answer_question(view, index, question, top_k)

    def save_knowledge_entry(self, project_id: str, title: str, content: str, source: str = "manual",
                             tags: Iterable[str] = (), node_key: str = "", knowledge_id: str = "",
                             entry_id: str | None = None) -> Workspace:
        """Create or update one knowledge-base entry and return the persisted workspace."""
        workspace = self.workspace(project_id)
        entries = [dict(item) for item in workspace.knowledge_base]
        now = _now()
        if entry_id:
            existing = next((item for item in entries if item.get("id") == entry_id), None)
            if existing is None:
                raise AtlasError("unknown_knowledge", "知识库条目不存在，请刷新后重试。")
            entry = make_entry(title, content, source, tags, node_key, knowledge_id, now, entry_id=entry_id)
            entry["created_at"] = existing.get("created_at") or now
            entries = [entry if item.get("id") == entry_id else item for item in entries]
        else:
            if len(entries) >= MAX_ENTRIES:
                raise AtlasError("knowledge_full", f"知识库最多保存 {MAX_ENTRIES} 条，请先删除一些条目。")
            entry = make_entry(title, content, source, tags, node_key, knowledge_id, now)
            if any(item.get("id") == entry["id"] for item in entries):
                entry["id"] = f"kb-{digest([entry['id'], now, len(entries)])[:12]}"
            entries.append(entry)
        workspace.knowledge_base = entries
        self.save_workspace(project_id, workspace)
        return workspace

    def delete_knowledge_entry(self, project_id: str, entry_id: str) -> Workspace:
        workspace = self.workspace(project_id)
        workspace.knowledge_base = [item for item in workspace.knowledge_base if item.get("id") != entry_id]
        self.save_workspace(project_id, workspace)
        return workspace

    def find_code_answer_entry(self, view: AtlasView, node_key: str) -> dict | None:
        """Return the saved code-answer entry for a node, enabling update instead of duplicates."""
        return next((item for item in view.workspace.knowledge_base
                     if item.get("source") == "code_answer" and item.get("node_key") == node_key), None)

    def promote_term(self, project_id: str, suggestion: TermSuggestion, name: str | None = None,
                     difficulty: int = 2, description: str = "") -> Workspace:
        workspace = self.workspace(project_id)
        pack = {key: list(workspace.knowledge_pack.get(key, [])) for key in ("nodes", "rules", "edges")}
        if any(item.get("id") == suggestion.suggested_id for item in pack["nodes"]):
            return workspace
        words = suggestion.term.split()
        pack["nodes"].append({
            "id": suggestion.suggested_id, "name": name or suggestion.term, "difficulty": difficulty,
            "keywords": [suggestion.term, *words] if len(words) > 1 else [suggestion.term],
            "description": description or f"项目业务概念，出现在 {suggestion.node_count} 个代码单元、{suggestion.file_count} 个文件中。",
        })
        return self.save_knowledge_pack(project_id, pack)

    def mark_progress(self, project_id: str, step_key: str, done: bool) -> Workspace:
        workspace = self.workspace(project_id)
        if done:
            workspace.progress.setdefault(step_key, _now())
        else:
            workspace.progress.pop(step_key, None)
        self.save_workspace(project_id, workspace)
        return workspace

    def onboarding_metrics(self, view: AtlasView, plan: LearningPlan) -> dict:
        """Product-facing numbers for one learner: completion, remaining time, knowledge coverage."""
        done = view.workspace.progress
        total_minutes = sum(step.minutes for step in plan.steps)
        done_steps = [step for step in plan.steps if f"{step.kind}:{step.key}" in done]
        done_minutes = sum(step.minutes for step in done_steps)
        mapped_nodes = {item.node_key for item in view.mappings}
        units = [node for node in view.nodes if node.kind != "module"]
        return {
            "steps_total": len(plan.steps),
            "steps_done": len(done_steps),
            "completion": round(done_minutes / total_minutes, 3) if total_minutes else 0.0,
            "minutes_total": total_minutes,
            "minutes_left": total_minutes - done_minutes,
            "knowledge_coverage": round(sum(node.key in mapped_nodes for node in units) / len(units), 3) if units else 0.0,
            "business_knowledge": len(view.workspace.knowledge_pack.get("nodes", [])),
        }

    def backup(self, destination: str | Path) -> Path:
        return self.repo.backup(destination)
