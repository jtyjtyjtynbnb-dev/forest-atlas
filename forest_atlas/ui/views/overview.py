"""概览: onboarding metrics, code statistics, top risks and knowledge distributions."""

from __future__ import annotations

from collections import Counter
from html import escape

import streamlit as st

from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext
from forest_atlas.ui.views.common import percent

KIND_LABELS = {"module": "模块", "class": "类", "function": "函数", "async_function": "异步函数"}


def _onboarding(ctx: AppContext) -> dict:
    plan = ctx.current_plan()
    metrics = ctx.service.onboarding_metrics(ctx.view, plan)
    cols = st.columns(4)
    cols[0].metric("学习完成度", percent(metrics["completion"]),
                   help=f"已完成 {metrics['steps_done']} / {metrics['steps_total']} 步（按时长加权）")
    cols[1].metric("剩余学习时长", theme.compact_minutes(metrics["minutes_left"]),
                   help=f"整条路线约 {theme.format_minutes(metrics['minutes_total'])}")
    cols[2].metric("知识覆盖率", percent(metrics["knowledge_coverage"]), help="已关联到至少一个知识点的代码单元占比")
    cols[3].metric("业务知识条目", metrics["business_knowledge"], help="团队在「业务知识」页沉淀的项目专属概念")
    st.progress(min(1.0, float(metrics["completion"])), text=f"上手进度 {percent(metrics['completion'])}")
    _next_step(ctx, plan)
    return metrics


def _next_step(ctx: AppContext, plan) -> None:
    done = ctx.workspace.progress
    upcoming = next((step for step in plan.steps if f"{step.kind}:{step.key}" not in done), None)
    if upcoming is None:
        if plan.steps:
            theme.callout("<b>路线已全部完成。</b> 可以去「风险」页了解修改代码前需要注意的热点。")
        else:
            theme.callout("<b>暂无学习步骤。</b> 在「业务知识」页补充项目概念，或在「学习路线」调整已掌握的知识。")
        return
    kind = "knowledge" if upcoming.kind == "knowledge" else "code"
    theme.callout(f"<b>下一步</b>　{theme.badge('知识' if kind == 'knowledge' else '代码', kind)}"
                  f"{escape(upcoming.title)} · 约 {upcoming.minutes} 分钟 — 前往「学习路线」打卡")
    st.button("开始学习", type="primary", key="overview_go_learning", on_click=go_to, args=("学习路线",))


def go_to(page: str) -> None:
    """Button callback: switch the navigation radio before it is re-created."""
    st.session_state["fa_nav"] = page


def _knowledge_assets(ctx: AppContext) -> None:
    entries = ctx.workspace.knowledge_base
    answers = sum(entry.get("source") == "code_answer" for entry in entries)
    questions = sum(entry.get("source") == "qa_answer" for entry in entries)
    st.markdown("#### 知识资产")
    theme.stat_cards([
        ("知识库条目", str(len(entries)), "代码解答、问答与团队资料"),
        ("代码解答", str(answers), "已留档的本地代码解释"),
        ("问答沉淀", str(questions), "检索后选择加入知识库的回答"),
        ("人工复核", str(len(ctx.view.decisions)), "确认或排除的映射决定"),
    ])
    if entries:
        recent = sorted(entries, key=lambda item: str(item.get("updated_at", "")), reverse=True)[:3]
        st.caption("最近沉淀：" + " · ".join(entry.get("title", "未命名") for entry in recent))
    st.button("打开知识库", key="overview_go_knowledge", on_click=go_to, args=("知识库",))


def _code_stats(ctx: AppContext) -> None:
    counts = ctx.snapshot.counts
    call_sites = counts.get("call_sites", 0)
    resolved = counts.get("resolved_calls", 0)
    external = counts.get("external_calls", 0)
    kinds = Counter(node.kind for node in ctx.view.nodes)
    st.markdown("#### 代码规模")
    cols = st.columns(5)
    cols[0].metric("Python 文件", counts.get("parsed", len(ctx.snapshot.files)))
    cols[1].metric("代码单元", len(ctx.view.nodes),
                   help=" · ".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in sorted(kinds.items())))
    cols[2].metric("依赖关系", sum(edge.kind != "contains" for edge in ctx.view.edges))
    cols[3].metric("项目内调用解析率", percent(resolved / call_sites) if call_sites else "—",
                   help=f"{resolved} / {call_sites} 处调用已定位到项目内定义；另有 {external} 处调用外部库")
    cols[4].metric("分析覆盖", "完整" if ctx.snapshot.coverage == "complete" else "部分",
                   help="「部分」表示有文件因语法/编码错误或数量限制未被解析，详见下方诊断")


