"""Forest Atlas Streamlit entry: ``streamlit run forest_atlas/ui/app.py``.

The UI only talks to ``AtlasService``. Storage comes from ``FOREST_ATLAS_DATABASE_URL`` (default SQLite
in ``FOREST_ATLAS_DATA_DIR`` or ``~/.forest-atlas``); if it cannot be opened the app falls back to SQLite.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from forest_atlas.ui import theme
from forest_atlas.ui.views.common import run_label

LOGGER = logging.getLogger("forest_atlas.ui.app")

EXAMPLE_DIR = ROOT / "example"
EXAMPLE_NAME = "示例项目 · 网上书店"
PROJECT = "fa_project"
ANALYSIS = "fa_analysis"
NAV = "fa_nav"
QUERY = "fa_query"
FLASH = "fa_flash"
EMPTY_STATE = "请在左侧输入 Python 项目路径，点击「开始解析」生成代码知识森林"
EMPTY_TABS = ("概览", "学习路线", "业务知识", "代码图谱", "知识库", "知识森林", "映射", "风险", "变更影响", "导出")
DATABASE_MODES = ("SQLite", "MySQL")
DB_MODE = "fa_database_mode"
DB_SQLITE_PATH = "fa_database_sqlite_path"
DB_MYSQL_URL = "fa_database_mysql_url"
DB_ACTIVE_URL = "fa_database_active_url"
DB_INITIALIZED = "fa_database_initialized"


def data_dir() -> Path:
    return Path(os.environ.get("FOREST_ATLAS_DATA_DIR") or Path.home() / ".forest-atlas").expanduser()


def friendly_error(exc: BaseException, default: str = "操作未完成，请稍后重试") -> str:
    """Map parser/storage details to stable user-facing messages; details remain in logs."""
    code = getattr(exc, "code", "")
    messages = {
        "invalid_project": "项目路径不存在，请检查路径后重试",
        "no_sources": "未识别到有效代码模块，请更换项目重试",
        "source_changed": "项目源码在解析期间发生变化，请稍后重新解析",
        "analysis_failed": "项目解析失败，请确认这是有效的 Python 项目",
        "invalid_snapshot": "项目分析结果暂时无法读取，请重新解析项目",
        "invalid_workspace": "项目工作区暂时无法读取，请重新解析项目",
    }
    return messages.get(code, default)


def show_friendly_error(exc: BaseException, default: str = "操作未完成，请稍后重试") -> None:
    """Log technical details and expose only a concise Chinese message in the UI."""
    LOGGER.exception("UI action failed", exc_info=exc)
    st.error(friendly_error(exc, default))


def render_empty_state() -> None:
    st.info(EMPTY_STATE)


def render_empty_tabs() -> None:
    st.radio("页面导航", EMPTY_TABS, horizontal=True, key=NAV, label_visibility="collapsed")
    render_empty_state()


def _database_state_from_environment() -> tuple[str, str, str, str]:
    configured = (os.environ.get("FOREST_ATLAS_DATABASE_URL") or "").strip()
    if configured.startswith("mysql+pymysql://"):
        return "MySQL", "", configured, configured
    if configured.startswith("sqlite:///"):
        return "SQLite", configured.removeprefix("sqlite:///"), "", configured
    if configured in {"", "sqlite"}:
        return "SQLite", "", "", "sqlite"
    return "SQLite", "", "", "sqlite"


def _database_candidate_url() -> str:
    if st.session_state[DB_MODE] == "MySQL":
        return st.session_state.get(DB_MYSQL_URL, "").strip()
    path = st.session_state.get(DB_SQLITE_PATH, "").strip()
    return f"sqlite:///{path}" if path else "sqlite"


def _database_label(url: str) -> str:
    if url.startswith("mysql+pymysql://"):
        return "MySQL"
    return "SQLite"


def render_database_settings() -> str:
    """Render selectable SQLite/MySQL settings and return the active backend URL."""
    if not st.session_state.get(DB_INITIALIZED):
        mode, sqlite_path, mysql_url, active_url = _database_state_from_environment()
        st.session_state[DB_MODE] = mode
        st.session_state[DB_SQLITE_PATH] = sqlite_path
        st.session_state[DB_MYSQL_URL] = mysql_url
        st.session_state[DB_ACTIVE_URL] = active_url
        st.session_state[DB_INITIALIZED] = True

    with st.sidebar.expander("数据库存储", expanded=False):
        st.radio("存储后端", DATABASE_MODES, key=DB_MODE, horizontal=True)
        if st.session_state[DB_MODE] == "SQLite":
            st.text_input("SQLite 文件路径", key=DB_SQLITE_PATH,
                          placeholder="留空使用默认 ~/.forest-atlas/atlas.sqlite3")
            st.caption("SQLite 无需安装数据库，适合单机使用。")
        else:
            st.text_input("MySQL 连接地址", key=DB_MYSQL_URL, type="password",
                          placeholder="mysql+pymysql://用户:密码@主机:3306/数据库")
            st.caption("需要先安装 MySQL 依赖：pip install -e \".[mysql]\"")
        if st.button("应用并重新连接", type="primary", width="stretch", key="fa_database_apply"):
            candidate = _database_candidate_url()
            if st.session_state[DB_MODE] == "MySQL" and not candidate.startswith("mysql+pymysql://"):
                st.error("请输入有效的 MySQL 连接地址")
            elif candidate != st.session_state.get(DB_ACTIVE_URL):
                st.session_state[DB_ACTIVE_URL] = candidate
                select_project(None)
                st.rerun()
            else:
                st.success("当前数据库配置已生效")
        st.caption(f"当前选择：{_database_label(st.session_state.get(DB_ACTIVE_URL, 'sqlite'))}")
    return st.session_state[DB_ACTIVE_URL]


@st.cache_resource(show_spinner="正在打开数据存储…")
def get_service(directory: str, database_url: str | None):
    """Return ``(service, warning)``. Storage problems fall back to local SQLite instead of crashing."""
    from forest_atlas.application.service import AtlasService

    try:
        return AtlasService(data_dir=directory, database_url=database_url or None), ""
    except Exception:
        if not database_url:
            raise
        warning = "无法打开配置的数据库，已临时改用本机 SQLite。"
        # "sqlite" explicitly: None would make the factory re-read the failing environment URL.
        return AtlasService(data_dir=directory, database_url="sqlite"), warning


def flash(message: str) -> None:
    st.session_state[FLASH] = message


def show_flash() -> None:
    message = st.session_state.pop(FLASH, None)
    if message:
        st.success(message)


def select_project(project_id: str | None) -> None:
    st.session_state[PROJECT] = project_id
    st.session_state[ANALYSIS] = None
    for key in ("fa_view_cache", "fa_plan_cache", "fa_memo_cache", "fa_target", "fa_budget",
                "fa_kb_answer", "fa_kb_explanation", "fa_kb_explain_node"):
        st.session_state.pop(key, None)


def analyze(service, project_id: str, container=None) -> bool:
    """Run analysis with a progress bar. Returns True on success; errors are shown, never raised."""
    area = container or st
    bar = area.progress(0, text="准备分析…")

    def progress(value: int, label: str) -> None:
        bar.progress(max(0, min(100, int(value))), text=str(label))

    try:
        service.analyze(project_id, progress=progress)
    except Exception as exc:  # noqa: BLE001
        bar.empty()
        show_friendly_error(exc, "项目解析失败，请确认这是有效的 Python 项目")
        return False
    bar.progress(100, text="分析完成")
    st.session_state[ANALYSIS] = None
    st.session_state.pop("fa_view_cache", None)
    st.session_state.pop("fa_kb_answer", None)
    st.session_state.pop("fa_kb_explanation", None)
    return True


def open_path(service, path: Path, name: str | None = None, container=None) -> None:
    path = path.expanduser()
    if not path.is_dir():
        st.error("项目路径不存在，请检查路径后重试")
        return
    try:
        project_id = service.init_project(path, name=name)
    except Exception as exc:  # noqa: BLE001
        show_friendly_error(exc, "项目路径不存在，请检查路径后重试")
        return
    if analyze(service, project_id, container):
        select_project(project_id)
        flash(f"「{name or path.name}」的学习地图已生成。下一步：打开「学习路线」，按步骤学习并打卡。")
        st.rerun()


def open_example(service, container=None) -> None:
    if not EXAMPLE_DIR.is_dir():
        st.error("没有找到示例项目目录 example/。")
        return
    open_path(service, EXAMPLE_DIR, EXAMPLE_NAME, container)


def _upload_label(files) -> str:
    first = str(getattr(files[0], "name", "") if files else "").replace("\\", "/")
    head = first.split("/", 1)[0] if "/" in first else ""
    return head or "上传项目"


def render_import(service, prefix: str) -> None:
    """Folder / ZIP / local-path importers. ``prefix`` keeps widget keys unique per location."""
    from forest_atlas.ui.imports import import_uploaded_files, import_zip

    method = st.radio("导入方式", ["上传文件夹", "ZIP 压缩包", "本机路径"], horizontal=True, key=f"{prefix}_method")
    st.caption("单个文件不超过 25 MB；会忽略 .git、venv、node_modules 等目录；最多 2000 个文件、50 MB。")
    if method == "上传文件夹":
        files = st.file_uploader("选择或拖入项目根目录", accept_multiple_files="directory", key=f"{prefix}_dir")
        if st.button("导入并生成学习地图", type="primary", disabled=not files, key=f"{prefix}_dir_go"):
            try:
                path = import_uploaded_files(files, service.data_dir)
            except Exception as exc:  # noqa: BLE001
                show_friendly_error(exc, "项目导入失败，请检查文件后重试")
            else:
                open_path(service, path, _upload_label(files))
    elif method == "ZIP 压缩包":
        archive = st.file_uploader("选择或拖入 .zip", type=["zip"], key=f"{prefix}_zip")
        if st.button("导入 ZIP 并分析", type="primary", disabled=archive is None, key=f"{prefix}_zip_go"):
            try:
                path = import_zip(archive.getvalue(), archive.name, service.data_dir)
            except Exception as exc:  # noqa: BLE001
                show_friendly_error(exc, "项目导入失败，请检查压缩包后重试")
            else:
                open_path(service, path, Path(archive.name).stem)
    else:
        text = st.text_input("项目根目录", key=f"{prefix}_path", placeholder=r"例如 D:\work\my-project")
        st.caption("直接读取本机目录，不会复制或修改源码。")
        if st.button("分析本机项目", type="primary", disabled=not text.strip(), key=f"{prefix}_path_go"):
            path = Path(text.strip().strip('"')).expanduser()
            if not path.is_dir():
                st.error("项目路径不存在，请检查路径后重试")
            else:
                open_path(service, path.resolve())


def render_welcome(service) -> None:
    theme.hero("欢迎使用 Forest Atlas 代码知识森林",
               "把一个陌生的 Python 项目变成新成员的上手地图：看懂代码结构、知道要补哪些知识、按什么顺序读代码。"
               "全部在本机离线完成，不执行、不上传源码。",
               chips=("本地离线运行", "不执行源码", "每条结论可追溯", "内置本地 RAG 知识库"))
    theme.step_cards([
        ("导入项目", "上传项目文件夹、ZIP，或指定本机目录。系统静态解析代码结构与依赖关系。"),
        ("生成学习地图", "自动识别每段代码涉及的技术与业务知识，评估难度与风险，规划个性化学习路线。"),
        ("按路线学习并打卡", "从基础知识到核心代码逐步推进，完成一步打卡一步，随时看到进度与剩余时长。"),
    ])
    left, right = st.columns([1, 1.4], gap="large")
    with left:
        st.markdown("#### 第一次使用？")
        st.write("先打开内置示例项目，两分钟走完完整流程。")
        if st.button("打开示例项目", type="primary", width="stretch", key="welcome_example"):
            open_example(service, left)
        st.caption("示例是一个小型网上书店后端，包含订单、库存与支付等业务代码。")
        st.markdown("#### 已有知识库？")
        st.caption("分析项目后，在「知识库」页沉淀代码解答、团队备注与外部资料，并可随时检索或导出。")
    with right:
        st.markdown("#### 导入自己的项目")
        render_import(service, "welcome")


def _load_projects(service) -> list[dict]:
    try:
        return service.list_projects()
    except Exception as exc:  # noqa: BLE001
        with st.sidebar:
            show_friendly_error(exc, "项目列表暂时无法读取，请稍后重试")
        return []


def render_sidebar(service, warning: str) -> tuple[dict | None, list[dict]]:
    """Project switcher, import, analysis and history. Returns the selected project and its runs."""
    sidebar = st.sidebar
    projects = _load_projects(service)
    by_id = {item["project_id"]: item for item in projects}
    current = st.session_state.get(PROJECT)
    if current not in by_id:
        current = projects[0]["project_id"] if projects else None
        select_project(current)
    project, runs = None, []
    if projects:
        ids = list(by_id)
        chosen = sidebar.selectbox("当前项目", ids, index=ids.index(current),
                                   format_func=lambda key: by_id[key].get("name") or key)
        if chosen != current:
            select_project(chosen)
            st.rerun()
        project = by_id[chosen]
        sidebar.text_input("全局检索", key=QUERY, placeholder="代码名、文件或知识点",
                           help="在各页面同步过滤列表与表格。")
        with sidebar:
            if st.button("重新分析", width="stretch", key="fa_reanalyze",
                         help="源码修改后重新分析；旧快照会保留，用于变更影响对比。") and analyze(service, chosen, sidebar):
                flash("重新分析完成。可以在「变更影响」页对比最近两次分析。")
                st.rerun()
            runs = _render_history(service, chosen)
            _render_delete(service, project)
    with sidebar.expander("导入新项目", expanded=not projects):
        render_import(service, "sidebar")
        if st.button("打开示例项目", width="stretch", key="sidebar_example"):
            open_example(service, st.sidebar)
    sidebar.divider()
    if warning:
        sidebar.warning(warning)
    sidebar.caption(f"数据存储：{service.storage_label}")
    sidebar.caption("源码仅在本机解析，不执行、不上传；结果可保存到 SQLite 或 MySQL。")
    return project, runs


def _render_history(service, project_id: str) -> list[dict]:
    try:
        runs = service.list_runs(project_id)
    except Exception as exc:  # noqa: BLE001
        show_friendly_error(exc, "分析历史暂时无法读取，请稍后重试")
        return []
    succeeded = [run for run in runs if run.get("status") == "succeeded"]
    if len(succeeded) > 1:
        with st.expander(f"分析历史 · {len(succeeded)} 次"):
            options = [None, *[run["analysis_id"] for run in succeeded]]
            labels = {run["analysis_id"]: run_label(run) for run in succeeded}
            current = st.session_state.get(ANALYSIS)
            chosen = st.selectbox("查看快照", options, index=options.index(current) if current in options else 0,
                                  format_func=lambda key: "最新分析" if key is None else labels[key])
            if chosen != current:
                st.session_state[ANALYSIS] = chosen
                st.rerun()
    failed = [run for run in runs if run.get("status") in {"failed", "interrupted"}]
    if failed:
        st.caption(f"有 {len(failed)} 次未完成的分析，已保留之前的快照。")
    return runs


def _render_delete(service, project: dict) -> None:
    with st.expander("删除项目"):
        st.caption("删除该项目在 Forest Atlas 中的快照、备注与学习进度；不会删除你的源码。")
        confirm = st.checkbox("我确认删除", key=f"fa_delete_confirm_{project['project_id']}")
        if st.button("删除项目", disabled=not confirm, key="fa_delete_go"):
            try:
                service.delete_project(project["project_id"])
            except Exception as exc:  # noqa: BLE001
                show_friendly_error(exc, "项目删除失败，请稍后重试")
            else:
                select_project(None)
                flash("项目已删除。")
                st.rerun()


def render_unanalyzed(service, project: dict) -> None:
    theme.page_header("项目", project.get("name") or project["project_id"], "这个项目还没有成功的分析快照。")
    render_empty_state()
    st.info("点击下方按钮开始分析；分析只读取源码，不会执行代码。")
    if st.button("开始分析", type="primary", key="fa_first_analyze") and analyze(service, project["project_id"]):
        flash("分析完成。")
        st.rerun()


def render_project(service, project: dict, runs: list[dict]) -> None:
    from forest_atlas.domain.models import AtlasError
    from forest_atlas.ui.context import AppContext, load_view
    from forest_atlas.ui.views import PAGES

    names = [name for name, _ in PAGES]
    choice = st.radio("页面导航", names, horizontal=True, key=NAV, label_visibility="collapsed")
    try:
        snapshot = service.snapshot(project["project_id"], st.session_state.get(ANALYSIS))
    except AtlasError as exc:
        if exc.code != "no_snapshot":
            show_friendly_error(exc, "项目分析结果暂时无法读取，请重新解析项目")
            return
        render_unanalyzed(service, project)
        return
    try:
        workspace = service.workspace(project["project_id"])
        view, key = load_view(service, snapshot, workspace)
    except Exception as exc:  # noqa: BLE001
        show_friendly_error(exc, "项目分析结果暂时无法读取，请重新解析项目")
        return
    ctx = AppContext(service, project, snapshot, workspace, view, key,
                     query=st.session_state.get(QUERY, "") or "", runs=runs, storage_label=service.storage_label)
    created = str(snapshot.created_at)[:19].replace("T", " ")
    latest = st.session_state.get(ANALYSIS) is None
    meta = (f"{'最新分析' if latest else '历史快照'} · {created} UTC · 快照 {snapshot.analysis_id[:8]}"
            + (f" · 正在检索「{ctx.query.strip()}」" if ctx.query.strip() else ""))
    theme.project_header(
        "代码知识森林 · 学习工作台", ctx.project_name, meta,
        chips=(("覆盖", "完整" if snapshot.coverage == "complete" else "部分"),
               ("知识库", f"{len(ctx.workspace.knowledge_base)} 条"),
               ("代码单元", str(len(view.nodes)))),
    )
    show_flash()
    try:
        dict(PAGES)[choice].render(ctx)
    except Exception as exc:  # noqa: BLE001 - one broken page must not take down the app
        show_friendly_error(exc, f"「{choice}」页面暂时无法显示，请稍后重试")


def main() -> None:
    st.set_page_config(page_title="Forest Atlas · 代码知识森林", layout="wide", initial_sidebar_state="auto")
    theme.apply_theme()
    with st.sidebar:
        theme.brand("代码 → 知识 → 学习路线")
    database_url = render_database_settings()
    try:
        service, warning = get_service(str(data_dir()), database_url)
    except Exception as exc:  # noqa: BLE001
        show_friendly_error(exc, "Forest Atlas 暂时无法启动，请稍后重试")
        st.stop()
    if warning:
        st.session_state[DB_ACTIVE_URL] = "sqlite"
    project, runs = render_sidebar(service, warning)
    if project is None:
        show_flash()
        render_welcome(service)
        render_empty_tabs()
        return
    try:
        render_project(service, project, runs)
    except Exception as exc:  # noqa: BLE001
        show_friendly_error(exc, "项目加载失败，请重新解析项目")


if __name__ == "__main__":
    main()
