from __future__ import annotations

import time

import pytest

from forest_atlas.adapters.python_parser import PythonParser
from forest_atlas.domain.learning_path import LearningPathPlanner, segment_stages
from forest_atlas.domain.models import AtlasError, Edge, KnowledgePoint, MappingResult, Node, node_key


def make_node(path: str, kind: str, name: str, parent: Node | None = None, loc: int = 10,
              complexity: int = 1) -> Node:
    return Node(node_key("p", path, kind, name), path, kind, name, 1, max(1, loc), "fp", complexity=complexity,
                loc=loc, parent=parent.key if parent else "")


def dep(source: Node, target: Node, kind: str = "call") -> Edge:
    return Edge(source.key, target.key, kind, source.path, 1)


def point(kid: str, difficulty: int = 1, minutes: int = 20, prerequisites: tuple[str, ...] = ()) -> KnowledgePoint:
    return KnowledgePoint(kid, f"知识{kid}", "general", difficulty, estimated_minutes=minutes,
                          prerequisites=prerequisites)


def code_titles(plan) -> list[str]:
    return [step.title for step in plan.steps if step.kind == "code"]


@pytest.fixture
def chain():
    module = make_node("app.py", "module", "app", loc=40)
    low = make_node("app.py", "function", "low", module)
    mid = make_node("app.py", "function", "mid", module)
    high = make_node("app.py", "function", "high", module)
    return module, low, mid, high


def test_dependency_first(chain):
    module, low, mid, high = chain
    difficulty = {low.key: 4.0, mid.key: 3.0, high.key: 1.0}
    plan = LearningPathPlanner().plan([module, low, mid, high], [dep(high, mid), dep(mid, low)], {}, [],
                                      difficulty=difficulty)
    assert code_titles(plan) == ["low", "mid", "high"]
    assert all(step.kind == "code" for step in plan.steps)
    assert "在其依赖 low 之后阅读" in plan.steps[1].reason


def test_easy_first_tie_break(chain):
    module, low, mid, high = chain
    difficulty = {low.key: 3.0, mid.key: 1.0, high.key: 2.0}
    plan = LearningPathPlanner().plan([module, low, mid, high], [], {}, [], difficulty=difficulty)
    assert code_titles(plan) == ["mid", "high", "low"]


def test_cycle_becomes_joint_step(chain):
    module, low, mid, high = chain
    edges = [dep(low, mid), dep(mid, low), dep(high, low)]
    plan = LearningPathPlanner().plan([module, low, mid, high], edges, {}, [])
    code = [step for step in plan.steps if step.kind == "code"]
    assert len(code) == 2
    joint = code[0]
    assert set(joint.node_keys) == {low.key, mid.key}
    assert joint.key == min(low.key, mid.key)
    assert "联合阅读" in joint.reason
    assert code[1].title == "high"
    assert any("循环依赖" in warning and "联合阅读" in warning for warning in plan.warnings)


def test_target_scope_includes_contained_and_dependencies():
    module = make_node("m.py", "module", "m", loc=50)
    base = make_node("m.py", "class", "Base", module)
    service = make_node("m.py", "class", "Service", module)
    method = make_node("m.py", "function", "Service.run", service)
    helper = make_node("m.py", "function", "helper", module)
    unrelated = make_node("m.py", "function", "unrelated", module)
    user = make_node("m.py", "function", "user", module)
    nodes = [module, base, service, method, helper, unrelated, user]
    edges = [dep(service, base, "inherits"), dep(method, helper), dep(user, service)]
    plan = LearningPathPlanner().plan(nodes, edges, {}, [], target=service.key)
    titles = code_titles(plan)
    assert set(titles) == {"Base", "Service", "helper"}
    assert titles[-1] == "Service"
    service_step = next(step for step in plan.steps if step.title == "Service")
    assert service_step.node_keys == (service.key, method.key)
    assert "学习目标" in service_step.reason

    method_plan = LearningPathPlanner().plan(nodes, edges, {}, [], target=method.key)
    assert set(code_titles(method_plan)) == {"Base", "Service", "helper"}

    module_plan = LearningPathPlanner().plan(nodes, edges, {}, [], target=module.key)
    assert "m" in code_titles(module_plan)
    assert set(code_titles(module_plan)) == {"m", "Base", "Service", "helper", "unrelated", "user"}


