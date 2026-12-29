"""学习路线 (hero page): mastery editor, target/budget, staged steps with check-in progress."""

from __future__ import annotations

from html import escape

import streamlit as st

from forest_atlas.domain.knowledge import PACK_CATEGORY
from forest_atlas.ui import theme
from forest_atlas.ui.context import BUDGET, TARGET, AppContext
from forest_atlas.ui.views.common import percent, show_error

BUDGETS = (0, 60, 120, 240, 480, 960, 1920)
MAX_SLIDERS = 16
MAX_STEPS_PER_STAGE = 80


def step_key(step) -> str:
    return f"{step.kind}:{step.key}"


def _toggle(service, project_id: str, key: str, widget: str) -> None:
    """Checkbox callback: persist the check-in immediately."""
    try:
        service.mark_progress(project_id, key, bool(st.session_state.get(widget)))
    except Exception as exc:  # noqa: BLE001
        st.session_state["fa_learning_error"] = str(getattr(exc, "message", exc))


def _targets(ctx: AppContext) -> dict[str, str]:
    nodes = sorted((n for n in ctx.view.nodes if n.kind in {"module", "class"}), key=lambda n: (n.path, n.line))
    return {node.key: f"{'模块' if node.kind == 'module' else '类'} · {node.name}" for node in nodes}


def _settings(ctx: AppContext) -> None:
    targets = _targets(ctx)
    options = ["", *targets]
    if st.session_state.get(TARGET) not in options:
        st.session_state[TARGET] = ""
    left, right = st.columns([2, 1])
    left.selectbox("学习目标", options, key=TARGET, format_func=lambda key: targets.get(key, "整个项目"),
                   help="选择你接下来要负责的模块，路线只包含读懂它所需的知识与代码。")
    if st.session_state.get(BUDGET) not in BUDGETS:
        st.session_state[BUDGET] = 0
    right.selectbox("时间预算", BUDGETS, key=BUDGET,
                    format_func=lambda value: "不限" if not value else theme.format_minutes(value),
                    help="预算不足时优先安排最关键的内容，并显示覆盖率。")


def _mastery_editor(ctx: AppContext, plan) -> None:
    points = ctx.view.points
    mastery = dict(ctx.workspace.mastery)
    with st.expander(f"我已掌握的知识 · {sum(v >= 1 for v in mastery.values())} 项", expanded=not mastery):
        st.caption("已掌握的知识会从路线中移除，相关代码改为略读。设置保存在本项目，下次打开仍然有效。")
        with st.form("fa_mastery_form", border=False):
            ordered = sorted(points, key=lambda key: (points[key].category, points[key].difficulty, key))
            chosen = st.multiselect("已完全掌握", ordered, default=[k for k in ordered if mastery.get(k, 0) >= 1],
                                    format_func=lambda key: f"{points[key].name} · {points[key].category}")
            partial = _partial_candidates(ctx, plan, mastery)
            values: dict[str, float] = {}
            if partial:
                st.markdown("**部分掌握（可选）**")
                cols = st.columns(2)
                for index, key in enumerate(partial):
                    start = float(min(0.9, mastery.get(key, 0.0)))
                    values[key] = cols[index % 2].slider(points[key].name, 0.0, 0.9, start, 0.1,
                                                         key=f"fa_mastery_{key}")
            if st.form_submit_button("保存掌握情况", type="primary"):
                _save_mastery(ctx, chosen, values)


def _partial_candidates(ctx: AppContext, plan, mastery: dict[str, float]) -> list[str]:
    keys: list[str] = []
    for step in plan.steps:
        if step.kind == "knowledge" and step.key in ctx.view.points and step.key not in keys:
            keys.append(step.key)
    keys += [key for key, value in mastery.items() if 0 < value < 1 and key not in keys and key in ctx.view.points]
    return keys[:MAX_SLIDERS]


def _save_mastery(ctx: AppContext, chosen: list[str], partial: dict[str, float]) -> None:
    workspace = ctx.service.workspace(ctx.project_id)
    mastery = {key: round(value, 2) for key, value in partial.items() if value > 0}
    mastery.update(dict.fromkeys(chosen, 1.0))
    workspace.mastery = mastery
    try:
        ctx.save_workspace(workspace)
    except Exception as exc:  # noqa: BLE001
        show_error(exc)
        return
    st.rerun()


def _summary(ctx: AppContext, plan) -> None:
    metrics = ctx.service.onboarding_metrics(ctx.view, plan)
    cols = st.columns(4)
    cols[0].metric("完成度", percent(metrics["completion"]))
    cols[1].metric("已打卡", f"{metrics['steps_done']} / {metrics['steps_total']}")
    cols[2].metric("剩余时长", theme.compact_minutes(metrics["minutes_left"]))
    cols[3].metric("路线总时长", theme.compact_minutes(plan.total_minutes))
    st.progress(min(1.0, float(metrics["completion"])), text=f"上手进度 {percent(metrics['completion'])}")
    if plan.truncated:
        st.info(f"受时间预算限制，本路线覆盖了目标所需内容的 {percent(plan.coverage)}。放宽预算可看到完整路线。")
    for warning in plan.warnings:
        st.warning(warning)
    if plan.removed_prerequisites:
        with st.expander(f"为打破循环依赖忽略了 {len(plan.removed_prerequisites)} 条前置关系"):
            st.dataframe([{"前置": ctx.point_name(a), "后续": ctx.point_name(b), "权重": w}
                          for a, b, w in plan.removed_prerequisites], hide_index=True, width="stretch")


