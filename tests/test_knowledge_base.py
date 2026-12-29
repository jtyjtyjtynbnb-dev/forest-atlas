from __future__ import annotations

from pathlib import Path

import pytest

from forest_atlas.application.service import AtlasService
from forest_atlas.domain.contracts import AtlasError
from forest_atlas.domain.embedding import chunk_text, cosine, embed_text
from forest_atlas.domain.knowledge_base import make_entry, validate_entries
from forest_atlas.domain.retrieval import Document, SearchIndex
from forest_atlas.domain.workspace import Workspace


def test_embedding_is_deterministic_and_normalised() -> None:
    first = embed_text("订单退款需要调用支付网关并回滚库存")
    assert first == embed_text("订单退款需要调用支付网关并回滚库存")
    assert abs(sum(value * value for value in first) - 1.0) < 1e-9
    related = cosine(first, embed_text("退款流程与支付回调"))
    unrelated = cosine(first, embed_text("用户登录密码哈希与权限校验"))
    assert related > unrelated


def test_chunk_text_respects_size_and_empty_input() -> None:
    text = "第一段说明。" * 120
    chunks = chunk_text(text, size=120, overlap=20)
    assert len(chunks) > 1
    assert all(0 < len(chunk) <= 120 for chunk in chunks)
    assert chunks[0].startswith("第一段说明")
    assert chunk_text("   ") == ()


def test_knowledge_entry_roundtrip_and_validation() -> None:
    entry = make_entry("退款流程", "订单退款需要调用支付网关。", tags=["退款", "支付"], now="2026-01-01T00:00:00+00:00")
    assert validate_entries([entry]) == [entry]

    workspace = Workspace(knowledge_base=[entry])
    assert Workspace.from_dict(workspace.to_dict()).knowledge_base == [entry]

    with pytest.raises(AtlasError):
        validate_entries([{**entry, "source": "unknown"}])
    with pytest.raises(AtlasError):
        validate_entries([{**entry, "tags": "bad"}])
    with pytest.raises(AtlasError):
        validate_entries([{**entry, "unexpected": True}])
    with pytest.raises(AtlasError):
        Workspace.from_dict({"knowledge_base": "bad"})


def test_search_ranks_relevant_knowledge_first() -> None:
    index = SearchIndex([
        Document("kb:1", "knowledge_base", "退款流程", "订单退款需要调用支付网关，并回滚库存。", ref="1"),
        Document("kb:2", "knowledge_base", "库存预占", "下单时预占库存，支付成功后扣减。", ref="2"),
        Document("code:1", "code", "OrderService.pay", "处理支付回调并更新订单状态。", ref="n1"),
    ])
    hits = index.search("退款怎么处理", top_k=3)
    assert hits
    assert hits[0].document.title == "退款流程"
    assert hits[0].lexical > 0
    assert index.search("支付", kinds=["code"])[0].document.kind == "code"
    assert index.search("   ") == ()


def test_service_explains_code_and_builds_rag_answer(tmp_path: Path, sample_project: Path) -> None:
    service = AtlasService(data_dir=tmp_path / "data", database_url="memory://")
    project_id = service.init_project(sample_project)
    snapshot = service.analyze(project_id)
    view = service.view(snapshot, service.workspace(project_id))

    node = next(item for item in view.product_nodes if item.kind == "function")
    explanation = service.explain_node(view, node.key)
    assert node.name in explanation
    assert "涉及知识" in explanation
    assert "源码摘录" in explanation or "依赖关系" in explanation

    workspace = service.save_knowledge_entry(
        project_id, "仓储保存说明", "Repository.save 会把值写入 SQLite，并返回当前条数。",
        source="manual", tags=["仓储", "SQLite"],
    )
    assert workspace.knowledge_base[0]["title"] == "仓储保存说明"

    view = service.view(snapshot, service.workspace(project_id))
    index = service.knowledge_index(view)
    assert index.stats()["documents"] > 0
    answer = service.answer_question(view, index, "Repository 的 save 做了什么", top_k=5)
    assert answer.hits
    assert "检索式解答" in answer.markdown
    assert "依据" in answer.markdown
    assert answer.summary


def test_code_answer_can_be_saved_updated_and_deleted(tmp_path: Path, sample_project: Path) -> None:
    service = AtlasService(data_dir=tmp_path / "data", database_url="memory://")
    project_id = service.init_project(sample_project)
    snapshot = service.analyze(project_id)
    view = service.view(snapshot, service.workspace(project_id))
    node = next(item for item in view.product_nodes if item.kind == "function")

    workspace = service.save_knowledge_entry(
        project_id, f"{node.name} · 代码解答", "这是第一版解答。", source="code_answer", node_key=node.key,
    )
    assert len(workspace.knowledge_base) == 1
    view = service.view(snapshot, service.workspace(project_id))
    existing = service.find_code_answer_entry(view, node.key)
    assert existing is not None
    assert existing["content"] == "这是第一版解答。"

    updated = service.save_knowledge_entry(
        project_id, f"{node.name} · 代码解答", "这是更新后的解答。", source="code_answer",
        node_key=node.key, entry_id=existing["id"],
    )
    assert len(updated.knowledge_base) == 1
    assert updated.knowledge_base[0]["content"] == "这是更新后的解答。"
    assert updated.knowledge_base[0]["created_at"] == existing["created_at"]

    removed = service.delete_knowledge_entry(project_id, existing["id"])
    assert removed.knowledge_base == []