def test_knowledge_inserted_just_in_time(chain):
    module, easy, hard, _ = chain
    points = {"K1": point("K1"), "K2": point("K2", 2, prerequisites=("K1",))}
    mappings = [MappingResult(hard.key, "K2", 0.9)]
    difficulty = {easy.key: 1.0, hard.key: 3.0}
    plan = LearningPathPlanner().plan([module, easy, hard], [], points, mappings, difficulty=difficulty)
    assert [(step.kind, step.key) for step in plan.steps] == [
        ("code", easy.key), ("knowledge", "K1"), ("knowledge", "K2"), ("code", hard.key)]
    k1, k2 = plan.steps[1], plan.steps[2]
    assert "为阅读 mid 需要" in k1.reason and "前置知识" in k1.reason
    assert "为阅读 mid 需要" in k2.reason
    assert k2.node_keys == (hard.key,)
    assert plan.steps[3].knowledge_ids == ("K2",)
    assert k1.minutes == 20


def test_mastery_removes_knowledge_and_triggers_skim(chain):
    module, easy, hard, _ = chain
    points = {"K1": point("K1"), "K2": point("K2", 2, prerequisites=("K1",))}
    mappings = [MappingResult(hard.key, "K2", 0.9)]
    difficulty = {easy.key: 1.0, hard.key: 2.0}
    planner = LearningPathPlanner()
    partial = planner.plan([module, easy, hard], [], points, mappings, {"K1": 0.9, "K2": 0.5}, difficulty=difficulty)
    knowledge = [step for step in partial.steps if step.kind == "knowledge"]
    assert [step.key for step in knowledge] == ["K2"]
    assert knowledge[0].minutes == 10
    hard_step = next(step for step in partial.steps if step.key == hard.key)
    assert not hard_step.skim

    mastered = planner.plan([module, easy, hard], [], points, mappings, {"K1": 1.0, "K2": 0.8}, difficulty=difficulty)
    assert all(step.kind == "code" for step in mastered.steps)
    hard_step = next(step for step in mastered.steps if step.key == hard.key)
    assert hard_step.skim and "略读" in hard_step.reason
    assert hard_step.minutes < LearningPathPlanner({"skim_factor": 1.0}).plan(
        [module, easy, hard], [], points, mappings, {"K1": 1.0, "K2": 0.8}, difficulty=difficulty
    ).steps[-1].minutes


def test_knowledge_cycle_broken_and_reported(chain):
    module, low, _, _ = chain
    points = {"A": point("A", prerequisites=("B",)), "B": point("B", prerequisites=("A",))}
    plan = LearningPathPlanner().plan([module, low], [], points, [MappingResult(low.key, "A", 0.9)])
    assert len(plan.removed_prerequisites) == 1
    assert plan.removed_prerequisites[0][:2] in {("A", "B"), ("B", "A")}
    assert any("存在环" in warning for warning in plan.warnings)
    expected = ["A"] if plan.removed_prerequisites[0][:2] == ("B", "A") else ["B", "A"]
    assert [step.key for step in plan.steps if step.kind == "knowledge"] == expected
    assert plan.steps[-1].kind == "code"


