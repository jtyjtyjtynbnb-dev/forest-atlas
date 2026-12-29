from __future__ import annotations

import json
from types import SimpleNamespace as NS

from forest_atlas.application.report import build_report, format_minutes, to_json, to_markdown


def _node(key: str, name: str, kind: str = "function", path: str = "shop/order.py") -> NS:
    return NS(key=key, name=name, qualified_name=name, kind=kind, path=path, line=1)


def _view(progress: dict | None = None) -> NS:
    nodes = [_node("m", "shop.order", "module"), _node("a", "shop.order.refund"), _node("b", "shop.order.pay")]
    points = {
        "exceptions": NS(id="exceptions", name="异常处理", category="可靠性", difficulty=2, description="",
                         keywords=(), prerequisites=()),
        "biz-refund": NS(id="biz-refund", name="退款单", category="项目业务知识", difficulty=3,
                         description="用户申请退款 | 审核", keywords=("refund",), prerequisites=("exceptions",)),
    }
    mappings = [NS(node_key="a", knowledge_id="biz-refund", confidence=0.9),
                NS(node_key="a", knowledge_id="exceptions", confidence=0.8),
                NS(node_key="b", knowledge_id="exceptions", confidence=0.7)]
    factor = NS(code="test_gap", label="测试缺口", value=1.0, score=0.9, detail="无测试")
    risks = [NS(node_key="a", name="shop.order.refund", path="shop/order.py", line=3, level="high", score=0.72,
                factors=(factor,), recommendation="修改前补充回归测试"),
             NS(node_key="b", name="shop.order.pay", path="shop/order.py", line=9, level="low", score=0.3,
                factors=(), recommendation="")]
    snapshot = NS(project_id="p", analysis_id="abcdef1234", created_at="2026-09-22T10:00:00+00:00",
                  coverage="complete", files=(), diagnostics=(NS(path="x.py", line=2, code="syntax_error",
                                                                  message="语法错误"),),
                  counts={"parsed": 2, "call_sites": 10, "resolved_calls": 7, "external_calls": 2})
    workspace = NS(manual_edges=[], disabled_edges=[], mastery={}, progress=progress or {},
                   knowledge_pack={"nodes": [{"id": "biz-refund", "name": "退款单"}]})
    by_key = {node.key: node for node in nodes}
    return NS(snapshot=snapshot, workspace=workspace, nodes=nodes, edges=[1, 2], points=points, mappings=mappings,
              risks=risks, by_key=by_key, annotations=(), decisions=(),
              nodes_by_knowledge={"biz-refund": (mappings[0],), "exceptions": (mappings[1], mappings[2])})


def _plan() -> NS:
    steps = (
        NS(kind="knowledge", key="exceptions", title="异常处理", stage=1, stage_name="基础", difficulty=2.0,
           minutes=20, files=(), knowledge_ids=("exceptions",), node_keys=(), reason="退款流程依赖异常处理",
           skim=False),
        NS(kind="code", key="a", title="shop.order.refund", stage=2, stage_name="核心业务", difficulty=3.4,
           minutes=45, files=("shop/order.py",), knowledge_ids=("biz-refund",), node_keys=("a",),
           reason="核心退款逻辑", skim=True),
    )
    return NS(steps=steps, stage_names=("", "基础", "核心业务"), total_minutes=65, removed_prerequisites=(),
              warnings=("存在循环依赖",), truncated=True, coverage=0.8)


def test_build_report_summary_and_plan() -> None:
    report = build_report(_view({"knowledge:exceptions": "2026-09-22"}), _plan(), metrics={"completion": 0.3})
    summary = report["summary"]
    assert summary["call_resolution"] == 0.7
    assert summary["business_knowledge"] == 1
    assert summary["risks"] == {"high": 1, "medium": 0, "low": 1}
    assert [stage["name"] for stage in report["learning_plan"]["stages"]] == ["基础", "核心业务"]
    first = report["learning_plan"]["stages"][0]["steps"][0]
    assert first["key"] == "knowledge:exceptions" and first["done"] is True
    assert report["glossary"]["business"][0]["prerequisites"] == ["异常处理"]
    assert report["glossary"]["technical"][0]["id"] == "exceptions"
    assert report["risks"][0]["name"] == "shop.order.refund"
    assert report["impact"] is None
    assert report["knowledge_base"] == []
    assert report["summary"]["knowledge_base"] == 0
    assert json.loads(to_json(report))["schema_version"] == 2


def test_markdown_reads_like_handbook() -> None:
    report = build_report(_view(), _plan(), metrics={"completion": 0.25, "steps_done": 1, "steps_total": 4,
                                                     "minutes_left": 90, "knowledge_coverage": 0.5})
    text = to_markdown(report, "网店")
    for heading in ("# 网店 · 新成员上手手册", "## 1. 项目概览", "## 2. 学习路线", "## 3. 业务知识词表",
                    "## 4. 风险热点", "## 5. 诊断"):
        assert heading in text
    assert "退款单" in text and "略读" in text and "1 小时 30 分钟" in text
    assert "用户申请退款 \\| 审核" in text
    assert "覆盖了目标所需内容的 80%" in text


def test_report_with_impact_and_empty_plan() -> None:
    impact = NS(baseline="old123456", current="new123456", scope_changed=False,
                changes=(NS(kind="modified", node_key="a", name="refund", path="shop/order.py"),),
                impacted=(NS(node_key="b", name="pay", path="shop/order.py", distance=1, score=0.7, via="call",
                             is_test=False),),
                tests=(), reviews=())
    empty = NS(steps=(), stage_names=(), total_minutes=0, removed_prerequisites=(), warnings=(), truncated=False,
               coverage=1.0)
    report = build_report(_view(), empty, impact=impact)
    text = to_markdown(report, "网店")
    assert "## 5. 最近一次变更影响" in text and "## 6. 诊断" in text
    assert "当前没有需要学习的步骤" in text
    assert report["impact"]["changes_by_kind"] == {"modified": 1}


def test_format_minutes() -> None:
    assert format_minutes(0) == "0 分钟"
    assert format_minutes(45) == "45 分钟"
    assert format_minutes(120) == "2 小时"
