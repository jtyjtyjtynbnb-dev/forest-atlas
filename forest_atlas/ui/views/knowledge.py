"""知识库: local RAG search, offline code explanations and curated knowledge entries."""

from __future__ import annotations

import json
import re
from collections import Counter

import streamlit as st

from forest_atlas.domain.knowledge_base import SOURCE_LABELS, SOURCES, source_label, validate_entries
from forest_atlas.domain.models import AtlasError, Workspace, digest
from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext, bump_revision
from forest_atlas.ui.views.common import show_error

ANSWER_KEY = "fa_kb_answer"
EXPLAIN_KEY = "fa_kb_explanation"
EXPLAIN_NODE = "fa_kb_explain_node"
FILTER = "fa_kb_filter"
SOURCE_FILTER = "fa_kb_sources"
EDIT_PICK = "fa_kb_edit_pick"
MAX_IMPORT_BYTES = 2 * 1024 * 1024
IMPORT_SUFFIXES = {".md", ".markdown", ".txt", ".json"}


def _entries(ctx: AppContext) -> list[dict]:
    return list(ctx.workspace.knowledge_base)


def _stats(ctx: AppContext) -> None:
    entries = _entries(ctx)
    counts = Counter(entry.get("source", "manual") for entry in entries)
    linked = len({entry.get("node_key") for entry in entries if entry.get("node_key")})
    characters = sum(len(entry.get("content", "")) for entry in entries)
    breakdown = " · ".join(f"{SOURCE_LABELS.get(source, source)} {value}"
                           for source, value in counts.items()) or "还没有条目"
    theme.stat_cards([
        ("知识条目", str(len(entries)), breakdown),
        ("关联代码单元", str(linked), "代码解答会自动关联到具体代码单元"),
        ("检索方式", "512 维", "本地哈希 embedding + BM25 · 不联网"),
        ("知识字数", f"{characters / 1000:.1f}k" if characters >= 1000 else str(characters),
         "随项目备份，可导出 JSON 分享"),
    ])


def _ask(ctx: AppContext) -> None:
    st.markdown("#### 问一个关于这个项目的问题")
    st.caption("先从本地知识库、代码快照、团队备注和知识目录中检索证据，再拼合出带引用的回答。"
               "不调用外部模型，不需要 API Key。")
    with st.form("fa_kb_ask_form"):
        question = st.text_area(
            "问题", height=92, key="fa_kb_question",
            placeholder="例如：订单退款是怎么处理的？谁调用 OrderService.refund？改支付逻辑会影响哪些代码？",
        )
        first, second, third, fourth = st.columns([1, 1.2, 1.3, 1])
        top_k = first.slider("返回条数", 3, 12, 6, key="fa_kb_top_k")
        include_code = second.checkbox("代码与映射", value=True, key="fa_kb_include_code")
        include_notes = third.checkbox("备注与业务知识", value=True, key="fa_kb_include_notes")
        include_knowledge = fourth.checkbox("知识目录", value=True, key="fa_kb_include_knowledge")
        submitted = st.form_submit_button("检索并回答", type="primary", width="stretch")
    if submitted:
        if not question.strip():
            st.error("请先输入一个问题。")
        else:
            index = ctx.memo(
                ("kb_index", bool(include_code), bool(include_notes), bool(include_knowledge),
                 digest(_entries(ctx))),
                lambda: ctx.service.knowledge_index(ctx.view, include_code, include_notes, include_knowledge),
            )
            with st.spinner("正在本地检索并组织引用…"):
                answer = ctx.service.answer_question(ctx.view, index, question.strip(), int(top_k))
            st.session_state[ANSWER_KEY] = answer
    answer = st.session_state.get(ANSWER_KEY)
    if answer is None:
        theme.empty_state("还没有提问", "输入一个具体问题，或先去「代码解答」为一段代码生成解释。")
        return
    with st.container(border=True):
        st.markdown(answer.markdown)
    if answer.hits:
        _save_answer(ctx, answer)


