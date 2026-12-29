"""代码图谱: layered interactive graph, node detail, manual edges and annotations."""

from __future__ import annotations

import streamlit as st

from forest_atlas.domain.models import edge_id
from forest_atlas.ui import graph_view, theme
from forest_atlas.ui.context import AppContext, bump_revision
from forest_atlas.ui.views.common import show_error, signal_text

MODES = {"overview": "模块概览", "symbols": "全部符号", "focus": "聚焦节点及邻居"}
FOCUS = "fa_graph_focus"
SNIPPET_LINES = 80


def _node_options(ctx: AppContext) -> list[str]:
    nodes = sorted(ctx.view.product_nodes, key=lambda n: (n.path, n.line, n.qualified_name))
    return [node.key for node in nodes]


def _graph(ctx: AppContext, options: list[str]) -> None:
    left, middle, right = st.columns([2.8, 2.6, 1])
    mode = left.segmented_control("视图", list(MODES), format_func=MODES.get, default="overview",
                                  key="fa_graph_mode") or "overview"
    focus, depth, limit = None, 1, 400
    if mode == "focus":
        if st.session_state.get(FOCUS) not in options:
            st.session_state[FOCUS] = _default_focus(ctx, options)
        focus = middle.selectbox("聚焦节点", options, key=FOCUS, format_func=ctx.node_label)
        depth = right.number_input("邻居层数", 1, 3, 1, key="fa_graph_depth")
    else:
        limit = right.number_input("最多节点", 20, 400, 120, step=20, key="fa_graph_limit")
    data = ctx.memo(("graph", mode, focus, int(depth), limit, ctx.query),
                    lambda: graph_view.code_graph(ctx.view, mode, focus, "" if mode == "focus" else ctx.query,
                                                  limit, int(depth)))
    if not data.nodes:
        st.info("没有匹配的节点。试试切换到「全部符号」或清空全局检索。")
        return
    graph_view.show(data, 560)
    st.caption("布局：按依赖分层，箭头从依赖方指向被依赖方（调用方 → 被调用方，子类 → 基类）；"
               "颜色区分类型，圆点大小表示重要度，右上角红/黄点表示风险。")


def _default_focus(ctx: AppContext, options: list[str]) -> str:
    risky = [item.node_key for item in sorted(ctx.view.risks, key=lambda r: (-r.score, r.node_key))]
    return next((key for key in risky if key in options), options[0])


def _knowledge_table(ctx: AppContext, key: str) -> None:
    mappings = ctx.view.mappings_by_node.get(key, ())
    if not mappings:
        st.caption("没有达到阈值的知识映射。没有映射不代表不需要知识，可在「映射」页人工确认。")
        return
    rows = []
    for item in mappings:
        signals = "；".join(signal_text(s) for s in item.signals[:4])
        rows.append({"知识点": ctx.point_name(item.knowledge_id), "置信度": round(item.confidence, 2),
                     "来源": item.origin, "信号": signals})
    st.dataframe(rows, hide_index=True, width="stretch")


def _source(ctx: AppContext, node) -> None:
    source = next((f for f in ctx.snapshot.files if f.path == node.path), None)
    if source is None:
        return
    lines = source.text.splitlines()[node.line - 1:node.end_line]
    more = len(lines) > SNIPPET_LINES
    with st.expander(f"源码 · {node.path}:{node.line}-{node.end_line}"):
        st.code("\n".join(lines[:SNIPPET_LINES]) + ("\n# …" if more else ""), language="python",
                line_numbers=True)


def _detail(ctx: AppContext, options: list[str]) -> str:
    st.markdown("#### 节点详情")
    if st.session_state.get("fa_detail_node") not in options:
        st.session_state["fa_detail_node"] = st.session_state.get(FOCUS) or _default_focus(ctx, options)
    key = st.selectbox("选择代码单元", options, key="fa_detail_node", format_func=ctx.node_label)
    node = ctx.view.by_key[key]
    risk = next((item for item in ctx.view.risks if item.node_key == key), None)
    cols = st.columns(4)
    cols[0].metric("阅读难度", f"{ctx.view.difficulty.get(key, 1.0):.1f} / 5")
    cols[1].metric("圈复杂度", node.complexity)
    cols[2].metric("代码行数", node.loc)
    cols[3].metric("风险", f"{theme.level_label(risk.level)} · {risk.score:.2f}" if risk else "—")
    if node.docstring:
        st.caption(node.docstring.strip().splitlines()[0])
    _knowledge_table(ctx, key)
    if risk and risk.factors:
        with st.expander("风险因素"):
            st.dataframe([{"因素": f.label, "得分": round(f.score, 2), "说明": f.detail}
                          for f in sorted(risk.factors, key=lambda f: -f.score)], hide_index=True, width="stretch")
            if risk.recommendation:
                st.caption(f"建议：{risk.recommendation}")
    _source(ctx, node)
    from forest_atlas.ui.views.knowledge import render_code_answer

    render_code_answer(ctx, key, prefix="fa_cm")
    return key


