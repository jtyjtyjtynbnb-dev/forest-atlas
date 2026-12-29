from __future__ import annotations

import ntpath
import shutil
import stat
import uuid
import zipfile
from collections.abc import Callable, Iterable
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any

from forest_atlas.domain.models import AtlasError

MAX_FILES = 2000
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024

IGNORED_PARTS = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache",
    ".tox", ".nox", ".eggs", "build", "dist", "site-packages", "htmlcov",
    ".idea", ".vscode", ".repo_research",
})
IGNORED_PARTS_CASEFOLD = frozenset(item.casefold() for item in IGNORED_PARTS)
IGNORED_FILES = frozenset({".env", ".env.local", ".env.production", ".env.development", "id_rsa", "id_ed25519"})


def _error(code: str, message: str) -> AtlasError:
    return AtlasError(code, message)


def _parts(name: str) -> tuple[str, ...]:
    if not isinstance(name, str) or not name or "\x00" in name:
        raise _error("invalid_upload_path", "上传文件路径无效。")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or ntpath.splitdrive(normalized)[0]:
        raise _error("path_escape", "上传文件路径必须位于项目目录内。")
    parsed = PurePosixPath(normalized)
    parts = tuple(part for part in parsed.parts if part not in ("", "."))
    if not parts or any(part == ".." for part in parts):
        raise _error("path_escape", "上传文件路径必须位于项目目录内。")
    return parts


def _ignored(parts: tuple[str, ...]) -> bool:
    return any(part.casefold() in IGNORED_PARTS_CASEFOLD for part in parts)


def _relative_project_path(name: str) -> tuple[Path, str] | None:
    parts = _parts(name)
    filename = parts[-1].casefold()
    if _ignored(parts) or filename.startswith(".env") or filename in IGNORED_FILES:
        return None
    path = Path(*parts)
    key = "/".join(part.casefold() for part in parts)
    return path, key


def _import_root(data_dir: str | Path, label: str) -> tuple[Path, Path]:
    base = Path(data_dir).expanduser().resolve() / "imports"
    base.mkdir(parents=True, exist_ok=True)
    safe_label = "".join(char if char.isalnum() or char in "._-" else "_" for char in label).strip("._")
    safe_label = safe_label[:48] or "project"
    final = base / f"{safe_label}-{uuid.uuid4().hex[:10]}"
    temporary = base / f".tmp-{uuid.uuid4().hex}"
    temporary.mkdir()
    return temporary, final


def _write_file(root: Path, relative: Path, data: bytes, seen: set[str], count: int, total: int) -> tuple[int, int]:
    if len(data) > MAX_FILE_BYTES:
        raise _error("file_limit", "项目中的单个文件超过 25 MB 限制。")
    if count >= MAX_FILES:
        raise _error("file_limit", "上传项目的文件数量超过 2000 个限制。")
    if total + len(data) > MAX_TOTAL_BYTES:
        raise _error("file_limit", "上传项目的文件总量超过 50 MB 限制。")
    key = relative.as_posix().casefold()
    if key in seen:
        raise _error("duplicate_file", "上传项目包含重复的 Python 文件路径。")
    seen.add(key)
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return count + 1, total + len(data)


def _finish(temporary: Path, final: Path, python_count: int) -> Path:
    if not python_count:
        raise _error("no_sources", "上传内容中没有可导入的 Python 源码。")
    temporary.replace(final)
    return final


