from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from forest_atlas.domain.models import AtlasError


def _service(args: argparse.Namespace):
    from forest_atlas.application.service import AtlasService

    data_dir = args.data_dir or os.getenv("FOREST_ATLAS_DATA_DIR")
    return AtlasService(data_dir, database_url=args.database_url)


def _print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _plan(service, args: argparse.Namespace) -> None:
    view = service.view(service.snapshot(args.project_id))
    mastery = {item: 1.0 for item in (args.mastered or [])}
    plan = service.learning_plan(view, mastery, args.target, args.budget)
    for stage, name in enumerate(plan.stage_names):
        steps = [step for step in plan.steps if step.stage == stage]
        print(f"\n== {name} · {sum(step.minutes for step in steps)} 分钟 ==")
        for step in steps:
            tag = "知识" if step.kind == "knowledge" else ("略读" if step.skim else "代码")
            print(f"  [{tag}] {step.title}  ({step.minutes} 分钟)  {step.reason}")
    for warning in plan.warnings:
        print(f"! {warning}")


def _risks(service, args: argparse.Namespace) -> None:
    view = service.view(service.snapshot(args.project_id))
    for item in view.risks[: args.limit]:
        top = "；".join(f"{f.label} {f.score:.2f}" for f in item.factors[:3])
        print(f"{item.level:<6} {item.score:.2f}  {item.name}  ({item.path}:{item.line})  {top}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forest-atlas", description="本机 Python 代码知识森林")
    parser.add_argument("--data-dir", default=None, help="数据目录，默认 ~/.forest-atlas")
    parser.add_argument("--database-url", default=None,
                        help="存储地址：默认 SQLite；也可用 sqlite:///path、memory://、mysql+pymysql://…")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="登记项目目录")
    init.add_argument("root")
    init.add_argument("--project-id")
    analyze = sub.add_parser("analyze", help="分析项目并保存快照")
    analyze.add_argument("project_id")
    sub.add_parser("projects", help="列出项目")
    runs = sub.add_parser("runs", help="列出分析历史")
    runs.add_argument("project_id")
    plan = sub.add_parser("plan", help="生成学习路线")
    plan.add_argument("project_id")
    plan.add_argument("--mastered", nargs="*", help="已掌握的知识点 ID")
    plan.add_argument("--target", help="目标节点 key")
    plan.add_argument("--budget", type=int, help="时间预算（分钟）")
    risks = sub.add_parser("risks", help="结构风险排行")
    risks.add_argument("project_id")
    risks.add_argument("--limit", type=int, default=20)
    compare = sub.add_parser("compare", help="比较两次分析的变更影响")
    compare.add_argument("project_id")
    compare.add_argument("baseline")
    compare.add_argument("current")
    terms = sub.add_parser("terms", help="挖掘候选业务术语")
    terms.add_argument("project_id")
    backup = sub.add_parser("backup", help="备份数据库")
    backup.add_argument("destination")
    args = parser.parse_args(argv)
    try:
        service = _service(args)
        if args.command == "init":
            print(service.init_project(args.root, args.project_id))
        elif args.command == "analyze":
            snapshot = service.analyze(args.project_id)
            _print({"analysis_id": snapshot.analysis_id, "coverage": snapshot.coverage, "counts": snapshot.counts})
        elif args.command == "projects":
            _print(service.list_projects())
        elif args.command == "runs":
            _print(service.list_runs(args.project_id))
        elif args.command == "plan":
            _plan(service, args)
        elif args.command == "risks":
            _risks(service, args)
        elif args.command == "compare":
            impact = service.compare(args.project_id, args.baseline, args.current)
            _print({"changes": [c.__dict__ for c in impact.changes], "impacted": [i.__dict__ for i in impact.impacted],
                    "tests": [t.name for t in impact.tests], "reviews": [r.__dict__ for r in impact.reviews]})
        elif args.command == "terms":
            view = service.view(service.snapshot(args.project_id))
            _print([item.__dict__ for item in service.suggest_terms(view)])
        elif args.command == "backup":
            print(service.backup(Path(args.destination)))
        return 0
    except AtlasError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
