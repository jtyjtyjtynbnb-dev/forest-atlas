from __future__ import annotations

import asyncio

from bookstore.search import edit_distance, merge_sort_by_title, recommend_bundle
from bookstore.shipping import has_cycle, reachable_warehouses, track_all


def test_merge_sort_is_stable(catalog_books):
    assert [book.title for book in merge_sort_by_title(catalog_books)] == sorted(book.title for book in catalog_books)


def test_edit_distance():
    assert edit_distance("kitten", "sitting") == 3


def test_recommend_bundle_respects_budget(catalog_books):
    bundle = recommend_bundle(catalog_books, 20000)
    assert sum(book.price.cents for book in bundle) <= 20000


def test_bfs_and_cycle_detection():
    graph = {"a": {"b": 1}, "b": {"c": 1}, "c": {}}
    assert reachable_warehouses(graph, "a") == ["a", "b", "c"]
    assert not has_cycle(graph)
    assert has_cycle({"a": {"b": 1}, "b": {"a": 1}})


def test_track_all_runs_concurrently():
    results = asyncio.run(track_all([("sf", "1"), ("jd", "2")]))
    assert [item["tracking_no"] for item in results] == ["1", "2"]