def _annotations(ctx: AppContext, key: str) -> None:
    rows = [row for row in ctx.view.annotations if row.get("node_key") == key]
    st.markdown("#### 团队备注")
    for row in rows:
        with st.container(border=True):
            st.markdown(row.get("markdown", ""))
            stale = "" if row.get("applicability") == "current" else " · 代码已变化，请复核"
            st.caption(f"{row.get('actor', '')} · {str(row.get('updated_at', ''))[:16].replace('T', ' ')}{stale}")
            if st.button("删除备注", key=f"fa_note_del_{row['annotation_id']}"):
                try:
                    ctx.service.delete_annotation(ctx.project_id, row["annotation_id"])
                except Exception as exc:  # noqa: BLE001
                    show_error(exc)
                else:
                    bump_revision()
                    st.rerun()
    with st.form(f"fa_note_form_{key}", clear_on_submit=True, border=False):
        text = st.text_area("添加备注（支持 Markdown）", placeholder="例如：这里的重试逻辑依赖支付网关回调，修改前先看 pay.py。")
        if st.form_submit_button("保存备注") and text.strip():
            try:
                ctx.service.save_annotation(ctx.view, key, text.strip())
            except Exception as exc:  # noqa: BLE001
                show_error(exc)
            else:
                bump_revision()
                st.rerun()


def _edges(ctx: AppContext, options: list[str], key: str) -> None:
    workspace = ctx.workspace
    with st.expander(f"人工修正关系 · 补充 {len(workspace.manual_edges)} 条 · 隐藏 {len(workspace.disabled_edges)} 条"):
        st.caption("静态分析识别不到动态调用或配置注入。可以补充关系，或隐藏误判的自动关系；学习路线与风险会随之更新。")
        with st.form("fa_edge_add", border=False):
            left, right, kind_col = st.columns([3, 3, 1])
            source = left.selectbox("起点（依赖方）", options, index=options.index(key), format_func=ctx.node_label)
            target = right.selectbox("终点（被依赖方）", options, format_func=ctx.node_label)
            kind = kind_col.selectbox("类型", ["call", "import"], format_func={"call": "调用", "import": "导入"}.get)
            reason = st.text_input("说明", placeholder="例如：通过配置注册的回调")
            if st.form_submit_button("添加关系", type="primary"):
                _add_edge(ctx, source, target, kind, reason)
        if workspace.manual_edges:
            labels = [f"{ctx.node_label(e['source'])} → {ctx.node_label(e['target'])}（{e['kind']}）"
                      for e in workspace.manual_edges]
            drop = st.multiselect("删除人工关系", range(len(labels)), format_func=lambda i: labels[i])
            if st.button("删除所选人工关系", disabled=not drop, key="fa_edge_drop"):
                workspace = ctx.service.workspace(ctx.project_id)
                workspace.manual_edges = [e for i, e in enumerate(workspace.manual_edges) if i not in set(drop)]
                _save(ctx, workspace)
        automatic = [e for e in ctx.snapshot.edges if e.kind != "contains" and key in (e.source, e.target)]
        disabled = set(workspace.disabled_edges)
        labels = {e.id: f"{ctx.node_label(e.source)} → {ctx.node_label(e.target)}（{e.kind}）" for e in automatic}
        if labels:
            hidden = st.multiselect("隐藏当前节点的自动关系", list(labels), default=[k for k in labels if k in disabled],
                                    format_func=labels.get, key=f"fa_edge_hidden_{key}")
            if st.button("保存隐藏设置", key="fa_edge_hide_go"):
                workspace = ctx.service.workspace(ctx.project_id)
                keep = [item for item in workspace.disabled_edges if item not in labels]
                workspace.disabled_edges = keep + list(hidden)
                _save(ctx, workspace)
        if disabled and st.button("恢复全部隐藏关系", key="fa_edge_restore"):
            workspace = ctx.service.workspace(ctx.project_id)
            workspace.disabled_edges = []
            _save(ctx, workspace)


def _add_edge(ctx: AppContext, source: str, target: str, kind: str, reason: str) -> None:
    if source == target:
        st.error("起点和终点不能相同。")
        return
    workspace = ctx.service.workspace(ctx.project_id)
    if any(edge_id(e["source"], e["target"], e["kind"]) == edge_id(source, target, kind) for e in workspace.manual_edges):
        st.info("这条关系已存在。")
        return
    workspace.manual_edges.append({"source": source, "target": target, "kind": kind,
                                   "reason": reason.strip() or "人工补充"})
    _save(ctx, workspace)


def _save(ctx: AppContext, workspace) -> None:
    try:
        ctx.save_workspace(workspace)
    except Exception as exc:  # noqa: BLE001
        show_error(exc)
        return
    st.rerun()


def render(ctx: AppContext) -> None:
    theme.page_header("代码图谱", "代码图谱", "从模块全貌到单个函数：看清谁依赖谁，定位核心与高风险代码。")
    options = _node_options(ctx)
    if not options:
        st.info("没有可显示的代码单元。")
        return
    _graph(ctx, options)
    st.divider()
    key = _detail(ctx, options)
    left, right = st.columns([1, 1], gap="large")
    with left:
        _annotations(ctx, key)
    with right:
        st.markdown("#### 关系修正")
        _edges(ctx, options, key)
