"""业务知识: mine candidate business terms, promote them, and curate the project knowledge pack."""

from __future__ import annotations

import json
import re

import streamlit as st

from forest_atlas.domain.models import AtlasError
from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext
from forest_atlas.ui.views.common import show_error

PACK_KEYS = ("nodes", "rules", "edges")
SLUG = re.compile(r"[^a-z0-9一-鿿]+")


def _pack(ctx: AppContext) -> dict:
    pack = ctx.workspace.knowledge_pack or {}
    return {key: [dict(item) for item in pack.get(key, [])] for key in PACK_KEYS}


def _save_pack(ctx: AppContext, pack: dict, message: str) -> bool:
    try:
        workspace = ctx.service.save_knowledge_pack(ctx.project_id, {k: v for k, v in pack.items() if v})
    except AtlasError as exc:
        st.error(f"知识包未保存：{exc.message}")
        return False
    except Exception as exc:  # noqa: BLE001
        show_error(exc, "知识包未保存：")
        return False
    ctx.workspace = workspace
    st.session_state["fa_flash"] = message
    st.rerun()
    return True


def _suggestions(ctx: AppContext) -> None:
    st.markdown("#### 候选业务术语")
    st.caption("从代码标识符中统计挖掘的高频、跨文件、且内置目录不认识的概念（TF-IDF × 文件分布）。"
               "确认是业务概念后加入知识包，路线与映射会立即更新。")
    suggestions = ctx.memo("terms", lambda: ctx.service.suggest_terms(ctx.view))
    existing = {item.get("id") for item in _pack(ctx)["nodes"]}
    rows = [item for item in suggestions if item.suggested_id not in existing and ctx.matches(item.term, *item.examples)]
    if not rows:
        st.info("暂时没有新的候选术语。可以在下方手动添加业务知识。")
        return
    st.dataframe([{
        "术语": item.term, "评分": round(item.score, 1), "代码单元": item.node_count, "文件数": item.file_count,
        "示例": "、".join(item.examples[:3]),
    } for item in rows], hide_index=True, width="stretch")
    by_term = {item.term: item for item in rows}
    with st.container(border=True):
        st.markdown("**加入知识包**")
        term = st.selectbox("选择术语", list(by_term), key="fa_term_pick")
        suggestion = by_term[term]
        with st.form(f"fa_promote_{suggestion.suggested_id}", border=False):
            left, right = st.columns([2, 1])
            name = left.text_input("中文名称", value=suggestion.term, help="给新人看的名称，例如「退款单」")
            difficulty = right.slider("难度", 1, 5, 2)
            description = st.text_area("说明（可选）", placeholder="一句话解释这个业务概念，以及新人需要注意什么。")
            st.caption(f"知识 ID：{suggestion.suggested_id} · 出现在 {suggestion.node_count} 个代码单元、"
                       f"{suggestion.file_count} 个文件")
            if st.form_submit_button("加入知识包", type="primary"):
                _promote(ctx, suggestion, name, difficulty, description)


def _promote(ctx: AppContext, suggestion, name: str, difficulty: int, description: str) -> None:
    try:
        ctx.service.promote_term(ctx.project_id, suggestion, name.strip() or None, int(difficulty), description.strip())
    except AtlasError as exc:
        st.error(f"未能加入：{exc.message}")
        return
    except Exception as exc:  # noqa: BLE001
        show_error(exc)
        return
    st.session_state["fa_flash"] = f"已将「{name.strip() or suggestion.term}」加入业务知识包。"
    st.rerun()