def _save_answer(ctx: AppContext, answer) -> None:
    st.markdown("##### 把这条解答加入知识库")
    st.caption("默认不保存。勾选后这条解答会写入当前项目的知识库，之后可以被检索、导出和再次引用。")
    defaults = (answer.question[:80] or "本地检索解答").strip()
    existing = next((entry for entry in _entries(ctx)
                     if entry.get("source") == "qa_answer"
                     and (entry.get("title") == defaults
                          or entry.get("content", "").strip() == answer.markdown.strip())), None)
    save_panel(
        ctx, prefix=f"fa_kb_answer_{digest(answer.markdown)[:8]}", content=answer.markdown,
        default_title=defaults, default_tags=("问答", "本地检索"), source="qa_answer", existing=existing,
        choice_label="把这条解答加入知识库", button_label="保存这条解答", success="这条问答解答已加入知识库。",
    )


def _explain(ctx: AppContext) -> None:
    st.markdown("#### 为一段代码生成可追溯的解答")
    st.caption("解答来自静态结构：docstring、依赖边、知识点映射、难度与风险。生成后由你决定是否加入知识库。")
    options = sorted(ctx.view.product_nodes, key=lambda node: (node.path, node.line, node.qualified_name))
    if not options:
        st.info("当前项目没有可解释的代码单元。")
        return
    keys = [node.key for node in options]
    if st.session_state.get(EXPLAIN_NODE) not in keys:
        st.session_state[EXPLAIN_NODE] = _default_node(ctx, keys)
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    key = left.selectbox("选择代码单元", keys, key=EXPLAIN_NODE, format_func=ctx.node_label)
    if right.button("生成代码解答", type="primary", width="stretch", key="fa_kb_explain_go"):
        try:
            text = ctx.service.explain_node(ctx.view, key)
        except AtlasError as exc:
            st.error(exc.message)
        except Exception as exc:  # noqa: BLE001
            show_error(exc)
        else:
            st.session_state[EXPLAIN_KEY] = {"node": key, "markdown": text}
    current = st.session_state.get(EXPLAIN_KEY)
    if not current or current.get("node") != key:
        st.caption("点击「生成代码解答」查看这段代码的结构、依赖、涉及知识与修改提示。")
        return
    with st.container(border=True):
        st.markdown(current["markdown"])
    node = ctx.view.by_key.get(key)
    if node is None:
        return
    _explanation_save(ctx, key, current["markdown"], prefix="fa_kb")


def _explanation_save(ctx: AppContext, key: str, content: str, prefix: str) -> None:
    node = ctx.view.by_key.get(key)
    if node is None:
        return
    existing = ctx.service.find_code_answer_entry(ctx.view, key)
    save_panel(
        ctx, prefix=f"{prefix}_{digest([key, content])[:8]}", content=content,
        default_title=f"{node.name} · 代码解答", default_tags=("代码解答", node.short_name),
        source="code_answer", node_key=key, existing=existing,
        choice_label="把这条代码解答加入知识库", button_label="保存代码解答",
        success=f"「{node.name}」的代码解答已加入知识库。",
    )


def render_code_answer(ctx: AppContext, key: str, prefix: str = "fa_cm") -> None:
    """Reusable code-answer widget for the code map page and other detail panels."""
    node = ctx.view.by_key.get(key)
    if node is None:
        return
    state_key = f"{prefix}_explanation"
    with st.expander("代码解答 · 可选择加入知识库", expanded=True):
        st.caption("用本地静态分析解释这段代码的职责、依赖、涉及知识与修改提示；生成后由你决定是否存进知识库。")
        if st.button("生成这段代码的解答", key=f"{prefix}_explain_go"):
            try:
                text = ctx.service.explain_node(ctx.view, key)
            except AtlasError as exc:
                st.error(exc.message)
            except Exception as exc:  # noqa: BLE001
                show_error(exc)
            else:
                st.session_state[state_key] = {"node": key, "markdown": text}
        current = st.session_state.get(state_key)
        if not current or current.get("node") != key:
            st.caption("点击上方按钮生成解答。")
            return
        with st.container(border=True):
            st.markdown(current["markdown"])
        _explanation_save(ctx, key, current["markdown"], prefix=f"{prefix}_saved")


