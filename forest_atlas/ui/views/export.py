"""导出: onboarding handbook (Markdown/JSON) and database backup."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import streamlit as st

from forest_atlas.application.report import build_report, to_json, to_markdown
from forest_atlas.domain.models import AtlasError
from forest_atlas.ui import theme
from forest_atlas.ui.context import AppContext
from forest_atlas.ui.views.common import show_error
from forest_atlas.ui.views.impact import latest_impact


def _filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "-", name).strip("-") or "project"


def _report(ctx: AppContext) -> None:
    plan = ctx.current_plan()
    metrics = ctx.service.onboarding_metrics(ctx.view, plan)
    report = build_report(ctx.view, plan, metrics, latest_impact(ctx))
    markdown = to_markdown(report, ctx.project_name)
    base = _filename(ctx.project_name)
    left, right = st.columns(2)
    left.download_button("下载上手手册（Markdown）", markdown, file_name=f"{base}-上手手册.md", mime="text/markdown",
                         type="primary", width="stretch", key="fa_export_md")
    right.download_button("下载完整数据（JSON）", to_json(report), file_name=f"{base}-forest-atlas.json",
                          mime="application/json", width="stretch", key="fa_export_json")
    with st.expander("预览上手手册", expanded=False):
        st.markdown(markdown)


def _backup(ctx: AppContext) -> None:
    st.markdown("#### 备份数据")
    st.caption(f"当前存储：{ctx.storage_label}。备份包含所有项目的快照、备注、复核与学习进度。")
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    default = str(ctx.service.data_dir / "backups" / f"atlas-{stamp}.sqlite3")
    target = st.text_input("备份文件路径", value=default, key="fa_backup_path")
    if st.button("备份数据库", key="fa_backup_go", disabled=not target.strip()):
        try:
            path = ctx.service.backup(target.strip())
        except AtlasError as exc:
            st.error(f"备份失败：{exc.message}")
        except Exception as exc:  # noqa: BLE001
            show_error(exc, "备份失败：")
        else:
            st.success(f"已备份到 {path}")


def render(ctx: AppContext) -> None:
    theme.page_header("导出", "导出与备份",
                      "把学习地图导出成新成员上手手册：项目概览、学习路线、业务知识词表、风险热点与诊断，可直接发给新同事。")
    _report(ctx)
    st.divider()
    _backup(ctx)
