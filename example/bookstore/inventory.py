"""线程安全的库存管理：预占、出库、释放与低库存预警。"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

from .errors import OutOfStockError

logger = logging.getLogger(__name__)


class Inventory:
    """按 ISBN 记录在库数量与预占数量，所有修改都在锁内完成。"""

    def __init__(self, low_stock_threshold: int = 3) -> None:
        self._on_hand: defaultdict[str, int] = defaultdict(int)
        self._reserved: defaultdict[str, int] = defaultdict(int)
        self._lock = threading.RLock()
        self.low_stock_threshold = low_stock_threshold

    def restock(self, isbn: str, quantity: int) -> None:
        if quantity <= 0:
            raise ValueError("补货数量必须为正数")
        with self._lock:
            self._on_hand[isbn] += quantity
        logger.info("补货 %s × %d", isbn, quantity)

    def available(self, isbn: str) -> int:
        with self._lock:
            return self._on_hand[isbn] - self._reserved[isbn]

    def reserve(self, isbn: str, quantity: int) -> None:
        with self._lock:
            free = self.available(isbn)
            if quantity > free:
                raise OutOfStockError(isbn, quantity, free)
            self._reserved[isbn] += quantity

    def release(self, isbn: str, quantity: int) -> None:
        with self._lock:
            self._reserved[isbn] = max(0, self._reserved[isbn] - quantity)

    def fulfil(self, isbn: str, quantity: int) -> None:
        with self._lock:
            self._reserved[isbn] -= quantity
            self._on_hand[isbn] -= quantity

    @contextmanager
    def reservation(self, items: dict[str, int]) -> Iterator[None]:
        """预占多本图书；预占或块内逻辑失败时全部释放。"""
        taken: list[tuple[str, int]] = []
        try:
            for isbn, quantity in items.items():
                self.reserve(isbn, quantity)
                taken.append((isbn, quantity))
            yield
        except BaseException:
            for isbn, quantity in reversed(taken):
                self.release(isbn, quantity)
            raise

    def iter_low_stock(self) -> Iterator[tuple[str, int]]:
        """按 ISBN 顺序逐个产出低库存图书。"""
        with self._lock:
            isbns = sorted(self._on_hand)
        for isbn in isbns:
            free = self.available(isbn)
            if free <= self.low_stock_threshold:
                yield isbn, free
