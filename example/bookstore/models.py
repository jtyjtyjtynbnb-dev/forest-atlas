"""图书、金额与订单等领域模型。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum, auto
from functools import total_ordering

ISBN_PATTERN = re.compile(r"^97[89]\d{10}$")


def utc_now() -> datetime:
    return datetime.now(UTC)


class OrderStatus(Enum):
    """订单状态机。"""

    PENDING = auto()
    PAID = auto()
    SHIPPED = auto()
    REFUNDED = auto()
    CANCELLED = auto()

    def can_transition(self, target: OrderStatus) -> bool:
        return target in TRANSITIONS[self]


TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset({OrderStatus.PAID, OrderStatus.CANCELLED}),
    OrderStatus.PAID: frozenset({OrderStatus.SHIPPED, OrderStatus.REFUNDED}),
    OrderStatus.SHIPPED: frozenset({OrderStatus.REFUNDED}),
    OrderStatus.REFUNDED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


@total_ordering
@dataclass(frozen=True)
class Money:
    """以分为单位的不可变金额，支持加减乘与比较运算符。"""

    cents: int
    currency: str = "CNY"

    @classmethod
    def of(cls, amount: str | int, currency: str = "CNY") -> Money:
        value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return cls(int(value * 100), currency)

    def __add__(self, other: Money) -> Money:
        self._check_currency(other)
        return Money(self.cents + other.cents, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._check_currency(other)
        return Money(self.cents - other.cents, self.currency)

    def __mul__(self, quantity: int) -> Money:
        return Money(self.cents * quantity, self.currency)

    def __lt__(self, other: Money) -> bool:
        self._check_currency(other)
        return self.cents < other.cents

    def __str__(self) -> str:
        return f"{self.cents / 100:.2f} {self.currency}"

    def _check_currency(self, other: Money) -> None:
        if other.currency != self.currency:
            raise ValueError(f"币种不一致：{self.currency} / {other.currency}")


@dataclass(frozen=True)
class Book:
    """图书目录条目。"""

    isbn: str
    title: str
    price: Money
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not ISBN_PATTERN.match(self.isbn):
            raise ValueError(f"ISBN 格式错误：{self.isbn}")


@dataclass
class OrderLine:
    """订单明细行。"""

    isbn: str
    quantity: int
    unit_price: Money

    @property
    def subtotal(self) -> Money:
        return self.unit_price * self.quantity


@dataclass
class Order:
    """客户订单聚合根。"""

    order_id: str
    customer: str
    lines: list[OrderLine] = field(default_factory=list)
    status: OrderStatus = OrderStatus.PENDING
    coupon_code: str | None = None
    discount: Money = Money(0)
    created_at: datetime = field(default_factory=utc_now)

    @property
    def total(self) -> Money:
        gross = sum((line.subtotal for line in self.lines), Money(0))
        return gross - self.discount if self.discount < gross else Money(0)

    def transition(self, target: OrderStatus) -> None:
        if not self.status.can_transition(target):
            raise ValueError(f"非法状态流转：{self.status.name} → {target.name}")
        self.status = target

    def to_json(self) -> str:
        payload = asdict(self)
        payload["status"] = self.status.name
        payload["created_at"] = self.created_at.isoformat()
        return json.dumps(payload, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> Order:
        payload = json.loads(text)
        lines = [OrderLine(item["isbn"], item["quantity"], Money(**item["unit_price"])) for item in payload["lines"]]
        return cls(
            order_id=payload["order_id"],
            customer=payload["customer"],
            lines=lines,
            status=OrderStatus[payload["status"]],
            coupon_code=payload["coupon_code"],
            discount=Money(**payload["discount"]),
            created_at=datetime.fromisoformat(payload["created_at"]),
        )
