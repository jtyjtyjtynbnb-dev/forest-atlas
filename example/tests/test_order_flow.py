from __future__ import annotations

import pytest
from bookstore import Inventory, Money, OrderStatus, OutOfStockError
from bookstore.errors import RefundError

GRAPH = {"上海仓": {"杭州": 2, "南京": 3}, "北京仓": {"南京": 9}, "杭州": {"南京": 2}, "南京": {}}


def test_place_order_applies_coupon_and_reserves_stock(service, one_line):
    order = service.place_order("alice", one_line, coupon_code="PCT-10")
    assert order.total == Money.of("106.20")
    assert service.inventory.available(one_line[0].isbn) == 3
    assert service.bus.history[-1].name == "order_placed"


def test_out_of_stock_releases_reservation(catalog_books):
    inventory = Inventory()
    inventory.restock(catalog_books[0].isbn, 1)
    with pytest.raises(OutOfStockError), inventory.reservation({catalog_books[0].isbn: 1, catalog_books[1].isbn: 1}):
        pass
    assert inventory.available(catalog_books[0].isbn) == 1


def test_pay_ship_and_refund_flow(service, one_line):
    order = service.place_order("bob", one_line)
    service.pay(order.order_id)
    shipment = service.ship(order.order_id, GRAPH, ["上海仓", "北京仓"], "南京")
    assert shipment.warehouse == "上海仓" and shipment.cost == 3
    refunded = service.refund(order.order_id, "破损")
    assert refunded.status is OrderStatus.REFUNDED


def test_refund_requires_payment(service, one_line):
    order = service.place_order("carol", one_line)
    with pytest.raises(RefundError):
        service.refund(order.order_id, "不想要了")


@pytest.mark.parametrize("prices,budget,expected", [([10, 20, 30], 25, 1), ([10, 20], 5, -1), ([], 10, -1)])
def test_binary_search_price(prices, budget, expected):
    from bookstore.search import binary_search_price

    assert binary_search_price(prices, budget) == expected