def _default_node(ctx: AppContext, keys: list[str]) -> str:
    risky = [item.node_key for item in sorted(ctx.view.risks, key=lambda item: (-item.score, item.node_key))]
    return next((key for key in risky if key in keys), keys[0])


def save_panel(ctx: AppContext, *, prefix: str, content: str, default_title: str, default_tags: tuple[str, ...],
                source: str, node_key: str = "", knowledge_id: str = "", existing: dict | None = None,
                choice_label: str, button_label: str, success: str) -> None:
    default_tags_text = "、".join(existing.get("tags", [])) if existing else "、".join(default_tags)
    left, right = st.columns([3, 2])
    title = left.text_input("条目标题", value=existing.get("title", default_title) if existing else default_title,
                            key=f"{prefix}_title")
    tags_text = right.text_input("标签（逗号分隔）", value=default_tags_text, key=f"{prefix}_tags")
    if existing:
        st.caption(f"知识库中已有这条解答：「{existing.get('title')}」。保存会更新原条目，不会重复添加。")
    choice = st.checkbox(choice_label, value=False, key=f"{prefix}_choice")
    if st.button(button_label, type="primary", disabled=not choice, key=f"{prefix}_save"):
        tags = re.split(r"[,，;；、\s]+", tags_text)
        try:
            workspace = ctx.service.save_knowledge_entry(
                ctx.project_id, title.strip() or default_title, content, source=source, tags=tags,
                node_key=node_key, knowledge_id=knowledge_id, entry_id=existing.get("id") if existing else None,
            )
        except AtlasError as exc:
            st.error(exc.message)
        except Exception as exc:  # noqa: BLE001
            show_error(exc, "知识库未保存：")
        else:
            ctx.workspace = workspace
            bump_revision()
            st.session_state["fa_flash"] = success
            st.rerun()


def _filtered(ctx: AppContext) -> list[dict]:
    query = ctx.query.strip()
    sources = st.session_state.get(SOURCE_FILTER, list(SOURCE_LABELS))
    return [
        entry for entry in _entries(ctx)
        if (not sources or entry.get("source", "manual") in sources)
        and (not query or ctx.matches(entry.get("title"), entry.get("content"),
                                      "、".join(entry.get("tags", [])), entry.get("source")))
    ]


def _manage(ctx: AppContext) -> None:
    entries = _entries(ctx)
    st.markdown(f"#### 知识条目 · {len(entries)} 条")
    if not entries:
        theme.empty_state("知识库还是空的", "可以手动添加笔记、导入 Markdown/TXT 资料，或从「代码解答」保存一条。")
    else:
        left, middle = st.columns([2, 2])
        left.text_input("过滤标题、内容或标签", key=FILTER, placeholder="输入关键词…")
        middle.multiselect("来源", list(SOURCE_LABELS), default=list(SOURCE_LABELS), key=SOURCE_FILTER,
                           format_func=SOURCE_LABELS.get)
        rows = _filtered(ctx)
        st.caption(f"当前显示 {len(rows)} 条。知识库属于当前项目，随项目备份；可导出 JSON 在团队间分享。")
        if rows:
            st.dataframe([{
                "标题": entry.get("title", ""),
                "来源": source_label(entry.get("source", "manual")),
                "标签": "、".join(entry.get("tags", [])),
                "关联代码": ctx.node_label(entry["node_key"]) if entry.get("node_key") in ctx.view.by_key else "",
                "字数": len(entry.get("content", "")),
                "更新时间": str(entry.get("updated_at", ""))[:16].replace("T", " "),
            } for entry in rows], hide_index=True, width="stretch")
            _view_edit(ctx, rows)
    _add_manual(ctx)
    _import_export(ctx)


