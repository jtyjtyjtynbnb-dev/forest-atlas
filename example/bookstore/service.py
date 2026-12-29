"""订单应用服务：下单、支付、发货、退款的业务编排。"""

from __future__ import annotations

import itertools
import logging
import threading

from bookstore.events import EventBus, OrderEvent

from .errors import OrderNotFoundError, RefundError
from .inventory import Inventory
from .models import Order, OrderLine, OrderStatus
from .pricing import CouponFactory
from .repository import OrderRepository
from .shipping import Graph, Shipment, plan_shipment
from .utils import retry, timed

logger = logging.getLogger(__name__)


class PaymentGateway:
    """支付网关占位实现，可能因网络抖动失败。"""

    def __init__(self, failures: int = 0) -> None:
        self._failures = failures

    def charge(self, customer: str, cents: int) -> str:
        if self._failures > 0:
            self._failures -= 1
            raise ConnectionError("支付网关超时")
        return f"pay-{customer}-{cents}"

    def refund(self, payment_id: str) -> None:
        if not payment_id.startswith("pay-"):
            raise RefundError(f"无效的支付流水：{payment_id}")


class OrderService:
    """下单、支付、发货、退款的业务入口。"""

    def __init__(self, repository: OrderRepository, inventory: Inventory, bus: EventBus | None = None,
                 gateway: PaymentGateway | None = None) -> None:
        self.repository = repository
        self.inventory = inventory
        self.bus = bus or EventBus()
        self.gateway = gateway or PaymentGateway()
        self._payments: dict[str, str] = {}
        self._sequence = itertools.count(1)
        self._id_lock = threading.Lock()

    def _next_order_id(self) -> str:
        with self._id_lock:
            return f"ORD-{next(self._sequence):05d}"

    @timed
    def place_order(self, customer: str, lines: list[OrderLine], coupon_code: str | None = None) -> Order:
        order = Order(self._next_order_id(), customer, lines, coupon_code=coupon_code)
        order.discount = CouponFactory.create(coupon_code).discount(order)
        with self.inventory.reservation({line.isbn: line.quantity for line in lines}):
            self.repository.save(order)
        self.bus.publish(OrderEvent("order_placed", order.order_id, {"total": order.total.cents}))
        logger.info("下单成功 %s", order.order_id)
        return order

    @retry(times=3, exceptions=(ConnectionError,))
    def pay(self, order_id: str) -> str:
        order = self.repository.get(order_id)
        payment_id = self.gateway.charge(order.customer, order.total.cents)
        order.transition(OrderStatus.PAID)
        self._payments[order_id] = payment_id
        self.repository.save(order)
        self.bus.publish(OrderEvent("order_paid", order_id, {"payment_id": payment_id}))
        return payment_id

    def ship(self, order_id: str, graph: Graph, warehouses: list[str], destination: str) -> Shipment:
        order = self.repository.get(order_id)
        shipment = plan_shipment(order_id, graph, warehouses, destination)
        for line in order.lines:
            self.inventory.fulfil(line.isbn, line.quantity)
        order.transition(OrderStatus.SHIPPED)
        self.repository.save(order)
        self.bus.publish(OrderEvent("order_shipped", order_id, {"warehouse": shipment.warehouse}))
        return shipment

    def refund(self, order_id: str, reason: str) -> Order:
        """退款：校验状态、调用网关退款、释放未发货库存。"""
        try:
            order = self.repository.get(order_id)
        except OrderNotFoundError as exc:
            raise RefundError(f"无法退款：{exc}", order_id=order_id) from exc
        payment_id = self._payments.get(order_id)
        if payment_id is None:
            raise RefundError("订单尚未支付", order_id=order_id)
        was_shipped = order.status is OrderStatus.SHIPPED
        self.gateway.refund(payment_id)
        order.transition(OrderStatus.REFUNDED)
        if not was_shipped:
            for line in order.lines:
                self.inventory.release(line.isbn, line.quantity)
        self.repository.save(order)
        self.bus.publish(OrderEvent("order_refunded", order_id, {"reason": reason}))
        return order
