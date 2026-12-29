# 书店示例项目（Forest Atlas 演示）

一个只依赖标准库的小型书店后端，用来演示代码知识森林的映射、学习路径与风险分析。

- `bookstore/models.py`：图书、金额（运算符重载）、订单状态机、JSON 序列化
- `bookstore/errors.py`：自定义异常层次（库存不足、订单不存在、优惠券无效、退款失败）
- `bookstore/inventory.py`：线程锁保护的库存预占/释放、上下文管理器、低库存生成器
- `bookstore/pricing.py`：折扣策略（ABC + 策略模式）、优惠券工厂、`lru_cache` 税率缓存
- `bookstore/events.py`：观察者模式事件总线
- `bookstore/repository.py`：仓储模式 + sqlite3 参数化 SQL 与事务
- `bookstore/search.py`：二分查找、归并排序、编辑距离与背包动态规划
- `bookstore/shipping.py`：发货路网 BFS/DFS/Dijkstra 与 asyncio 物流查询
- `bookstore/service.py`：下单、支付（重试装饰器）、发货、退款业务编排
- `tests/`：pytest 测试

运行测试：

```bash
cd example
py -m pytest -q tests
```

`tests/data/example_gold.json`（项目根目录下）是对本示例的人工标注，用于评测映射质量。