def _step_html(ctx: AppContext, step, done: bool) -> str:
    kind = "knowledge" if step.kind == "knowledge" else "code"
    badges = theme.badge("知识" if kind == "knowledge" else "代码", kind)
    if step.skim:
        badges += theme.badge("略读", "skim")
    if any(ctx.view.points.get(k) and ctx.view.points[k].category == PACK_CATEGORY for k in step.knowledge_ids):
        badges += theme.badge("业务", "biz")
    if done:
        badges += theme.badge("已完成", "done")
    meta = [f"约 {step.minutes} 分钟", f"难度 {float(step.difficulty):.1f}"]
    if kind == "code" and step.files:
        meta.append("文件 " + "、".join(step.files[:3]) + (" 等" if len(step.files) > 3 else ""))
    knowledge = [ctx.point_name(k) for k in step.knowledge_ids[:5]]
    if kind == "code" and knowledge:
        meta.append("涉及 " + "、".join(knowledge))
    body = f'<div>{badges}<span class="fa-step-title">{escape(step.title)}</span></div>'
    body += f'<div class="fa-step-meta">{escape(" · ".join(meta))}</div>'
    if step.reason:
        body += f'<div class="fa-step-reason">{escape(step.reason)}</div>'
    return body


def _render_step(ctx: AppContext, step) -> None:
    key = step_key(step)
    done = key in ctx.workspace.progress
    widget = f"fa_step_{ctx.project_id}_{key}"
    if st.session_state.get(widget) != done:
        st.session_state[widget] = done
    with st.container(border=True):
        check, content = st.columns([0.09, 0.91], vertical_alignment="center")
        check.checkbox("完成", key=widget, on_change=_toggle,
                       args=(ctx.service, ctx.project_id, key, widget), help="打卡后自动保存")
        content.markdown(_step_html(ctx, step, done), unsafe_allow_html=True)


def _stages(ctx: AppContext, plan) -> None:
    stages: dict[int, list] = {}
    for step in plan.steps:
        stages.setdefault(step.stage, []).append(step)
    progress = ctx.workspace.progress
    first_open = next((stage for stage, steps in sorted(stages.items())
                       if any(step_key(s) not in progress for s in steps)), None)
    for stage, steps in sorted(stages.items()):
        visible = [s for s in steps if ctx.matches(s.title, s.reason, *s.files,
                                                    *(ctx.point_name(k) for k in s.knowledge_ids))]
        if not visible:
            continue
        name = steps[0].stage_name or f"阶段 {stage}"
        finished = sum(step_key(s) in progress for s in steps)
        minutes = sum(s.minutes for s in steps)
        label = f"阶段 {stage} · {name}　{finished}/{len(steps)} 已完成 · 约 {theme.format_minutes(minutes)}"
        with st.expander(label, expanded=stage == first_open or bool(ctx.query.strip())):
            for step in visible[:MAX_STEPS_PER_STAGE]:
                _render_step(ctx, step)
            if len(visible) > MAX_STEPS_PER_STAGE:
                st.caption(f"本阶段另有 {len(visible) - MAX_STEPS_PER_STAGE} 步，可用全局检索定位。")


def _reset(ctx: AppContext, plan) -> None:
    with st.expander("重置打卡记录"):
        confirm = st.checkbox("确认清空本路线的全部打卡", key="fa_reset_confirm")
        if st.button("清空打卡", disabled=not confirm, key="fa_reset_go"):
            workspace = ctx.service.workspace(ctx.project_id)
            keys = {step_key(step) for step in plan.steps}
            workspace.progress = {k: v for k, v in workspace.progress.items() if k not in keys}
            try:
                ctx.save_workspace(workspace)
            except Exception as exc:  # noqa: BLE001
                show_error(exc)
                return
            for key in keys:
                st.session_state.pop(f"fa_step_{ctx.project_id}_{key}", None)
            st.rerun()


def render(ctx: AppContext) -> None:
    theme.page_header("学习路线", "学习路线",
                      "先补齐前置知识，再按依赖顺序读代码：被依赖的基础代码在前，核心业务在后。完成一步打卡一步。")
    error = st.session_state.pop("fa_learning_error", None)
    if error:
        st.error(f"打卡未保存：{error}")
    _settings(ctx)
    plan = ctx.current_plan()
    _mastery_editor(ctx, plan)
    _summary(ctx, plan)
    if not plan.steps:
        st.success("当前没有需要学习的步骤：你已掌握全部相关知识，或项目尚未映射到知识点。")
        st.caption("可以在「业务知识」页补充项目专属概念，让路线更贴近业务。")
        return
    legend = theme.badge("知识", "knowledge") + "先理解概念　" + theme.badge("代码", "code") + "对照源码阅读　"
    legend += theme.badge("略读", "skim") + "已掌握相关知识，快速浏览即可　" + theme.badge("业务", "biz") + "团队业务知识"
    st.markdown(f'<div class="fa-muted">{legend}</div>', unsafe_allow_html=True)
    _stages(ctx, plan)
    _reset(ctx, plan)