def test_budget_truncation_keeps_dependency_closure():
    module = make_node("b.py", "module", "b", loc=500)
    a = make_node("b.py", "function", "a", module, loc=40)
    b = make_node("b.py", "function", "b_fn", module, loc=40)
    c = make_node("b.py", "function", "c", module, loc=40)
    lone = make_node("b.py", "function", "lone", module, loc=200)
    nodes = [module, a, b, c, lone]
    edges = [dep(c, b), dep(b, a)]
    planner = LearningPathPlanner()
    full = planner.plan(nodes, edges, {}, [])
    assert not full.truncated and full.coverage == 1.0
    by_title = {step.title: step for step in full.steps}
    budget = by_title["a"].minutes + by_title["b_fn"].minutes + by_title["c"].minutes
    assert by_title["lone"].minutes > 0
    plan = planner.plan(nodes, edges, {}, [], budget_minutes=budget)
    assert plan.truncated
    assert 0 < plan.coverage < 1
    assert plan.total_minutes <= budget
    titles = code_titles(plan)
    assert titles == ["a", "b_fn", "c"]
    assert any("时间预算" in warning for warning in plan.warnings)

    small = planner.plan(nodes, edges, {}, [], budget_minutes=by_title["a"].minutes + by_title["b_fn"].minutes)
    kept = code_titles(small)
    if "c" in kept:
        assert {"a", "b_fn"} <= set(kept)
    if "b_fn" in kept:
        assert "a" in kept


def test_budget_counts_required_knowledge(chain):
    module, low, mid, _ = chain
    points = {"K": point("K", minutes=500)}
    plan = LearningPathPlanner().plan([module, low, mid], [], points, [MappingResult(mid.key, "K", 0.9)],
                                      budget_minutes=100)
    assert plan.truncated
    assert code_titles(plan) == ["low"]
    assert all(step.kind == "code" for step in plan.steps)


def test_dp_segmentation_boundaries():
    values = [1, 1.2, 1, 3, 3.1, 3, 5, 5, 4.9]
    assert segment_stages(values, 3, 2) == (0, 0, 0, 1, 1, 1, 2, 2, 2)
    assert segment_stages([1, 1, 5, 5], 3, 2) == (0, 0, 1, 1)
    assert segment_stages([2.0], 3, 2) == (0,)
    assert segment_stages([], 3, 2) == ()
    blocked = segment_stages([1.0] * 500 + [5.0] * 500, 3, 2, max_items=100)
    assert len(blocked) == 1000 and blocked[0] == 0 and blocked[-1] == max(blocked)
    assert blocked[499] != blocked[500]


def test_plan_stages_follow_difficulty():
    module = make_node("s.py", "module", "s", loc=100)
    functions = [make_node("s.py", "function", f"f{index}", module) for index in range(6)]
    difficulty = {node.key: value for node, value in zip(functions, [1, 1, 3, 3, 5, 5])}
    plan = LearningPathPlanner().plan([module, *functions], [], {}, [], difficulty=difficulty)
    assert plan.stage_names == ("入门", "进阶", "深入")
    assert [step.stage for step in plan.steps] == [0, 0, 1, 1, 2, 2]
    assert [step.stage_name for step in plan.steps][:2] == ["入门", "入门"]

    few = LearningPathPlanner().plan([module, *functions[:2]], [], {}, [], difficulty=difficulty)
    assert few.stage_names == ("入门",)


def test_deterministic_and_stable_keys():
    module = make_node("d.py", "module", "d", loc=100)
    functions = [make_node("d.py", "function", f"f{index}", module, complexity=index % 3 + 1) for index in range(8)]
    klass = make_node("d.py", "class", "K", module)
    method = make_node("d.py", "function", "K.m", klass)
    nodes = [module, *functions, klass, method]
    edges = [dep(functions[i], functions[(i * 3 + 1) % 8]) for i in range(8)] + [dep(method, functions[0])]
    points = {"X": point("X"), "Y": point("Y", prerequisites=("X",))}
    mappings = [MappingResult(method.key, "Y", 0.8), MappingResult(functions[2].key, "X", 0.8)]
    planner = LearningPathPlanner()
    first = planner.plan(nodes, edges, points, mappings)
    second = planner.plan(list(reversed(nodes)), list(reversed(edges)), points, list(reversed(mappings)))
    assert first == second
    class_step = next(step for step in first.steps if klass.key in step.node_keys)
    assert class_step.key == klass.key
    mastered = planner.plan(nodes, edges, points, mappings, {"X": 1.0, "Y": 1.0})
    code_keys = {step.key for step in first.steps if step.kind == "code"}
    assert {step.key for step in mastered.steps if step.kind == "code"} == code_keys
    knowledge_keys = [step.key for step in first.steps if step.kind == "knowledge"]
    assert sorted(knowledge_keys) == ["X", "Y"]


