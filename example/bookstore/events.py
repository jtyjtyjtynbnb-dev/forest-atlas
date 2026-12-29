"""领域事件总线：用观察者模式发布订阅订单事件。"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from bookstore.models import utc_now

logger = logging.getLogger(__name__)

Handler = Callable[["OrderEvent"], None]


@dataclass(frozen=True)
class OrderEvent:
    """订单领域事件。"""

    name: str
    order_id: str
    payload: dict = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=utc_now)


class EventBus:
    """同步事件总线：观察者订阅事件名，发布时依次通知。"""

    def __init__(self) -> None:
        self._subscribers: defaultdict[str, list[Handler]] = defaultdict(list)
        self.history: list[OrderEvent] = []

    def subscribe(self, name: str, handler: Handler) -> Callable[[], None]:
        self._subscribers[name].append(handler)

        def unsubscribe() -> None:
            self._subscribers[name].remove(handler)

        return unsubscribe

    def on(self, name: str) -> Callable[[Handler], Handler]:
        """以装饰器形式订阅事件。"""

        def register(handler: Handler) -> Handler:
            self.subscribe(name, handler)
            return handler

        return register

    def publish(self, event: OrderEvent) -> None:
        self.history.append(event)
        for handler in list(self._subscribers[event.name]):
            try:
                handler(event)
            except Exception:
                logger.exception("事件处理失败：%s", event.name)