def _current_pack(ctx: AppContext) -> None:
    pack = _pack(ctx)
    st.markdown(f"#### 当前知识包 · {len(pack['nodes'])} 条业务知识")
    if not pack["nodes"]:
        st.caption("知识包还是空的。从上方候选术语加入，或在下方手动添加。")
        return
    prerequisites: dict[str, list[str]] = {}
    for edge in pack["edges"]:
        prerequisites.setdefault(edge.get("dependent_id", ""), []).append(ctx.point_name(edge.get("prerequisite_id", "")))
    st.dataframe([{
        "ID": item.get("id", ""), "名称": item.get("name", ""), "难度": item.get("difficulty", 2),
        "关键词": "、".join(item.get("keywords", [])), "前置": "、".join(prerequisites.get(item.get("id"), [])),
        "关联代码": len(ctx.view.nodes_by_knowledge.get(item.get("id"), ())), "说明": item.get("description", ""),
    } for item in pack["nodes"]], hide_index=True, width="stretch")
    names = {item["id"]: item.get("name", item["id"]) for item in pack["nodes"] if item.get("id")}
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    remove = left.multiselect("选择要删除的条目", list(names), format_func=lambda key: names[key], key="fa_pack_remove")
    if right.button("删除所选", disabled=not remove, key="fa_pack_remove_go"):
        drop = set(remove)
        pack["nodes"] = [item for item in pack["nodes"] if item.get("id") not in drop]
        pack["rules"] = [item for item in pack["rules"] if item.get("knowledge_id") not in drop]
        pack["edges"] = [item for item in pack["edges"]
                         if item.get("prerequisite_id") not in drop and item.get("dependent_id") not in drop]
        _save_pack(ctx, pack, f"已删除 {len(drop)} 条业务知识。")


def _edit(ctx: AppContext) -> None:
    pack = _pack(ctx)
    items = {item["id"]: item for item in pack["nodes"] if item.get("id")}
    if not items:
        return
    with st.expander("编辑业务知识"):
        knowledge_id = st.selectbox("选择条目", list(items), key="fa_pack_edit_pick",
                                    format_func=lambda key: items[key].get("name") or key)
        item = items[knowledge_id]
        points = ctx.view.points
        current = [e.get("prerequisite_id") for e in pack["edges"] if e.get("dependent_id") == knowledge_id]
        ordered = sorted((k for k in points if k != knowledge_id), key=lambda key: (points[key].category, key))
        with st.form(f"fa_pack_edit_{knowledge_id}", border=False):
            left, right = st.columns([2, 1])
            name = left.text_input("名称 *", value=item.get("name", ""))
            difficulty = right.slider("难度", 1, 5, int(item.get("difficulty", 2)))
            keywords = st.text_input("代码关键词", value=", ".join(item.get("keywords", [])))
            description = st.text_area("说明", value=item.get("description", ""))
            prereq = st.multiselect("前置知识", ordered, default=[k for k in current if k in ordered],
                                    format_func=lambda key: f"{points[key].name} · {points[key].category}")
            st.caption(f"知识 ID：{knowledge_id}（不可修改，映射与学习进度依赖它）")
            if st.form_submit_button("保存修改", type="primary"):
                _update_point(ctx, pack, knowledge_id, name, keywords, difficulty, description, prereq)


def _update_point(ctx: AppContext, pack: dict, knowledge_id: str, name: str, keywords_text: str, difficulty: int,
                  description: str, prerequisites: list[str]) -> None:
    name = name.strip()
    if not name:
        st.error("请填写名称。")
        return
    node = next(item for item in pack["nodes"] if item.get("id") == knowledge_id)
    node.update({"name": name, "difficulty": int(difficulty)})
    keywords = _keywords(keywords_text)
    for key, value in (("keywords", keywords), ("description", description.strip())):
        if value:
            node[key] = value
        else:
            node.pop(key, None)
    pack["edges"] = [e for e in pack["edges"] if e.get("dependent_id") != knowledge_id]
    pack["edges"].extend(_prerequisite_edges(prerequisites, knowledge_id))
    _save_pack(ctx, pack, f"已更新业务知识「{name}」。")


def _keywords(text: str) -> list[str]:
    return [word.strip() for word in re.split(r"[,，;；\s]+", text) if word.strip()]


