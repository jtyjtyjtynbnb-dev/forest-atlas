"""Helpers shared by pages: friendly errors and small formatting utilities."""

from __future__ import annotations

import logging

import streamlit as st

from forest_atlas.domain.models import AtlasError

logger = logging.getLogger("forest_atlas.ui")


def error_text(exc: BaseException) -> str:
    if isinstance(exc, AtlasError):
        return exc.message
    return r"操作未完成，发生了意外错误。详细信息见日志 %LOCALAPPDATA%\ForestAtlas\logs\streamlit.log"


def show_error(exc: BaseException, prefix: str = "") -> None:
    if not isinstance(exc, AtlasError):
        logger.exception("UI action failed")
    st.error(f"{prefix}{error_text(exc)}")


SIGNAL_LABELS = {"rule": "规则", "lexical": "词法", "propagated": "传播", "manual": "人工"}


def signal_text(signal) -> str:
    """One mapping signal in plain Chinese: kind, score and its evidence detail."""
    return f"{SIGNAL_LABELS.get(signal.kind, signal.kind)} {signal.score:.2f}：{signal.detail}"


def percent(value: float) -> str:
    return f"{value:.0%}"


def short_id(value: str, size: int = 8) -> str:
    return (value or "")[:size]


def run_label(run: dict) -> str:
    started = str(run.get("started_at") or "")[:19].replace("T", " ")
    return f"{started} · {short_id(run.get('analysis_id', ''))}"
