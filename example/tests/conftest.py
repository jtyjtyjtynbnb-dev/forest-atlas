from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bookstore import Book, Inventory, Money, OrderLine, OrderService, SqliteOrderRepository


@pytest.fixture
def catalog_books() -> list[Book]:
    return [
        Book("9787111111111", "Python 编程", Money.of("59.00"), ("python",)),
        Book("9787222222222", "算法导论", Money.of("128.00"), ("algorithm", "classic")),
        Book("9787333333333", "流畅的 Python", Money.of("99.00"), ("python", "advanced")),
    ]


@pytest.fixture
def service(catalog_books: list[Book]) -> OrderService:
    inventory = Inventory()
    for book in catalog_books:
        inventory.restock(book.isbn, 5)
    return OrderService(SqliteOrderRepository(), inventory)


@pytest.fixture
def one_line(catalog_books: list[Book]) -> list[OrderLine]:
    return [OrderLine(catalog_books[0].isbn, 2, catalog_books[0].price)]
