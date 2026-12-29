"""映射: mapping table with signals, human confirm/reject/undo, and precision/recall evaluation."""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext, bump_revision
from forest_atlas.ui.views.common import show_error, signal_text

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE_GOLD = ROOT / "tests" / "data" / "example_gold.json"
ORIGINS = {"automatic": "自动", "propagated": "传播", "manual": "人工"}
MAX_ROWS = 1000


def _rows(ctx: AppContext, origins: list[str], minimum: float) -> list[dict]:
    rows = []
    for item in ctx.view.mappings:
        node = ctx.view.by_key.get(item.node_key)
        if node is None or item.origin not in origins or item.confidence < minimum:
            continue
        name = ctx.point_name(item.knowledge_id)
        if not ctx.matches(node.name, node.path, name, item.knowledge_id):
            continue
        rows.append({
            "代码": node.name, "位置": f"{node.path}:{node.line}", "知识点": name, "置信度": round(item.confidence, 2),
            "来源": ORIGINS.get(item.origin, item.origin),
            "信号": "；".join(signal_text(s) for s in item.signals[:4]),
        })
    return rows


def _table(ctx: AppContext) -> None:
    left, right = st.columns([2, 1])
    origins = left.multiselect("来源", list(ORIGINS), default=list(ORIGINS), format_func=ORIGINS.get,
                               key="fa_map_origins")
    minimum = right.slider("最低置信度", 0.0, 1.0, 0.0, 0.05, key="fa_map_min")
    rows = _rows(ctx, origins, minimum)
    st.caption(f"共 {len(rows)} 条映射" + (f"，显示前 {MAX_ROWS} 条" if len(rows) > MAX_ROWS else "")
               + "。信号：规则＝命中具体语法证据，词法＝标识符与知识关键词匹配，传播＝由下级代码汇总，人工＝人工确认。")
    st.dataframe(rows[:MAX_ROWS], hide_index=True, width="stretch",
                 column_config={"置信度": st.column_config.ProgressColumn("置信度", min_value=0.0, max_value=1.0,
                                                                         format="%.2f")})


def _review(ctx: AppContext) -> None:
    st.markdown("#### 人工复核")
    st.caption("确认的映射会强制保留，排除的会强制剔除；重新分析后仍然有效（代码变化时会提示复核）。")
    nodes = sorted((n for n in ctx.view.nodes if ctx.matches(n.name, n.path)), key=lambda n: (n.path, n.line))
    if not nodes:
        st.caption("没有匹配的代码单元。")
        return
    points = ctx.view.points
    with st.form("fa_review_form", border=False):
        left, right = st.columns(2)
        node_key = left.selectbox("代码单元", [n.key for n in nodes], format_func=ctx.node_label)
        ordered = sorted(points, key=lambda k: (points[k].category, k))
        knowledge_id = right.selectbox("知识点", ordered, format_func=lambda k: f"{points[k].name} · {points[k].category}")
        decision = st.radio("决定", ["confirmed", "rejected"], horizontal=True,
                            format_func={"confirmed": "确认相关", "rejected": "排除误判"}.get)
        reason = st.text_input("理由 *", placeholder="例如：这里只是日志，不涉及异常处理")
        if st.form_submit_button("提交复核", type="primary"):
            if not reason.strip():
                st.error("请填写理由，方便团队理解这条决定。")
            else:
                _submit(ctx, node_key, knowledge_id, decision, reason.strip())


def _submit(ctx: AppContext, node_key: str, knowledge_id: str, decision: str, reason: str) -> None:
    try:
        ctx.service.review_mapping(ctx.view, node_key, knowledge_id, decision, reason)
    except Exception as exc:  # noqa: BLE001
        show_error(exc)
        return
    bump_revision()
    st.session_state["fa_flash"] = "复核已保存，映射已更新。"
    st.rerun()


def _decisions(ctx: AppContext) -> None:
    try:
        rows = ctx.service.list_mapping_decisions(ctx.view)
    except Exception as exc:  # noqa: BLE001
        show_error(exc)
        return
    if not rows:
        return
    with st.expander(f"复核记录 · {len(rows)} 条"):
        for row in rows:
            cols = st.columns([5, 1], vertical_alignment="center")
            label = "确认" if row.get("decision") == "confirmed" else "排除"
            stale = "" if row.get("applicability") == "current" else f" · {row.get('applicability')}"
            cols[0].markdown(f"**{label}** {ctx.node_label(row['node_key'])} → {ctx.point_name(row['knowledge_id'])}  \n"
                             f"<span class='fa-muted'>{_escape(row.get('reason', ''))}{stale}</span>",
                             unsafe_allow_html=True)
            if cols[1].button("撤销", key=f"fa_decision_undo_{row['decision_id']}"):
                try:
                    ctx.service.delete_mapping_decision(ctx.project_id, row["decision_id"])
                except Exception as exc:  # noqa: BLE001
                    show_error(exc)
                else:
                    bump_revision()
                    st.rerun()


def _escape(text: str) -> str:
    from html import escape

    return escape(str(text))


