"""定价：折扣策略、优惠券工厂与税率查询。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import ClassVar

from .errors import InvalidCouponError
from .models import Money, Order

CouponBuilder = Callable[[str], "DiscountStrategy"]


class DiscountStrategy(ABC):
    """折扣策略接口：不同优惠规则可互换。"""

    @abstractmethod
    def discount(self, order: Order) -> Money:
        """返回应减免的金额。"""


class NoDiscount(DiscountStrategy):
    """无优惠策略。"""

    def discount(self, order: Order) -> Money:
        return Money(0)


class PercentageCoupon(DiscountStrategy):
    """按比例打折的优惠券策略。"""

    def __init__(self, percent: int, expires: date | None = None) -> None:
        if not 0 < percent < 100:
            raise InvalidCouponError(f"折扣比例无效：{percent}")
        self.percent = percent
        self.expires = expires

    def discount(self, order: Order) -> Money:
        if self.expires and datetime.now(UTC).date() > self.expires:
            raise InvalidCouponError("优惠券已过期", order_id=order.order_id)
        return Money(order.total.cents * self.percent // 100)


class FixedAmountCoupon(DiscountStrategy):
    """满减优惠券策略：满 threshold 减 amount。"""

    def __init__(self, amount: Money, threshold: Money) -> None:
        self.amount = amount
        self.threshold = threshold

    def discount(self, order: Order) -> Money:
        return Money(0) if order.total < self.threshold else self.amount


class CouponFactory:
    """优惠券工厂：按券码前缀注册并创建折扣策略。"""

    _registry: ClassVar[dict[str, CouponBuilder]] = {}

    @classmethod
    def register(cls, prefix: str) -> Callable[[CouponBuilder], CouponBuilder]:
        def decorator(builder: CouponBuilder) -> CouponBuilder:
            cls._registry[prefix] = builder
            return builder

        return decorator

    @classmethod
    def create(cls, code: str | None) -> DiscountStrategy:
        if not code:
            return NoDiscount()
        prefix, _, rest = code.partition("-")
        builder = cls._registry.get(prefix)
        if builder is None:
            raise InvalidCouponError(f"未知券码：{code}")
        return builder(rest)


@CouponFactory.register("PCT")
def percentage_from_code(rest: str) -> DiscountStrategy:
    return PercentageCoupon(int(rest))


@CouponFactory.register("FIX")
def fixed_from_code(rest: str) -> DiscountStrategy:
    amount, threshold = rest.split("/")
    return FixedAmountCoupon(Money.of(amount), Money.of(threshold))


@lru_cache(maxsize=64)
def tax_rate(region: str) -> float:
    """地区税率查询，结果按地区缓存。"""
    rates = {"CN": 0.0, "HK": 0.0, "EU": 0.07, "US": 0.05}
    return rates.get(region.upper(), 0.1)