def _view_edit(ctx: AppContext, rows: list[dict]) -> None:
    by_id = {entry["id"]: entry for entry in rows}
    if st.session_state.get(EDIT_PICK) not in by_id:
        st.session_state[EDIT_PICK] = next(iter(by_id))
    with st.expander("查看与编辑条目", expanded=False):
        entry_id = st.selectbox("选择条目", list(by_id), key=EDIT_PICK,
                                format_func=lambda key: by_id[key].get("title", key))
        entry = by_id[entry_id]
        st.markdown(entry.get("content", ""))
        meta = [f"来源：{source_label(entry.get('source', 'manual'))}"]
        if entry.get("tags"):
            meta.append("标签：" + "、".join(entry["tags"]))
        if entry.get("node_key") in ctx.view.by_key:
            meta.append("关联代码：" + ctx.node_label(entry["node_key"]))
        meta.append("更新时间：" + str(entry.get("updated_at", ""))[:19].replace("T", " "))
        st.caption(" · ".join(meta))
        with st.form(f"fa_kb_edit_{entry_id}", border=False):
            title = st.text_input("标题", value=entry.get("title", ""))
            content = st.text_area("内容（Markdown）", value=entry.get("content", ""), height=220)
            tags = st.text_input("标签（逗号分隔）", value="、".join(entry.get("tags", [])))
            if st.form_submit_button("保存修改", type="primary"):
                _update(ctx, entry, title, content, tags)
        confirm = st.checkbox("确认删除这条知识", key=f"fa_kb_delete_confirm_{entry_id}")
        if st.button("删除条目", disabled=not confirm, key=f"fa_kb_delete_{entry_id}"):
            _delete(ctx, entry_id)


def _update(ctx: AppContext, entry: dict, title: str, content: str, tags_text: str) -> None:
    if not title.strip() or not content.strip():
        st.error("标题和内容不能为空。")
        return
    try:
        workspace = ctx.service.save_knowledge_entry(
            ctx.project_id, title.strip(), content.strip(), source=entry.get("source", "manual"),
            tags=re.split(r"[,，;；、\s]+", tags_text), node_key=entry.get("node_key", ""),
            knowledge_id=entry.get("knowledge_id", ""), entry_id=entry["id"],
        )
    except AtlasError as exc:
        st.error(exc.message)
        return
    except Exception as exc:  # noqa: BLE001
        show_error(exc, "知识库未保存：")
        return
    _after_write(ctx, workspace, "知识条目已更新。")


def _delete(ctx: AppContext, entry_id: str) -> None:
    try:
        workspace = ctx.service.delete_knowledge_entry(ctx.project_id, entry_id)
    except Exception as exc:  # noqa: BLE001
        show_error(exc, "知识条目未删除：")
        return
    _after_write(ctx, workspace, "知识条目已删除。")


def _after_write(ctx: AppContext, workspace, message: str) -> None:
    ctx.workspace = workspace
    bump_revision()
    st.session_state["fa_flash"] = message
    st.rerun()


def _add_manual(ctx: AppContext) -> None:
    with st.expander("手动添加知识", expanded=False), st.form("fa_kb_add_form", clear_on_submit=True, border=False):
        title = st.text_input("标题 *", placeholder="例如：退款单的状态流转")
        content = st.text_area("内容（Markdown）*", height=180,
                               placeholder="写下团队知识、踩坑记录、接口约定或业务规则…")
        tags = st.text_input("标签（逗号分隔）", placeholder="退款, 支付, 状态机")
        keys = [node.key for node in sorted(ctx.view.product_nodes, key=lambda node: (node.path, node.line))]
        linked = st.selectbox("关联代码单元（可选）", ["", *keys],
                              format_func=lambda key: "不关联" if not key else ctx.node_label(key))
        if st.form_submit_button("添加到知识库", type="primary"):
            if not title.strip() or not content.strip():
                st.error("标题和内容不能为空。")
            else:
                try:
                    workspace = ctx.service.save_knowledge_entry(
                        ctx.project_id, title.strip(), content.strip(), source="manual",
                        tags=re.split(r"[,，;；、\s]+", tags), node_key=linked,
                    )
                except AtlasError as exc:
                    st.error(exc.message)
                except Exception as exc:  # noqa: BLE001
                    show_error(exc, "知识库未保存：")
                else:
                    _after_write(ctx, workspace, "知识已加入知识库。")


