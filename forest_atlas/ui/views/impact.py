"""变更影响: compare two succeeded analyses — changes, impacted code, tests and knowledge reviews."""

from __future__ import annotations

from collections import Counter

import streamlit as st

from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext
from forest_atlas.ui.views.common import run_label, show_error

CHANGE_LABELS = {"added": "新增", "deleted": "删除", "modified": "修改", "moved": "移动"}
IMPACT = "fa_impact_result"


def compute(ctx: AppContext, baseline: str, current: str):
    """Cached comparison (also used by the export page)."""
    cache = st.session_state.setdefault(IMPACT, {})
    key = (ctx.project_id, baseline, current, ctx.view_key[2:])
    if key not in cache:
        cache.clear()
        cache[key] = ctx.service.compare(ctx.project_id, baseline, current)
    return cache[key]


def latest_impact(ctx: AppContext):
    """Impact of the two most recent succeeded runs, if already computed this session."""
    for key, value in st.session_state.get(IMPACT, {}).items():
        if key[0] == ctx.project_id:
            return value
    return None


def _changes(ctx: AppContext, impact) -> None:
    counts = Counter(change.kind for change in impact.changes)
    cols = st.columns(4)
    cols[0].metric("代码变更", len(impact.changes),
                   help=" · ".join(f"{CHANGE_LABELS.get(k, k)} {v}" for k, v in sorted(counts.items())))
    cols[1].metric("受影响代码", len(impact.impacted))
    cols[2].metric("建议回归测试", len(impact.tests))
    cols[3].metric("需复核知识映射", len(impact.reviews))
    if impact.scope_changed:
        st.warning("两次分析的范围、解析器或知识目录不同，差异中可能包含非代码因素。")
    st.markdown("#### 变更清单")
    if not impact.changes:
        st.caption("两次分析之间没有代码结构变化。")
        return
    st.dataframe([{"类型": CHANGE_LABELS.get(c.kind, c.kind), "代码": c.name, "文件": c.path}
                  for c in impact.changes if ctx.matches(c.name, c.path)], hide_index=True, width="stretch")


def _impacted(ctx: AppContext, impact) -> None:
    left, right = st.columns([1.5, 1], gap="large")
    with left:
        st.markdown("#### 受影响代码")
        st.caption("沿依赖关系反向传播，距离越远影响越弱；影响分为路径权重的衰减乘积。")
        rows = [{"代码": i.name, "文件": i.path, "距离": i.distance, "影响分": i.score, "传播路径": i.via}
                for i in impact.impacted if not i.is_test and ctx.matches(i.name, i.path)]
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch",
                         column_config={"影响分": st.column_config.ProgressColumn("影响分", min_value=0.0, max_value=1.0,
                                                                                format="%.2f")})
        else:
            st.caption("没有受影响的下游代码。")
    with right:
        st.markdown("#### 建议回归测试")
        if impact.tests:
            st.dataframe([{"测试": t.name, "文件": t.path, "距离": t.distance} for t in impact.tests],
                         hide_index=True, width="stretch")
        else:
            st.caption("没有找到覆盖变更的测试，建议补充。")
    st.markdown("#### 需要复核的知识映射")
    if impact.reviews:
        st.dataframe([{"知识点": ctx.point_name(r.knowledge_id), "代码": ctx.node_label(r.node_key), "原因": r.reason}
                      for r in impact.reviews], hide_index=True, width="stretch")
    else:
        st.caption("知识映射没有受到变更影响。")


def render(ctx: AppContext) -> None:
    theme.page_header("变更影响", "变更影响", "对比两次分析：改了什么、会波及哪些代码、该跑哪些测试、哪些知识要复核。")
    runs = [run for run in ctx.runs if run.get("status") == "succeeded"]
    if len(runs) < 2:
        st.info("需要至少两次成功的分析才能对比。修改代码后，在左侧点击「重新分析」，再回到这里查看影响。")
        return
    ids = [run["analysis_id"] for run in runs]
    labels = {run["analysis_id"]: run_label(run) for run in runs}
    left, right = st.columns(2)
    baseline = left.selectbox("基线（旧）", ids, index=1, format_func=labels.get, key="fa_impact_base")
    current = right.selectbox("当前（新）", ids, index=0, format_func=labels.get, key="fa_impact_current")
    if baseline == current:
        st.warning("请选择两次不同的分析。")
        return
    try:
        impact = compute(ctx, baseline, current)
    except Exception as exc:  # noqa: BLE001
        show_error(exc, "对比失败：")
        return
    _changes(ctx, impact)
    _impacted(ctx, impact)
