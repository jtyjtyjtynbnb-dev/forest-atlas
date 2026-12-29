"""风险: structural risk list with level filter, factor breakdown and recommendations."""

from __future__ import annotations

from collections import Counter

import streamlit as st

from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext

LEVELS = ("high", "medium", "low")
MAX_DETAILS = 30


def render(ctx: AppContext) -> None:
    theme.page_header("风险", "风险热点", "综合影响半径、中心性、复杂度、知识难度、测试与文档缺口的多因子评分。修改这些代码前请格外小心。")
    risks = sorted(ctx.view.risks, key=lambda item: (-item.score, item.node_key))
    if not risks:
        st.success("未发现需要关注的结构风险。")
        return
    counts = Counter(item.level for item in risks)
    cols = st.columns(3)
    for col, level in zip(cols, LEVELS, strict=True):
        col.metric(f"{theme.level_label(level)}风险", counts.get(level, 0))
    chosen = st.segmented_control("等级", list(LEVELS), selection_mode="multi", default=["high", "medium"],
                                  format_func=lambda level: f"{theme.level_label(level)}风险", key="fa_risk_levels")
    chosen = chosen or list(LEVELS)
    items = [item for item in risks if item.level in chosen
             and ctx.matches(item.name, item.path, item.recommendation, *(f.label for f in item.factors))]
    if not items:
        st.info("没有符合筛选条件的风险项。")
        return
    st.dataframe([{
        "等级": theme.level_label(item.level), "代码": item.name, "位置": f"{item.path}:{item.line}",
        "分数": item.score, "主要因素": "、".join(f.label for f in sorted(item.factors, key=lambda f: -f.score)[:3]),
        "建议": item.recommendation,
    } for item in items], hide_index=True, width="stretch",
        column_config={"分数": st.column_config.ProgressColumn("分数", min_value=0.0, max_value=1.0, format="%.2f")})
    st.markdown("#### 因素明细")
    for item in items[:MAX_DETAILS]:
        title = f"{theme.level_label(item.level)} · {item.score:.2f} · {item.name}"
        with st.expander(title):
            st.markdown(theme.badge(f"{theme.level_label(item.level)}风险", item.level)
                        + f'<span class="fa-muted">{_escape(item.path)}:{item.line}</span>', unsafe_allow_html=True)
            if item.factors:
                st.bar_chart({"得分": {f.label: round(f.score, 3) for f in item.factors}},
                             color=theme.LEVEL_COLORS.get(item.level, theme.PRIMARY), height=200, horizontal=True)
                st.dataframe([{"因素": f.label, "原始值": round(f.value, 3), "得分": round(f.score, 3), "说明": f.detail}
                              for f in sorted(item.factors, key=lambda f: -f.score)], hide_index=True, width="stretch")
            if item.recommendation:
                st.info(f"建议：{item.recommendation}")
    if len(items) > MAX_DETAILS:
        st.caption(f"仅展开前 {MAX_DETAILS} 项明细，其余见上方表格。")


def _escape(text: str) -> str:
    from html import escape

    return escape(str(text))