def _import_export(ctx: AppContext) -> None:
    entries = _entries(ctx)
    with st.expander("导入 / 导出知识库", expanded=False):
        st.caption("支持 Markdown / TXT（单份不超过 2 MB）和本页导出的 JSON。一份文件成为一条知识，"
                   "文件名作为标题；JSON 会保留来源、标签和关联代码。")
        st.download_button(
            "导出知识库 JSON",
            json.dumps(entries, ensure_ascii=False, indent=2),
            file_name=f"{_safe_name(ctx.project_name)}-knowledge-base.json",
            mime="application/json",
            key="fa_kb_download",
            width="stretch",
        )
        files = st.file_uploader("导入 Markdown / TXT / JSON", type=["md", "markdown", "txt", "json"],
                                 accept_multiple_files=True, key="fa_kb_upload")
        if st.button("导入所选文件", disabled=not files, key="fa_kb_import_go"):
            _import_files(ctx, files)


def _import_files(ctx: AppContext, files) -> None:
    saved = 0
    skipped = 0
    workspace = ctx.workspace
    for upload in files:
        name = str(getattr(upload, "name", "未命名"))
        suffix = name[name.rfind("."):].lower() if "." in name else ""
        if suffix not in IMPORT_SUFFIXES:
            skipped += 1
            continue
        raw = upload.getvalue()
        if len(raw) > MAX_IMPORT_BYTES:
            skipped += 1
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        if not text.strip():
            skipped += 1
            continue
        if suffix == ".json":
            count, failed, workspace = _import_json(ctx, workspace, text)
            saved += count
            skipped += failed
            continue
        title = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        title = title[: title.rfind(".")] if "." in title else title
        try:
            workspace = ctx.service.save_knowledge_entry(
                ctx.project_id, title, text, source="import", tags=(suffix.lstrip("."),),
            )
        except AtlasError:
            skipped += 1
            continue
        saved += 1
    if not saved:
        st.warning(f"没有导入内容；跳过了 {skipped} 个无法读取、超限或格式不支持的文件/条目。")
        return
    _after_write(ctx, workspace, f"已导入 {saved} 份资料" + (f"，跳过 {skipped} 个文件或条目。" if skipped else "。"))


def _import_json(ctx: AppContext, workspace: Workspace, text: str) -> tuple[int, int, Workspace]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return 0, 1, workspace
    if isinstance(data, dict):
        data = data.get("entries", data.get("knowledge_base", data.get("items")))
    if not isinstance(data, list):
        return 0, 1, workspace
    saved = 0
    skipped = 0
    existing = {(str(item.get("title", "")), str(item.get("content", "")))
                for item in workspace.knowledge_base}
    for item in data:
        try:
            entry = validate_entries([item])[0]
        except AtlasError:
            skipped += 1
            continue
        key = (entry["title"], entry["content"])
        if key in existing:
            skipped += 1
            continue
        source = entry["source"] if entry["source"] in SOURCES else "import"
        try:
            workspace = ctx.service.save_knowledge_entry(
                ctx.project_id, entry["title"], entry["content"], source=source,
                tags=entry.get("tags", []), node_key=entry.get("node_key", ""),
                knowledge_id=entry.get("knowledge_id", ""),
            )
        except AtlasError:
            skipped += 1
            continue
        existing.add(key)
        saved += 1
    return saved, skipped, workspace


def _safe_name(value: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "-", value).strip("-") or "project"


def render(ctx: AppContext) -> None:
    theme.page_header(
        "知识库", "项目知识库",
        "把代码解答、团队备注和外部资料沉淀成可检索的本地知识：用 embedding + BM25 找到证据，"
        "由你决定哪些回答值得留档。",
    )
    _stats(ctx)
    ask_tab, explain_tab, manage_tab = st.tabs(["问答检索", "代码解答", "知识条目"])
    with ask_tab:
        _ask(ctx)
    with explain_tab:
        _explain(ctx)
    with manage_tab:
        _manage(ctx)
    st.caption("知识库与代码解答均在本机生成，不执行源码、不上传内容；仅使用标准库和本地检索。")

    if not ctx.workspace.knowledge_base:
        st.markdown(
            f'<div class="fa-muted">{theme.badge("提示", "low")} 还没有知识条目。可以先用上方「代码解答」生成一条，'
            '再决定是否加入知识库。</div>',
            unsafe_allow_html=True,
        )