def _prerequisite_edges(prerequisites: list[str], knowledge_id: str) -> list[dict]:
    return [{"prerequisite_id": item, "dependent_id": knowledge_id, "source": "团队补充", "status": "confirmed"}
            for item in prerequisites]


def _new_id(name: str, keywords: list[str], existing: set[str]) -> str:
    base = SLUG.sub("-", (keywords[0] if keywords else name).lower()).strip("-") or "concept"
    candidate, index = f"biz-{base}", 2
    while candidate in existing:
        candidate, index = f"biz-{base}-{index}", index + 1
    return candidate


def _manual_add(ctx: AppContext) -> None:
    points = ctx.view.points
    with st.expander("手动添加业务知识"), st.form("fa_pack_add", clear_on_submit=True, border=False):
        left, right = st.columns([2, 1])
        name = left.text_input("名称 *", placeholder="例如：库存预占")
        difficulty = right.slider("难度", 1, 5, 2, key="fa_pack_add_difficulty")
        keywords = st.text_input("代码关键词", placeholder="用逗号分隔，例如 reserve, stock_hold",
                                 help="代码标识符中出现这些词时会自动关联到此知识。")
        description = st.text_area("说明", placeholder="一句话解释这个业务概念。")
        ordered = sorted(points, key=lambda key: (points[key].category, key))
        prereq = st.multiselect("前置知识", ordered, format_func=lambda key: f"{points[key].name} · {points[key].category}")
        if st.form_submit_button("添加", type="primary"):
            _add_point(ctx, name, keywords, difficulty, description, prereq)


def _add_point(ctx: AppContext, name: str, keywords_text: str, difficulty: int, description: str,
               prerequisites: list[str]) -> None:
    name = name.strip()
    if not name:
        st.error("请填写名称。")
        return
    keywords = _keywords(keywords_text)
    pack = _pack(ctx)
    knowledge_id = _new_id(name, keywords, set(ctx.view.points) | {item.get("id") for item in pack["nodes"]})
    node = {"id": knowledge_id, "name": name, "difficulty": int(difficulty)}
    if keywords:
        node["keywords"] = keywords
    if description.strip():
        node["description"] = description.strip()
    pack["nodes"].append(node)
    pack["edges"].extend(_prerequisite_edges(prerequisites, knowledge_id))
    _save_pack(ctx, pack, f"已添加业务知识「{name}」。")


def _import_export(ctx: AppContext) -> None:
    pack = _pack(ctx)
    with st.expander("导入 / 导出知识包 JSON"):
        st.caption("知识包可以在团队间共享：一个人整理，所有新成员受益。格式：{\"nodes\": [...], \"rules\": [...], "
                   "\"edges\": [...]}")
        st.download_button("下载知识包 JSON", json.dumps(pack, ensure_ascii=False, indent=2),
                           file_name=f"{ctx.project_name}-knowledge-pack.json", mime="application/json",
                           key="fa_pack_download")
        upload = st.file_uploader("上传知识包 JSON", type=["json"], key="fa_pack_upload")
        if st.button("导入并替换当前知识包", disabled=upload is None, key="fa_pack_import"):
            try:
                data = json.loads(upload.getvalue().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                st.error(f"不是有效的 JSON 文件：{exc}")
                return
            if not isinstance(data, dict) or not set(data) <= set(PACK_KEYS):
                st.error("知识包只能包含 nodes / rules / edges 三个数组。")
                return
            _save_pack(ctx, {key: list(data.get(key) or []) for key in PACK_KEYS}, "知识包已导入。")


def render(ctx: AppContext) -> None:
    theme.page_header("业务知识", "业务知识",
                      "通用技术目录不懂业务：「退款单」「库存预占」这类概念只有团队知道。在这里沉淀一次，每位新成员的"
                      "学习路线都会包含它们——这是解决新项目冷启动的关键。")
    _suggestions(ctx)
    st.divider()
    _current_pack(ctx)
    _manual_add(ctx)
    _edit(ctx)
    _import_export(ctx)