NODE_FIELDS = ("node", "qualified_name", "node_key", "code")
KNOWLEDGE_FIELDS = ("knowledge_id", "knowledge")


def _is_example(ctx: AppContext) -> bool:
    try:
        return Path(ctx.project.get("root", "")).resolve() == (ROOT / "example").resolve()
    except OSError:
        return False


def _default_gold(ctx: AppContext) -> str:
    if _is_example(ctx) and EXAMPLE_GOLD.is_file():
        try:
            return EXAMPLE_GOLD.read_text(encoding="utf-8")
        except OSError:
            return ""
    return ""


def _pair(item: object) -> tuple[str, str]:
    if isinstance(item, dict):
        node = next((item[k] for k in NODE_FIELDS if item.get(k)), None)
        knowledge = next((item[k] for k in KNOWLEDGE_FIELDS if item.get(k)), None)
        if node and knowledge:
            return str(node), str(knowledge)
    elif isinstance(item, list | tuple) and len(item) == 2:
        return str(item[0]), str(item[1])
    raise ValueError("每一项需要 node 与 knowledge_id")


def _parse_gold(text: str) -> list[tuple[str, str]]:
    """Accept ``[{node, knowledge_id}]``, ``[[node, id]]``, ``{"pairs"|"gold"|"mappings": [...]}`` or
    ``{node: [id, ...]}``."""
    data = json.loads(text)
    if isinstance(data, dict):
        wrapped = next((data[k] for k in ("pairs", "gold", "mappings") if isinstance(data.get(k), list)), None)
        if wrapped is None:
            if not all(isinstance(v, list | str) for v in data.values()):
                raise TypeError("无法识别的标注集结构")
            return [(str(node), str(k)) for node, ids in data.items() for k in ([ids] if isinstance(ids, str) else ids)]
        data = wrapped
    if not isinstance(data, list):
        raise TypeError("标注集必须是数组")
    return [_pair(item) for item in data]


def _normalise_gold(ctx: AppContext, pairs: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], int, int]:
    """Translate node keys to qualified names; count pairs whose node or knowledge id is unknown."""
    names = {node.key: node.qualified_name or node.path for node in ctx.view.nodes}
    known_names = set(names.values())
    result, unknown_nodes, unknown_ids = [], 0, 0
    for node, knowledge_id in pairs:
        node = names.get(node, node)
        unknown_nodes += node not in known_names
        unknown_ids += knowledge_id not in ctx.view.points
        result.append((node, knowledge_id))
    return result, unknown_nodes, unknown_ids


def _evaluation(ctx: AppContext) -> None:
    with st.expander("质量评测（Precision / Recall / F1）"):
        st.caption('上传或粘贴人工标注集：[{"node": "模块.函数全名", "knowledge_id": "知识 ID"}, …]。'
                   "示例项目会自动载入内置标注集。")
        if _is_example(ctx) and not EXAMPLE_GOLD.is_file():
            st.caption("内置标注集 tests/data/example_gold.json 尚未提供，可手动上传或粘贴。")
        upload = st.file_uploader("上传标注 JSON", type=["json"], key="fa_gold_upload")
        default = upload.getvalue().decode("utf-8", errors="replace") if upload else _default_gold(ctx)
        text = st.text_area("标注内容", value=default, height=160, key=f"fa_gold_text_{bool(upload)}")
        if not st.button("开始评测", type="primary", disabled=not text.strip(), key="fa_gold_go"):
            return
        try:
            pairs, unknown_nodes, unknown_ids = _normalise_gold(ctx, _parse_gold(text))
        except (TypeError, ValueError) as exc:
            st.error(f"标注集格式错误：{exc}")
            return
        if unknown_nodes or unknown_ids:
            st.warning(f"标注集中有 {unknown_nodes} 条代码不在当前快照、{unknown_ids} 条知识 ID 不在当前目录，"
                       "它们会计为漏报。知识目录更新后请同步更新标注集。")
        try:
            report = ctx.service.evaluate_mappings(ctx.view, pairs)
        except Exception as exc:  # noqa: BLE001
            show_error(exc)
            return
        _report(ctx, report)


def _report(ctx: AppContext, report) -> None:
    cols = st.columns(4)
    cols[0].metric("Precision", f"{report.precision:.2f}")
    cols[1].metric("Recall", f"{report.recall:.2f}")
    cols[2].metric("F1", f"{report.f1:.2f}")
    cols[3].metric("标注数", report.support)
    st.caption(f"正确 {report.true_positive} · 误报 {report.false_positive} · 漏报 {report.false_negative}")
    rows = []
    for knowledge_id, stats in sorted(report.per_knowledge.items()):
        row = {"知识点": ctx.point_name(knowledge_id)}
        row.update({key: round(value, 3) if isinstance(value, float) else value for key, value in stats.items()})
        rows.append(row)
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")


def render(ctx: AppContext) -> None:
    theme.page_header("知识映射", "知识映射", "每段代码涉及哪些知识、依据是什么。自动结果可人工确认或排除，并用标注集量化质量。")
    _table(ctx)
    _review(ctx)
    _decisions(ctx)
    _evaluation(ctx)
