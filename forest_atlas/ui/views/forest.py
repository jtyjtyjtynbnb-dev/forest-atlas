"""知识森林: prerequisite graph and filterable knowledge table with mapped code."""

from __future__ import annotations

import streamlit as st

from forest_atlas.domain.knowledge import PACK_CATEGORY
from forest_atlas.ui import graph_view, theme
from forest_atlas.ui.context import AppContext

BUSINESS = PACK_CATEGORY


def _filters(ctx: AppContext) -> list[str]:
    points = ctx.view.points
    categories = sorted({point.category for point in points.values()})
    left, middle, right = st.columns([2, 1.2, 1.2])
    chosen = left.multiselect("分类", categories, placeholder="全部分类", key="fa_forest_categories")
    scope = middle.segmented_control("范围", ["used", "all"], default="used", key="fa_forest_scope",
                                     format_func={"used": "项目用到的", "all": "全部目录"}.get) or "used"
    low, high = right.slider("难度", 1, 5, (1, 5), key="fa_forest_difficulty")
    used = set(ctx.view.nodes_by_knowledge)
    keys = []
    for key, point in points.items():
        if scope == "used" and key not in used and point.category != BUSINESS:
            continue
        if chosen and point.category not in chosen:
            continue
        if not low <= point.difficulty <= high:
            continue
        if not ctx.matches(point.name, point.id, point.category, point.description, *point.keywords):
            continue
        keys.append(key)
    return sorted(keys)


def _with_prerequisites(ctx: AppContext, keys: list[str]) -> list[str]:
    """Add transitive prerequisites so every visible tree has its roots."""
    result, stack = set(keys), list(keys)
    while stack:
        point = ctx.view.points.get(stack.pop())
        for item in point.prerequisites if point else ():
            if item not in result:
                result.add(item)
                stack.append(item)
    return sorted(result)


def _table(ctx: AppContext, keys: list[str]) -> None:
    points = ctx.view.points
    rows = []
    for key in sorted(keys, key=lambda k: (points[k].category != BUSINESS, points[k].category, points[k].difficulty, k)):
        point = points[key]
        mapped = ctx.view.nodes_by_knowledge.get(key, ())
        rows.append({
            "知识点": point.name, "分类": point.category, "业务": "是" if point.category == BUSINESS else "",
            "难度": point.difficulty, "建议时长": f"{point.estimated_minutes} 分钟",
            "前置": "、".join(ctx.point_name(p) for p in point.prerequisites), "关联代码": len(mapped),
            "掌握度": f"{ctx.workspace.mastery.get(key, 0):.0%}" if key in ctx.workspace.mastery else "",
        })
    st.dataframe(rows, hide_index=True, width="stretch")


def _mapped_code(ctx: AppContext, keys: list[str]) -> None:
    points = ctx.view.points
    options = [key for key in keys if ctx.view.nodes_by_knowledge.get(key)]
    if not options:
        st.caption("所选知识点没有关联代码。")
        return
    key = st.selectbox("查看知识点对应的代码", options, key="fa_forest_pick",
                       format_func=lambda k: f"{points[k].name} · {len(ctx.view.nodes_by_knowledge[k])} 处")
    point = points[key]
    if point.description:
        st.caption(point.description)
    rows = []
    for item in ctx.view.nodes_by_knowledge[key][:200]:
        node = ctx.view.by_key.get(item.node_key)
        if node is None:
            continue
        rows.append({"代码": node.name, "位置": f"{node.path}:{node.line}", "置信度": round(item.confidence, 2),
                     "来源": item.origin, "难度": ctx.view.difficulty.get(node.key, 1.0)})
    st.dataframe(rows, hide_index=True, width="stretch")


def render(ctx: AppContext) -> None:
    theme.page_header("知识森林", "知识森林",
                      "项目涉及的知识及其前置关系：从左侧的基础知识出发，逐层走向右侧的高阶与业务知识。")
    keys = _filters(ctx)
    if not keys:
        st.info("没有符合筛选条件的知识点。")
        return
    shown = _with_prerequisites(ctx, keys)
    data = ctx.memo(("forest", tuple(shown)), lambda: graph_view.knowledge_graph(ctx.view, shown))
    graph_view.show(data, 520)
    business = sum(ctx.view.points[k].category == BUSINESS for k in keys)
    st.caption(f"{len(keys)} 个知识点（含 {business} 个团队业务知识，橙色标识）；为保持树形完整，额外显示了 "
               f"{len(shown) - len(keys)} 个前置知识。")
    _table(ctx, keys)
    _mapped_code(ctx, keys)