def _top_risks(ctx: AppContext) -> None:
    st.markdown("#### 风险热点")
    risks = sorted(ctx.view.risks, key=lambda item: (-item.score, item.node_key))[:5]
    if not risks:
        st.caption("未发现需要关注的结构风险。")
        return
    st.dataframe([{
        "等级": theme.level_label(item.level), "代码": item.name, "位置": f"{item.path}:{item.line}",
        "分数": round(item.score, 2), "建议": item.recommendation,
    } for item in risks], hide_index=True, width="stretch")


def _bar_chart(values: dict[str, int], color: str) -> None:
    st.vega_lite_chart(
        [{"label": label, "value": value} for label, value in values.items()],
        {
            "mark": {"type": "bar", "color": color},
            "encoding": {
                "x": {
                    "field": "label",
                    "type": "nominal",
                    "sort": None,
                    "axis": {"labelAngle": 0, "labelAlign": "center"},
                },
                "y": {"field": "value", "type": "quantitative", "title": None},
            },
        },
        height=240,
        width="stretch",
    )


def _distributions(ctx: AppContext) -> None:
    used = {item.knowledge_id for item in ctx.view.mappings}
    points = [ctx.view.points[key] for key in used if key in ctx.view.points]
    left, right = st.columns(2)
    with left:
        st.markdown("#### 知识分类分布")
        if points:
            category = Counter(point.category for point in points)
            _bar_chart(dict(sorted(category.items())), theme.PRIMARY)
        else:
            st.caption("还没有映射到知识点的代码。")
    with right:
        st.markdown("#### 代码阅读难度分布")
        values = [ctx.view.difficulty.get(node.key, 1.0) for node in ctx.view.nodes if node.kind != "module"]
        if values:
            bands = Counter(min(5, max(1, int(value))) for value in values)
            _bar_chart({f"{level} 级": bands.get(level, 0) for level in range(1, 6)}, "#D97706")
        else:
            st.caption("没有可评估难度的代码单元。")


def _diagnostics(ctx: AppContext) -> None:
    diagnostics = ctx.snapshot.diagnostics
    with st.expander(f"解析诊断 · {len(diagnostics)} 条"):
        st.caption("静态分析只展示能确定的关系；动态调用、语法错误或超出限制的文件会记录在这里。")
        if not diagnostics:
            st.write("没有解析诊断。")
            return
        rows = [{"类型": d.code, "位置": f"{d.path}:{d.line}" if d.path else "全局", "说明": d.message}
                for d in diagnostics if ctx.matches(d.code, d.path, d.message)]
        st.dataframe(rows[:500], hide_index=True, width="stretch")


def render(ctx: AppContext) -> None:
    theme.page_header("概览", "概览", "新成员的上手进度与项目全貌。")
    _onboarding(ctx)
    st.divider()
    _knowledge_assets(ctx)
    st.divider()
    _code_stats(ctx)
    left, right = st.columns([1.3, 1], gap="large")
    with left:
        _top_risks(ctx)
    with right:
        st.markdown("#### 覆盖情况")
        units = [node for node in ctx.view.nodes if node.kind != "module"]
        mapped = {item.node_key for item in ctx.view.mappings}
        st.write(f"- 代码单元已关联知识：{sum(n.key in mapped for n in units)} / {len(units)}")
        st.write(f"- 项目用到的知识点：{len({m.knowledge_id for m in ctx.view.mappings})} / {len(ctx.view.points)}")
        st.write(f"- 人工映射决定：{len(ctx.view.decisions)} 条 · 备注：{len(ctx.view.annotations)} 条")
        st.write(f"- 知识库：{len(ctx.workspace.knowledge_base)} 条（含代码解答与问答沉淀）")
    _distributions(ctx)
    _diagnostics(ctx)