def import_uploaded_files(files: Iterable[Any], data_dir: str | Path) -> Path:
    """Safely import files returned by Streamlit directory upload."""
    items = list(files or [])
    if len(items) > MAX_FILES:
        raise _error("file_limit", "上传项目的文件数量超过 2000 个限制。")
    temporary, final = _import_root(data_dir, "uploaded-project")
    seen: set[str] = set()
    count = total = python_count = 0
    try:
        for uploaded in items:
            name = getattr(uploaded, "name", "")
            selected = _relative_project_path(name)
            if selected is None:
                _parts(name)
                continue
            relative, _ = selected
            try:
                value = uploaded.getvalue()
            except (AttributeError, OSError, ValueError) as exc:
                raise _error("source_unreadable", "无法读取上传的源码文件。") from exc
            try:
                data = bytes(value)
            except (TypeError, ValueError) as exc:
                raise _error("source_unreadable", "无法读取上传的源码文件。") from exc
            count, total = _write_file(temporary, relative, data, seen, count, total)
            python_count += relative.suffix.casefold() == ".py"
        return _finish(temporary, final, python_count)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _archive_bytes(data: Any) -> bytes:
    try:
        value = data.getvalue() if hasattr(data, "getvalue") else data
        raw = bytes(value)
    except (TypeError, ValueError, OSError) as exc:
        raise _error("invalid_archive", "无法读取 ZIP 文件。") from exc
    if len(raw) > MAX_ARCHIVE_BYTES:
        raise _error("file_limit", "ZIP 文件超过 25 MB 限制。")
    return raw


def import_zip(data: Any, name: str, data_dir: str | Path) -> Path:
    """Safely import Python files from a ZIP archive into a private directory."""
    raw = _archive_bytes(data)
    temporary, final = _import_root(data_dir, Path(name or "uploaded-project").stem)
    seen: set[str] = set()
    count = total = python_count = 0
    try:
        try:
            archive = zipfile.ZipFile(BytesIO(raw))
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise _error("invalid_archive", "ZIP 文件无法读取。") from exc
        with archive:
            if len(archive.infolist()) > MAX_FILES:
                raise _error("file_limit", "ZIP 条目数量超过 2000 个限制。")
            for info in archive.infolist():
                parts = _parts(info.filename)
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise _error("unsafe_archive", "ZIP 包含不允许的符号链接。")
                if info.is_dir() or _ignored(parts):
                    continue
                relative = Path(*parts)
                if relative.name.casefold().startswith(".env") or relative.name.casefold() in IGNORED_FILES:
                    continue
                if info.file_size > MAX_FILE_BYTES:
                    raise _error("file_limit", "ZIP 中单个文件超过 25 MB 限制。")
                try:
                    data_bytes = archive.read(info)
                except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    raise _error("invalid_archive", "ZIP 文件内容无法读取。") from exc
                count, total = _write_file(temporary, relative, data_bytes, seen, count, total)
                python_count += relative.suffix.casefold() == ".py"
        return _finish(temporary, final, python_count)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def render_importer(svc: Any, on_ready: Callable[[Path], Any]) -> Path | None:
    """Render directory, ZIP drag-and-drop, and local-path import controls."""
    import streamlit as st

    ready: Path | None = None
    tabs = st.tabs(["拖拽项目目录", "拖拽 ZIP 压缩包"])
    with tabs[0]:
        files = st.file_uploader(
            "把项目文件夹拖到这里，或点击选择文件夹",
            accept_multiple_files="directory",
            type=["py"],
            key="project_directory_upload",
        )
        if st.button("导入项目目录", type="primary", key="import_directory_button"):
            try:
                ready = import_uploaded_files(files, svc.data_dir)
                on_ready(ready)
                st.success("项目已导入，可以开始分析。")
            except AtlasError as exc:
                st.error(exc.message)
    with tabs[1]:
        archive = st.file_uploader("拖拽 .zip 文件到这里", type=["zip"], key="project_zip_upload")
        if st.button("导入 ZIP 项目", type="primary", key="import_zip_button"):
            try:
                if archive is None:
                    raise _error("missing_upload", "请先选择一个 ZIP 文件。")
                ready = import_zip(archive.getvalue(), archive.name, svc.data_dir)
                on_ready(ready)
                st.success("项目已导入，可以开始分析。")
            except AtlasError as exc:
                st.error(exc.message)
    path_text = st.text_input("也可以输入本机项目目录", key="project_path_fallback")
    if st.button("使用本机目录", key="use_project_path_button"):
        path = Path(path_text).expanduser().resolve()
        if not path.exists() or not path.is_dir():
            st.error("项目目录不存在或不是目录。")
        else:
            ready = path
            on_ready(path)
            st.success("已选择本机项目。")
    return ready
