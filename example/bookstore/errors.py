"""书店领域异常层次。"""

from __future__ import annotations


class BookstoreError(Exception):
    """所有业务异常的基类，携带可选的订单号。"""

    code = "bookstore_error"

    def __init__(self, message: str, *, order_id: str | None = None) -> None:
        super().__init__(message)
        self.order_id = order_id


class OutOfStockError(BookstoreError):
    """库存不足异常。"""

    code = "out_of_stock"

    def __init__(self, isbn: str, requested: int, available: int) -> None:
        super().__init__(f"{isbn} 库存不足：需要 {requested}，仅剩 {available}")
        self.isbn = isbn
        self.requested = requested
        self.available = available


class OrderNotFoundError(BookstoreError, LookupError):
    """订单不存在。"""

    code = "order_not_found"


class InvalidCouponError(BookstoreError, ValueError):
    """优惠券无效或已过期。"""

    code = "invalid_coupon"


class RefundError(BookstoreError):
    """退款失败异常。"""

    code = "refund_failed"
