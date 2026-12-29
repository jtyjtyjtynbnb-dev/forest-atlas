# 代码知识森林结构边界 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将主代码图和风险范围从测试/示例/脚本中分离，并收紧 UI 与领域契约边界。

**Architecture:** 在 application 层定义项目范围和图谱投影，完整快照仍由解析器保留；domain 契约通过新模块承载，旧 `models.py` 只保留兼容导出。

**Tech Stack:** Python 3.12、dataclasses、现有 Streamlit、pytest。

**Spec:** `docs/superpowers/specs/2026-09-29-structure-boundaries-design.md`

## Global Constraints

- 不改变现有业务算法结果和存储协议。
- 保留 `forest_atlas.domain.models` 兼容导出。
- 测试节点保留用于测试缺口，但不进入主代码图。

### Task 1: Scope Projection

**Files:**
- Create: `forest_atlas/application/scope.py`
- Modify: `forest_atlas/application/service.py`
- Test: `tests/test_scope.py`

- [ ] 增加辅助根目录判定和产品节点集合。
- [ ] 在 `AtlasView` 暴露 `product_nodes` 与 `risk_nodes`。
- [ ] 验证当前仓库 product/example/tests 的边界。

### Task 2: Domain Contract Split

**Files:**
- Create: `forest_atlas/domain/contracts.py`
- Create: `forest_atlas/domain/workspace.py`
- Create: `forest_atlas/domain/snapshot.py`
- Modify: `forest_atlas/domain/models.py`
- Test: `tests/test_models_compat.py`

- [ ] 移动契约实现并保留旧模块导出。
- [ ] 验证快照序列化、校验和旧 import。

### Task 3: UI Boundary

**Files:**
- Create: `forest_atlas/application/graph_projection.py`
- Modify: `forest_atlas/ui/graph_view.py`
- Modify: `forest_atlas/ui/views/code_map.py`
- Modify: `forest_atlas/ui/views/forest.py`
- Test: `tests/test_graph_view.py`

- [ ] UI 使用应用层投影和范围节点。
- [ ] 维持现有图谱交互和数据格式。

### Task 4: Verification

- [ ] 运行范围、模型、图谱、风险和 UI 测试。
- [ ] 运行全量 pytest，单独记录仓库原有收集问题。
- [ ] 运行 ruff 和 py_compile。
