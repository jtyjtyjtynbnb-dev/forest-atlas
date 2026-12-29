"""Per-rerun state shared by every page, plus the caches that keep reruns fast."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

import streamlit as st

from forest_atlas.domain.models import digest

VIEW_CACHE = "fa_view_cache"
PLAN_CACHE = "fa_plan_cache"
MEMO_CACHE = "fa_memo_cache"
REVISION = "fa_revision"
TARGET = "fa_target"
BUDGET = "fa_budget"
PLAN_CACHE_SIZE = 16


def revision() -> int:
    return int(st.session_state.get(REVISION, 0))


def bump_revision() -> None:
    """Call after any write that changes derived data outside the workspace (annotations, decisions)."""
    st.session_state[REVISION] = revision() + 1


def _structural_digest(workspace: Any) -> str:
    """Only fields that change mappings/edges/risks. Progress and mastery never invalidate the view."""
    data = workspace.to_dict()
    return digest({key: data.get(key) for key in ("manual_edges", "disabled_edges", "knowledge_pack")})


def load_view(service: Any, snapshot: Any, workspace: Any) -> tuple[Any, tuple]:
    """Compute ``service.view`` at most once per (analysis, structural workspace, decisions, revision)."""
    decisions = service.decisions(snapshot)
    key = (snapshot.project_id, snapshot.analysis_id, _structural_digest(workspace),
           digest([dataclasses.astuple(item) for item in decisions]), revision())
    cached = st.session_state.get(VIEW_CACHE)
    if cached and cached[0] == key:
        view = cached[1]
        if view.workspace.to_dict() != workspace.to_dict():
            view = dataclasses.replace(view, workspace=workspace)
            st.session_state[VIEW_CACHE] = (key, view)
        return view, key
    view = service.view(snapshot, workspace)
    st.session_state[VIEW_CACHE] = (key, view)
    st.session_state[PLAN_CACHE] = {}
    st.session_state[MEMO_CACHE] = {}
    return view, key


@dataclass
class AppContext:
    service: Any
    project: dict
    snapshot: Any
    workspace: Any
    view: Any
    view_key: tuple
    query: str = ""
    runs: list[dict] = field(default_factory=list)
    storage_label: str = ""

    @property
    def project_id(self) -> str:
        return self.project["project_id"]

    @property
    def project_name(self) -> str:
        return self.project.get("name") or self.project_id

    def plan(self, mastery: dict[str, float] | None = None, target: str | None = None,
             budget_minutes: int | None = None) -> Any:
        """Memoised learning plan; the key includes the persisted mastery so saving it re-plans."""
        merged = dict(self.workspace.mastery)
        merged.update(mastery or {})
        key = (self.view_key, tuple(sorted(merged.items())), target, budget_minutes)
        cache = st.session_state.setdefault(PLAN_CACHE, {})
        if key not in cache:
            if len(cache) >= PLAN_CACHE_SIZE:
                cache.pop(next(iter(cache)))
            cache[key] = self.service.learning_plan(self.view, mastery, target, budget_minutes)
        return cache[key]

    def current_plan(self) -> Any:
        """The plan the learner configured on the learning page (target and budget persist per session)."""
        target = st.session_state.get(TARGET) or None
        if target and target not in self.view.by_key and target not in self.view.points:
            target = None
        budget = st.session_state.get(BUDGET) or None
        return self.plan(target=target, budget_minutes=int(budget) if budget else None)

    def memo(self, name: str, factory):
        """Cache any derived value for the lifetime of the current view."""
        cache = st.session_state.setdefault(MEMO_CACHE, {})
        if name not in cache:
            cache[name] = factory()
        return cache[name]

    def save_workspace(self, workspace: Any) -> None:
        self.service.save_workspace(self.project_id, workspace)
        self.workspace = workspace

    def matches(self, *texts: object) -> bool:
        needle = self.query.strip().lower()
        return not needle or any(needle in str(text).lower() for text in texts if text)

    def node_label(self, key: str) -> str:
        node = self.view.by_key.get(key)
        return f"{node.name} · {node.path}:{node.line}" if node else key[:12]

    def point_name(self, knowledge_id: str) -> str:
        point = self.view.points.get(knowledge_id)
        return point.name if point else knowledge_id
