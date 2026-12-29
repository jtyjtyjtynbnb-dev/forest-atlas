"""图书检索与推荐算法：二分查找、归并排序、编辑距离、背包推荐。"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from functools import cache

from .models import Book


def binary_search_price(prices: Sequence[int], budget: int) -> int:
    """二分查找：返回价格不超过预算的最后一个下标，没有则 -1。"""
    low, high = 0, len(prices) - 1
    answer = -1
    while low <= high:
        mid = (low + high) // 2
        if prices[mid] <= budget:
            answer = mid
            low = mid + 1
        else:
            high = mid - 1
    return answer


def books_in_price_range(books: Sequence[Book], low_cents: int, high_cents: int) -> list[Book]:
    ordered = sorted(books, key=lambda book: book.price.cents)
    keys = [book.price.cents for book in ordered]
    return ordered[bisect.bisect_left(keys, low_cents):bisect.bisect_right(keys, high_cents)]


def merge_sort_by_title(books: list[Book]) -> list[Book]:
    """归并排序（稳定），按书名递归分治排序。"""
    if len(books) <= 1:
        return list(books)
    middle = len(books) // 2
    left = merge_sort_by_title(books[:middle])
    right = merge_sort_by_title(books[middle:])
    merged: list[Book] = []
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i].title <= right[j].title:
            merged.append(left[i])
            i += 1
        else:
            merged.append(right[j])
            j += 1
    merged.extend(left[i:])
    merged.extend(right[j:])
    return merged


def edit_distance(source: str, target: str) -> int:
    """编辑距离（Levenshtein），动态规划滚动数组实现，用于书名模糊搜索。"""
    previous = list(range(len(target) + 1))
    for i, char_a in enumerate(source, start=1):
        current = [i] + [0] * len(target)
        for j, char_b in enumerate(target, start=1):
            cost = 0 if char_a == char_b else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
        previous = current
    return previous[-1]


def fuzzy_title_search(books: Sequence[Book], query: str, max_distance: int = 2) -> list[Book]:
    scored = [(edit_distance(book.title.lower(), query.lower()), book.title, book) for book in books]
    return [book for distance, _, book in sorted(scored, key=lambda row: row[:2]) if distance <= max_distance]


def recommend_bundle(books: Sequence[Book], budget_cents: int) -> list[Book]:
    """0/1 背包动态规划：在预算内选出标签覆盖最多的图书组合（记忆化递归）。"""
    items = tuple(books)

    @cache
    def best(index: int, remaining: int) -> tuple[int, tuple[int, ...]]:
        if index == len(items) or remaining <= 0:
            return 0, ()
        skip = best(index + 1, remaining)
        cost = items[index].price.cents
        if cost > remaining:
            return skip
        value, chosen = best(index + 1, remaining - cost)
        take = (value + len(items[index].tags) + 1, (index, *chosen))
        return max(skip, take)

    return [items[index] for index in best(0, budget_cents)[1]]
