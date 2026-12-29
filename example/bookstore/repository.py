"""订单持久化：仓储模式 + SQLite。"""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import closing

from .errors import OrderNotFoundError
from .models import Order, OrderStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    status TEXT NOT NULL,
    body TEXT NOT NULL
)
"""


class OrderRepository(ABC):
    """订单仓储接口，业务层只依赖它而不关心存储细节。"""

    @abstractmethod
    def save(self, order: Order) -> None: ...

    @abstractmethod
    def get(self, order_id: str) -> Order: ...

    @abstractmethod
    def list_by_status(self, status: OrderStatus) -> list[Order]: ...


class InMemoryOrderRepository(OrderRepository):
    """测试用内存仓储。"""

    def __init__(self) -> None:
        self._orders: dict[str, str] = {}

    def save(self, order: Order) -> None:
        self._orders[order.order_id] = order.to_json()

    def get(self, order_id: str) -> Order:
        try:
            return Order.from_json(self._orders[order_id])
        except KeyError:
            raise OrderNotFoundError(f"订单不存在：{order_id}", order_id=order_id) from None

    def list_by_status(self, status: OrderStatus) -> list[Order]:
        orders = (Order.from_json(text) for text in self._orders.values())
        return [order for order in orders if order.status is status]


class SqliteOrderRepository(OrderRepository):
    """基于 sqlite3 的订单仓储，使用参数化 SQL 与事务。"""

    def __init__(self, path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(SCHEMA)

    def save(self, order: Order) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO orders(order_id, customer, status, body) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(order_id) DO UPDATE SET status = excluded.status, body = excluded.body",
                (order.order_id, order.customer, order.status.name, order.to_json()),
            )

    def get(self, order_id: str) -> Order:
        row = self._conn.execute("SELECT body FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            raise OrderNotFoundError(f"订单不存在：{order_id}", order_id=order_id)
        return Order.from_json(row["body"])

    def list_by_status(self, status: OrderStatus) -> list[Order]:
        return [Order.from_json(row["body"]) for row in self.iter_rows("status = ?", (status.name,))]

    def iter_rows(self, where: str, params: tuple) -> Iterator[sqlite3.Row]:
        """游标分批读取，避免一次性加载全部订单。"""
        with closing(self._conn.cursor()) as cursor:
            cursor.execute(f"SELECT body FROM orders WHERE {where} ORDER BY order_id", params)
            while batch := cursor.fetchmany(100):
                yield from batch

    def close(self) -> None:
        self._conn.close()
