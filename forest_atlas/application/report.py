"""Onboarding report: turns an AtlasView + LearningPlan into a handbook for a new team member.

UI-independent. ``build_report`` returns plain JSON-able data; ``to_markdown`` renders it as a
Chinese onboarding handbook (项目概览 → 学习路线 → 业务知识词表 → 风险热点 → 诊断).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from forest_atlas.domain.knowledge import PACK_CATEGORY

REPORT_VERSION = 2
LEVEL_LABELS = {"high": "高", "medium": "中", "low": "低"}
KIND_LABELS = {"module": "模块", "class": "类", "function": "函数", "async_function": "异步函数"}
CHANGE_LABELS = {"added": "新增", "deleted": "删除", "modified": "修改", "moved": "移动"}
BUSINESS_CATEGORY = PACK_CATEGORY
MAX_RISKS = 20
MAX_DIAGNOSTICS = 200


def format_minutes(minutes: float) -> str:
    minutes = round(minutes or 0)
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} 分钟"
    return f"{hours} 小时" + (f" {rest} 分钟" if rest else "")


def _ratio(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 3) if denominator else 0.0


def _summary(view: Any) -> dict:
    snapshot = view.snapshot
    counts = dict(getattr(snapshot, "counts", {}) or {})
    kinds = Counter(node.kind for node in view.nodes)
    levels = Counter(item.level for item in view.risks)
    pack = (getattr(view.workspace, "knowledge_pack", {}) or {}).get("nodes", [])
    knowledge_base = list(getattr(view.workspace, "knowledge_base", ()) or ())
    return {
        "project_id": getattr(snapshot, "project_id", ""),
        "analysis_id": getattr(snapshot, "analysis_id", ""),
        "created_at": getattr(snapshot, "created_at", ""),
        "coverage": getattr(snapshot, "coverage", ""),
        "files": counts.get("parsed", len(getattr(snapshot, "files", ()))),
        "nodes": len(view.nodes),
        "nodes_by_kind": {kind: kinds[kind] for kind in sorted(kinds)},
        "edges": len(view.edges),
        "call_sites": counts.get("call_sites", 0),
        "resolved_calls": counts.get("resolved_calls", 0),
        "external_calls": counts.get("external_calls", 0),
        "call_resolution": _ratio(counts.get("resolved_calls", 0), counts.get("call_sites", 0)),
        "knowledge_points": len(view.points),
        "knowledge_used": len({item.knowledge_id for item in view.mappings}),
        "mappings": len(view.mappings),
        "business_knowledge": len(pack),
        "knowledge_base": len(knowledge_base),
        "risks": {level: levels.get(level, 0) for level in ("high", "medium", "low")},
    }


def _plan(view: Any, plan: Any) -> dict:
    progress = getattr(view.workspace, "progress", {}) or {}
    names = {key: point.name for key, point in view.points.items()}
    stage_names = dict(enumerate(getattr(plan, "stage_names", ()) or ()))
    stages: dict[int, dict] = {}
    for step in plan.steps:
        stage = stages.setdefault(step.stage, {
            "stage": step.stage, "name": step.stage_name or stage_names.get(step.stage, f"阶段 {step.stage}"),
            "minutes": 0, "steps": [],
        })
        stage["minutes"] += step.minutes
        stage["steps"].append({
            "key": f"{step.kind}:{step.key}", "kind": step.kind, "title": step.title, "minutes": step.minutes,
            "difficulty": round(float(step.difficulty), 2), "reason": step.reason, "skim": bool(step.skim),
            "files": list(step.files), "knowledge": [names.get(item, item) for item in step.knowledge_ids],
            "done": f"{step.kind}:{step.key}" in progress,
        })
    return {
        "total_minutes": plan.total_minutes,
        "coverage": getattr(plan, "coverage", 1.0),
        "truncated": bool(getattr(plan, "truncated", False)),
        "warnings": list(getattr(plan, "warnings", ())),
        "removed_prerequisites": [
            {"prerequisite": names.get(a, a), "dependent": names.get(b, b), "weight": w}
            for a, b, w in getattr(plan, "removed_prerequisites", ())
        ],
        "stages": [stages[key] for key in sorted(stages)],
    }


def _examples(view: Any, knowledge_id: str, limit: int = 3) -> list[str]:
    by_key = view.by_key
    items = view.nodes_by_knowledge.get(knowledge_id, ())
    return [by_key[item.node_key].name for item in items[:limit] if item.node_key in by_key]


def _glossary(view: Any) -> dict:
    pack_ids = [item.get("id") for item in (getattr(view.workspace, "knowledge_pack", {}) or {}).get("nodes", [])]
    business = []
    for knowledge_id in pack_ids:
        point = view.points.get(knowledge_id)
        if point is None:
            continue
        business.append({
            "id": point.id, "name": point.name, "difficulty": point.difficulty, "description": point.description,
            "keywords": list(point.keywords), "prerequisites": [view.points[p].name for p in point.prerequisites
                                                                if p in view.points],
            "code_units": len(view.nodes_by_knowledge.get(point.id, ())), "examples": _examples(view, point.id),
        })
    used = Counter(item.knowledge_id for item in view.mappings)
    technical = []
    for knowledge_id, count in sorted(used.items(), key=lambda pair: (-pair[1], pair[0])):
        point = view.points.get(knowledge_id)
        if point is None or knowledge_id in pack_ids:
            continue
        technical.append({"id": point.id, "name": point.name, "category": point.category,
                          "difficulty": point.difficulty, "code_units": count, "examples": _examples(view, point.id)})
    return {"business": business, "technical": technical[:20]}


def _risks(view: Any) -> list[dict]:
    items = sorted(view.risks, key=lambda item: (-item.score, item.node_key))[:MAX_RISKS]
    return [{
        "node_key": item.node_key, "name": item.name, "path": item.path, "line": item.line, "level": item.level,
        "score": round(float(item.score), 3), "recommendation": item.recommendation,
        "factors": [{"code": f.code, "label": f.label, "score": round(float(f.score), 3), "detail": f.detail}
                    for f in sorted(item.factors, key=lambda f: (-f.score, f.code))],
    } for item in items]


def _impact(impact: Any) -> dict | None:
    if impact is None:
        return None
    kinds = Counter(change.kind for change in impact.changes)
    return {
        "baseline": impact.baseline, "current": impact.current, "scope_changed": bool(impact.scope_changed),
        "changes_by_kind": {kind: kinds[kind] for kind in sorted(kinds)},
        "changes": [{"kind": c.kind, "name": c.name, "path": c.path} for c in impact.changes],
        "impacted": [{"name": i.name, "path": i.path, "distance": i.distance, "score": round(float(i.score), 3),
                      "via": i.via} for i in impact.impacted[:50]],
        "tests": [{"name": t.name, "path": t.path, "distance": t.distance} for t in impact.tests],
        "reviews": [{"knowledge_id": r.knowledge_id, "node_key": r.node_key, "reason": r.reason}
                    for r in impact.reviews],
    }


def build_report(view: Any, plan: Any, metrics: dict | None = None, impact: Any = None) -> dict:
    """Collect everything a newcomer handbook needs into JSON-serialisable data."""
    diagnostics = list(getattr(view.snapshot, "diagnostics", ()))
    workspace = view.workspace
    knowledge_base = [dict(entry) for entry in (getattr(workspace, "knowledge_base", ()) or ())]
    return {
        "schema_version": REPORT_VERSION,
        "summary": _summary(view),
        "onboarding": dict(metrics) if metrics else None,
        "learning_plan": _plan(view, plan),
        "glossary": _glossary(view),
        "risks": _risks(view),
        "knowledge_base": knowledge_base,
        "impact": _impact(impact),
        "diagnostics": {
            "total": len(diagnostics),
            "by_code": dict(sorted(Counter(item.code for item in diagnostics).items())),
            "items": [{"path": d.path, "line": d.line, "code": d.code, "message": d.message}
                      for d in diagnostics[:MAX_DIAGNOSTICS]],
        },
        "workspace": {
            "manual_edges": len(getattr(workspace, "manual_edges", ())),
            "disabled_edges": len(getattr(workspace, "disabled_edges", ())),
            "mastered_knowledge": len(getattr(workspace, "mastery", {}) or {}),
            "annotations": len(getattr(view, "annotations", ())),
            "mapping_decisions": len(getattr(view, "decisions", ())),
            "knowledge_base": len(knowledge_base),
        },
    }


def to_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, default=str)


def _cell(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").strip() or "—"


def _table(headers: list[str], rows: list[list[object]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return lines + [""]


def _overview_section(report: dict) -> list[str]:
    s = report["summary"]
    kinds = "、".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in s["nodes_by_kind"].items()) or "—"
    risks = s["risks"]
    lines = ["## 1. 项目概览", ""]
    lines += _table(["指标", "数值"], [
        ["Python 源码文件", s["files"]],
        ["代码单元", f"{s['nodes']}（{kinds}）"],
        ["依赖关系", s["edges"]],
        ["调用解析率", f"{s['call_resolution']:.0%}（{s['resolved_calls']} / {s['call_sites']} 处调用）"],
        ["涉及知识点", f"{s['knowledge_used']} / {s['knowledge_points']}"],
        ["团队业务知识", s["business_knowledge"]],
        ["项目知识库", s["knowledge_base"]],
        ["风险热点", f"高 {risks['high']} · 中 {risks['medium']} · 低 {risks['low']}"],
        ["分析覆盖", "完整" if s["coverage"] == "complete" else "部分（见诊断）"],
    ])
    onboarding = report.get("onboarding")
    if onboarding:
        lines += ["### 上手进度", ""]
        lines.append(f"- 完成度：**{onboarding.get('completion', 0):.0%}**"
                     f"（{onboarding.get('steps_done', 0)} / {onboarding.get('steps_total', 0)} 步）")
        lines.append(f"- 剩余学习时长：约 {format_minutes(onboarding.get('minutes_left', 0))}")
        lines.append(f"- 知识覆盖率：{onboarding.get('knowledge_coverage', 0):.0%} 的代码单元已关联到知识点")
        lines.append("")
    return lines


def _plan_section(report: dict) -> list[str]:
    plan = report["learning_plan"]
    lines = ["## 2. 学习路线", "",
             (f"建议总时长约 **{format_minutes(plan['total_minutes'])}**，按阶段顺序学习；"
              "「知识」步骤先补概念，「代码」步骤对照源码阅读，标注「略读」的可以快速浏览。"), ""]
    if plan["truncated"]:
        lines += [f"> 受时间预算限制，本路线覆盖了目标所需内容的 {plan['coverage']:.0%}。", ""]
    lines += [f"> 注意：{warning}" for warning in plan["warnings"]]
    if plan["warnings"]:
        lines.append("")
    for stage in plan["stages"]:
        lines += [f"### 阶段 {stage['stage']} · {stage['name']}（约 {format_minutes(stage['minutes'])}）", ""]
        for step in stage["steps"]:
            mark = "x" if step["done"] else " "
            kind = "知识" if step["kind"] == "knowledge" else "代码"
            skim = " · 略读" if step["skim"] else ""
            lines.append(f"- [{mark}] **{step['title']}**（{kind} · 约 {step['minutes']} 分钟 · "
                         f"难度 {step['difficulty']:.1f}{skim}）")
            if step["reason"]:
                lines.append(f"  - 为什么：{step['reason']}")
            if step["kind"] == "code" and step["files"]:
                lines.append("  - 文件：" + "、".join(f"`{item}`" for item in step["files"][:5]))
            if step["knowledge"]:
                lines.append("  - 涉及知识：" + "、".join(step["knowledge"][:6]))
        lines.append("")
    if not plan["stages"]:
        lines += ["当前没有需要学习的步骤：可能已全部掌握，或项目尚未映射到知识点。", ""]
    return lines


def _glossary_section(report: dict) -> list[str]:
    glossary = report["glossary"]
    lines = ["## 3. 业务知识词表", "",
             "通用技术目录不懂业务，下面的业务概念由团队在 Forest Atlas 中沉淀，是理解本项目最快的入口。", ""]
    if glossary["business"]:
        lines += _table(["概念", "说明", "难度", "相关代码"], [
            [item["name"], item["description"], item["difficulty"],
             f"{item['code_units']} 处：" + "、".join(item["examples"]) if item["examples"] else "暂无"]
            for item in glossary["business"]
        ])
    else:
        lines += ["> 还没有团队业务知识。可在「业务知识」页从自动挖掘的候选术语一键加入。", ""]
    if glossary["technical"]:
        lines += ["### 项目用到的通用技术知识", ""]
        lines += _table(["知识点", "分类", "难度", "代码单元", "示例"], [
            [item["name"], item["category"], item["difficulty"], item["code_units"], "、".join(item["examples"])]
            for item in glossary["technical"]
        ])
    return lines


def _risk_section(report: dict) -> list[str]:
    lines = ["## 4. 风险热点", "", "修改这些代码前请先读懂上下游，并补齐测试。", ""]
    if not report["risks"]:
        return lines + ["未发现需要关注的结构风险。", ""]
    rows = []
    for item in report["risks"][:10]:
        factors = "、".join(f"{f['label']} {f['score']:.2f}" for f in item["factors"][:3])
        rows.append([LEVEL_LABELS.get(item["level"], item["level"]), item["name"], f"{item['path']}:{item['line']}",
                     f"{item['score']:.2f}", factors, item["recommendation"]])
    return lines + _table(["等级", "代码", "位置", "分数", "主要因素", "建议"], rows)


def _impact_section(report: dict) -> list[str]:
    impact = report.get("impact")
    if not impact:
        return []
    kinds = "、".join(f"{CHANGE_LABELS.get(k, k)} {v}" for k, v in impact["changes_by_kind"].items()) or "无"
    lines = ["## 5. 最近一次变更影响", "", f"- 对比快照：`{impact['baseline'][:8]}` → `{impact['current'][:8]}`",
             f"- 代码变更：{kinds}", f"- 受影响代码：{len(impact['impacted'])} 处；建议回归测试：{len(impact['tests'])} 个",
             f"- 需复核知识映射：{len(impact['reviews'])} 条"]
    if impact["scope_changed"]:
        lines.append("- 注意：两次分析的范围或配置不同，差异可能包含非代码因素。")
    lines.append("")
    if impact["impacted"]:
        lines += _table(["代码", "位置", "距离", "影响分"], [
            [i["name"], i["path"], i["distance"], f"{i['score']:.2f}"] for i in impact["impacted"][:15]])
    return lines


def _diagnostics_section(report: dict, number: int) -> list[str]:
    diagnostics = report["diagnostics"]
    lines = [f"## {number}. 诊断", ""]
    if not diagnostics["total"]:
        return lines + ["解析过程没有诊断信息。", ""]
    lines.append("按类型统计：" + "、".join(f"`{code}` {count}" for code, count in diagnostics["by_code"].items()))
    lines.append("")
    for item in diagnostics["items"][:30]:
        where = f"{item['path']}:{item['line']}" if item["path"] else "全局"
        lines.append(f"- `{item['code']}` {where} — {item['message']}")
    if diagnostics["total"] > 30:
        lines.append(f"- ……另有 {diagnostics['total'] - 30} 条，见 JSON 报告。")
    return lines + [""]


def to_markdown(report: dict, project_name: str) -> str:
    """Render the report as an onboarding handbook for a new team member."""
    summary = report["summary"]
    lines = [f"# {project_name} · 新成员上手手册", "",
             (f"> 由 Forest Atlas 离线生成 · 分析时间 {summary['created_at'][:19].replace('T', ' ') or '未知'}"
              f" · 快照 `{summary['analysis_id'][:8]}`"), ""]
    lines += _overview_section(report)
    lines += _plan_section(report)
    lines += _glossary_section(report)
    lines += _risk_section(report)
    impact = _impact_section(report)
    lines += impact
    lines += _diagnostics_section(report, 6 if impact else 5)
    lines += ["---", "", "说明：知识映射与风险均为基于静态分析的可解释估计，请结合代码评审使用。"]
    return "\n".join(lines) + "\n"
