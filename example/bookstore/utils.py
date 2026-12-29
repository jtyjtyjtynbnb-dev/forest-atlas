"""通用工具：计时与重试装饰器。"""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

logger = logging.getLogger(__name__)


def timed(func: Callable[P, R]) -> Callable[P, R]:  # noqa: UP047 - 演示 ParamSpec/TypeVar 写法
    """记录函数耗时的装饰器。"""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        started = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            logger.debug("%s 耗时 %.3f ms", func.__qualname__, (time.perf_counter() - started) * 1000)

    return wrapper


def retry(times: int = 3, exceptions: tuple[type[BaseException], ...] = (ConnectionError,),
          delay: float = 0.0) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """带参数的重试装饰器：捕获指定异常后重试，超过次数则抛出。"""

    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            attempt = 0
            while True:
                attempt += 1
                try:
                    return func(*args, **kwargs)
                except exceptions:
                    if attempt >= times:
                        raise
                    logger.warning("第 %d 次重试 %s", attempt, func.__name__)
                    time.sleep(delay)

        return wrapper

    return decorate
