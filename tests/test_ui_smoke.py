from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "forest_atlas" / "ui" / "app.py"
PAGES = ("概览", "学习路线", "业务知识", "代码图谱", "知识库", "知识森林", "映射", "风险", "变更影响", "导出")

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FOREST_ATLAS_DATABASE_URL", "memory://")
    monkeypatch.setenv("FOREST_ATLAS_DATA_DIR", str(tmp_path))
    return tmp_path


def _assert_clean(at: AppTest, where: str) -> None:
    assert not at.exception, f"{where}: {[item.value for item in at.exception]}"
    errors = [item.value for item in at.error]
    assert not errors, f"{where}: {errors}"


def _button(at: AppTest, label: str):
    return next(item for item in at.button if item.label == label)


def test_welcome_screen_renders(app_env: Path) -> None:
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    _assert_clean(at, "welcome")
    assert any("打开示例项目" == item.label for item in at.button)
    assert any("欢迎使用" in item.value for item in at.markdown)
    assert any("最多 2000 个文件、50 MB" in item.value for item in at.caption)


def _goto(at: AppTest, page: str) -> AppTest:
    return next(item for item in at.radio if item.key == "fa_nav").set_value(page).run()


def _open_example(at: AppTest) -> AppTest:
    _button(at, "打开示例项目").click().run()
    _assert_clean(at, "open example")
    return at


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_example_project_every_page(app_env: Path) -> None:
    at = _open_example(AppTest.from_file(str(APP), default_timeout=90).run())
    assert any("学习地图已生成" in item.value for item in at.success)
    nav = next(item for item in at.radio if item.key == "fa_nav")
    assert list(nav.options) == list(PAGES)
    for page in PAGES:
        _assert_clean(_goto(at, page), page)
        assert not at.exception


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_learning_mastery_and_check_in(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "学习路线")
    steps = [item for item in at.checkbox if item.key and item.key.startswith("fa_step_")]
    assert steps, "example project should produce learning steps"
    steps[0].check().run()
    _assert_clean(at, "check-in")
    assert next(item for item in at.checkbox if item.key == steps[0].key).value is True
    assert any(item.label == "已打卡" and item.value.startswith("1 /") for item in at.metric)

    mastered = next(item for item in at.multiselect if item.label == "已完全掌握")
    mastered.select(mastered.options[0])
    _button(at, "保存掌握情况").click().run()
    _assert_clean(at, "mastery save")
    assert any(item.label.startswith("我已掌握的知识 · 1 项") for item in at.expander)
    _goto(at, "概览")
    _goto(at, "学习路线")
    assert any(item.label.startswith("我已掌握的知识 · 1 项") for item in at.expander), "mastery must persist"


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_add_business_knowledge(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "业务知识")
    next(item for item in at.text_input if item.label == "名称 *").input("库存预占")
    next(item for item in at.text_input if item.label == "代码关键词").input("reserve, stock")
    _button(at, "添加").click().run()
    _assert_clean(at, "add business knowledge")
    assert any("已添加业务知识「库存预占」" in item.value for item in at.success)
    assert any("当前知识包 · 1 条业务知识" in item.value for item in at.markdown)
    _assert_clean(_goto(at, "知识森林"), "forest after pack edit")
    _goto(at, "概览")
    assert any(item.label == "业务知识条目" and item.value == "1" for item in at.metric)


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_knowledge_base_ask_and_save(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "知识库")
    _assert_clean(at, "knowledge page")
    question = next(item for item in at.text_area if item.label == "问题")
    question.input("订单退款是怎么处理的？").run()
    _button(at, "检索并回答").click().run()
    _assert_clean(at, "knowledge answer")
    assert any("检索式解答" in item.value for item in at.markdown)
    choice = next(item for item in at.checkbox if item.label == "把这条解答加入知识库")
    choice.check().run()
    _button(at, "保存这条解答").click().run()
    _assert_clean(at, "knowledge save")
    assert any("已加入知识库" in item.value for item in at.success)


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_code_answer_save_from_graph(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "代码图谱")
    _button(at, "生成这段代码的解答").click().run()
    _assert_clean(at, "code explanation")
    assert any("代码解答 ·" in item.value for item in at.markdown)
    choice = next(item for item in at.checkbox if item.label == "把这条代码解答加入知识库")
    choice.check().run()
    _button(at, "保存代码解答").click().run()
    _assert_clean(at, "code explanation save")
    assert any("代码解答已加入知识库" in item.value for item in at.success)


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_knowledge_base_manual_entry(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "知识库")
    next(item for item in at.text_input if item.label == "标题 *").input("退款状态流转")
    next(item for item in at.text_area if item.label == "内容（Markdown）*").input(
        "退款从 REFUNDED 状态回写订单，并释放未发货库存。")
    _button(at, "添加到知识库").click().run()
    _assert_clean(at, "manual knowledge entry")
    assert any("知识已加入知识库" in item.value for item in at.success)
    assert any("知识条目 · 1 条" in item.value for item in at.markdown)


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_mapping_evaluation_with_pasted_gold(app_env: Path) -> None:
    at = _goto(_open_example(AppTest.from_file(str(APP), default_timeout=90).run()), "映射")
    area = next(item for item in at.text_area if item.label == "标注内容")
    area.input('[{"node": "no.such.node", "knowledge_id": "no-such-id"}]').run()
    _button(at, "开始评测").click().run()
    _assert_clean(at, "evaluation")
    assert any(item.label == "Recall" for item in at.metric)
    assert any("知识 ID 不在当前目录" in item.value for item in at.warning)


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_view_is_cached_across_navigation(app_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forest_atlas.application.service import AtlasService

    calls: list[str] = []
    original = AtlasService.view

    def counting(self, snapshot, workspace=None):
        calls.append(snapshot.analysis_id)
        return original(self, snapshot, workspace)

    monkeypatch.setattr(AtlasService, "view", counting)
    at = _open_example(AppTest.from_file(str(APP), default_timeout=90).run())
    before = len(calls)
    assert before == 1
    for page in ("学习路线", "代码图谱", "风险", "导出", "概览"):
        _goto(at, page)
    assert len(calls) == before, "navigation must reuse the cached view"


@pytest.mark.skipif(not (ROOT / "example").is_dir(), reason="example project missing")
def test_reanalyze_enables_impact(app_env: Path) -> None:
    at = _open_example(AppTest.from_file(str(APP), default_timeout=90).run())
    _button(at, "重新分析").click().run()
    _assert_clean(at, "reanalyze")
    _assert_clean(_goto(at, "变更影响"), "impact")
    assert any(item.key == "fa_impact_base" for item in at.selectbox)


def test_layered_layout_orders_dependencies_and_handles_cycles() -> None:
    from forest_atlas.ui.graph_view import COLUMN_GAP, layered_layout

    edges = [("a", "b"), ("b", "c"), ("c", "b"), ("a", "d"), ("d", "e")]
    position = layered_layout(["a", "b", "c", "d", "e", "lonely"], edges)
    assert set(position) == {"a", "b", "c", "d", "e", "lonely"}
    assert position["a"][0] < position["b"][0] == position["c"][0]
    assert position["d"][0] - position["a"][0] == COLUMN_GAP
    assert len(set(position.values())) == len(position)
    assert layered_layout(["x", "y"], [("x", "y")]) == layered_layout(["y", "x"], [("x", "y")])


def test_render_html_escapes_script_breakout() -> None:
    from forest_atlas.ui.graph_view import GraphData, render_html

    data = GraphData("t", [{"id": "n", "label": "</script><img src=x onerror=alert(1)>", "x": 0, "y": 0}])
    html = render_html(data)
    payload = html.split("const data=", 1)[1].split(";\n", 1)[0]
    assert "</script>" not in payload and "<img" not in payload
    assert "__GRAPH_DATA__" not in html


def test_unreachable_database_falls_back_to_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOREST_ATLAS_DATABASE_URL", "mysql+pymysql://nobody:x@127.0.0.1:1/none?connect_timeout=1")
    monkeypatch.setenv("FOREST_ATLAS_DATA_DIR", str(tmp_path))
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    assert not at.exception
    assert not at.error, [item.value for item in at.error]
    assert any("已临时改用本机 SQLite" in item.value for item in at.sidebar.warning)
    assert any("SQLite" in item.value for item in at.sidebar.caption if item.value.startswith("数据存储"))
    assert any("打开示例项目" == item.label for item in at.button)
