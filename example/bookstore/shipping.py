"""发货：仓库路网上的 BFS/DFS/Dijkstra 与异步物流查询。"""

from __future__ import annotations

import asyncio
import heapq
from collections import deque
from collections.abc import AsyncIterator, Iterable, Mapping
from dataclasses import dataclass

Graph = Mapping[str, Mapping[str, int]]


@dataclass(frozen=True)
class Shipment:
    """一次发货：订单、出发仓库、路线与运费。"""

    order_id: str
    warehouse: str
    route: tuple[str, ...]
    cost: int


def reachable_warehouses(graph: Graph, start: str) -> list[str]:
    """广度优先搜索（BFS）：按跳数由近到远列出可达仓库。"""
    seen = {start}
    queue = deque([start])
    order: list[str] = []
    while queue:
        city = queue.popleft()
        order.append(city)
        for neighbour in sorted(graph.get(city, {})):
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append(neighbour)
    return order


def has_cycle(graph: Graph) -> bool:
    """深度优先搜索（DFS）三色标记，检测路网中是否存在环路。"""
    color: dict[str, int] = {}

    def visit(city: str) -> bool:
        color[city] = 1
        for neighbour in graph.get(city, {}):
            state = color.get(neighbour, 0)
            if state == 1 or (state == 0 and visit(neighbour)):
                return True
        color[city] = 2
        return False

    return any(color.get(city, 0) == 0 and visit(city) for city in graph)


def shortest_route(graph: Graph, source: str, target: str) -> tuple[int, tuple[str, ...]]:
    """Dijkstra 最短路径（堆优化优先队列），返回运费与路线。"""
    heap: list[tuple[int, str, tuple[str, ...]]] = [(0, source, (source,))]
    best: dict[str, int] = {}
    while heap:
        cost, city, path = heapq.heappop(heap)
        if city == target:
            return cost, path
        if city in best:
            continue
        best[city] = cost
        for neighbour, weight in graph.get(city, {}).items():
            if neighbour not in best:
                heapq.heappush(heap, (cost + weight, neighbour, (*path, neighbour)))
    raise LookupError(f"{source} 无法到达 {target}")


def plan_shipment(order_id: str, graph: Graph, warehouses: Iterable[str], destination: str) -> Shipment:
    options = []
    for warehouse in sorted(warehouses):
        try:
            cost, route = shortest_route(graph, warehouse, destination)
        except LookupError:
            continue
        options.append((cost, warehouse, route))
    if not options:
        raise LookupError(f"订单 {order_id} 没有可用的发货仓库")
    cost, warehouse, route = min(options)
    return Shipment(order_id, warehouse, route, cost)


async def fetch_tracking(carrier: str, tracking_no: str, latency: float = 0.01) -> dict:
    """模拟调用物流商接口（异步 I/O）。"""
    await asyncio.sleep(latency)
    return {"carrier": carrier, "tracking_no": tracking_no, "status": "in_transit"}


async def track_all(shipments: Iterable[tuple[str, str]], timeout: float = 1.0) -> list[dict]:
    """并发查询多个运单，整体超时后取消。"""
    tasks = [fetch_tracking(carrier, number) for carrier, number in shipments]
    return await asyncio.wait_for(asyncio.gather(*tasks), timeout)


async def poll_tracking(carrier: str, tracking_no: str, rounds: int = 3) -> AsyncIterator[dict]:
    """异步生成器：定期轮询运单状态。"""
    for _ in range(rounds):
        yield await fetch_tracking(carrier, tracking_no)
