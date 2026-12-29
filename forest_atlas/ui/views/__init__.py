"""Page modules. Each exposes ``render(ctx: AppContext) -> None``; ``PAGES`` defines navigation order."""

from __future__ import annotations

from forest_atlas.ui.views import (
    business,
    code_map,
    export,
    forest,
    impact,
    knowledge,
    learning,
    mapping,
    overview,
    risk,
)

PAGES = (
    ("概览", overview),
    ("学习路线", learning),
    ("业务知识", business),
    ("代码图谱", code_map),
    ("知识库", knowledge),
    ("知识森林", forest),
    ("映射", mapping),
    ("风险", risk),
    ("变更影响", impact),
    ("导出", export),
)