def test_unknown_target_raises(chain):
    with pytest.raises(AtlasError) as info:
        LearningPathPlanner().plan(list(chain), [], {}, [], target="missing")
    assert info.value.code == "unknown_target"


def test_empty_input():
    plan = LearningPathPlanner().plan([], [], {}, [])
    assert plan.steps == () and plan.total_minutes == 0 and not plan.truncated and plan.coverage == 1.0


def test_tests_excluded_with_warning(chain):
    module, low, _, _ = chain
    test_module = make_node("tests/test_app.py", "module", "tests.test_app")
    test_fn = make_node("tests/test_app.py", "function", "test_low", test_module)
    plan = LearningPathPlanner().plan([module, low, test_module, test_fn], [dep(test_fn, low)], {}, [])
    assert code_titles(plan) == ["low"]
    assert any("测试" in warning for warning in plan.warnings)


def test_code_minutes_use_config(chain):
    module, low, _, _ = chain
    planner = LearningPathPlanner({"code_minutes": {"base": 50}, "skim_factor": 1.0})
    plan = planner.plan([module, low], [], {}, [])
    assert plan.steps[0].minutes >= 50


def test_performance_three_thousand_nodes():
    nodes = []
    edges = []
    for m in range(100):
        module = make_node(f"pkg/m{m}.py", "module", f"pkg.m{m}", loc=300)
        nodes.append(module)
        for f in range(29):
            function = make_node(f"pkg/m{m}.py", "function", f"pkg.m{m}.f{f}", module, complexity=f % 7 + 1)
            nodes.append(function)
    functions = [node for node in nodes if node.kind == "function"]
    for index, function in enumerate(functions):
        edges.append(dep(function, functions[(index * 7 + 3) % len(functions)]))
        if index % 5 == 0:
            edges.append(dep(function, functions[index // 2]))
    points = {f"K{i}": point(f"K{i}", i % 5 + 1, prerequisites=(f"K{i - 1}",) if i else ()) for i in range(40)}
    mappings = [MappingResult(function.key, f"K{index % 40}", 0.8) for index, function in enumerate(functions[::3])]
    started = time.perf_counter()
    plan = LearningPathPlanner().plan(nodes, edges, points, mappings, budget_minutes=600)
    elapsed = time.perf_counter() - started
    assert plan.steps
    assert elapsed < 3.0


def test_sample_project_integration(sample_project):
    result = PythonParser(sample_project).parse()
    by_name = {node.qualified_name: node for node in result.nodes}
    points = {"oop": point("oop"), "db": point("db", 2, prerequisites=("oop",)), "search": point("search", 3)}
    mappings = [MappingResult(by_name["Repository"].key, "oop", 0.9),
                MappingResult(by_name["Repository.save"].key, "db", 0.8),
                MappingResult(by_name["binary_search"].key, "search", 0.7)]
    plan = LearningPathPlanner().plan(result.nodes, result.edges, points, mappings)
    titles = code_titles(plan)
    assert titles.index("Repository") < titles.index("run")
    assert titles.index("binary_search") < titles.index("run")
    assert all(not path.startswith("tests/") for step in plan.steps for path in step.files)
    assert "test_run" not in titles
    keys = [step.key for step in plan.steps]
    assert keys.index("oop") < keys.index("db") < keys.index(by_name["Repository"].key)

    targeted = LearningPathPlanner().plan(result.nodes, result.edges, points, mappings, target=by_name["run"].key)
    assert set(code_titles(targeted)) == {"Repository", "binary_search", "run"}
