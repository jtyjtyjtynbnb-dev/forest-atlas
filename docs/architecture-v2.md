# Forest Atlas v2 架构契约（重构执行基线）

> 2026-09-22 重构。本文件是并行开发的唯一接口约定：各模块只依赖这里列出的签名。

## 1. 分层

```
forest_atlas/
  domain/                 纯领域层：只依赖标准库，禁止 import networkx/sqlalchemy/streamlit
    contracts.py          基础数据契约（Node/Edge/Evidence/KnowledgePoint/MappingResult/…）✅
    workspace.py           项目工作区状态（人工关系、掌握度、学习进度、知识库条目）✅
    snapshot.py            分析快照与一致性校验 ✅
    models.py              兼容导出层（旧 import 保持可用）✅
    graph.py              自研图算法库：DiGraph、Tarjan SCC、缩点、Eades 反馈弧集、优先级拓扑、PageRank、Brandes 介数 ✅
    text.py               标识符切分（snake/camel/CJK bigram）与停用词 ✅
    embedding.py          确定性本地哈希 embedding（512 维、零依赖）✅
    retrieval.py          本地混合检索索引（embedding 余弦 + BM25）✅
    knowledge_base.py     项目知识库条目契约与校验 ✅
    code_graph.py         依赖图构建（call/inherits/import 加权）、人工连线合并、测试路径判定 ✅
    knowledge.py          知识目录 schema 校验、规则匹配、证据候选冻结 ✅
    difficulty.py         节点阅读难度（知识难度 × 复杂度分位数）✅
    mapping.py            多信号证据融合映射引擎                         → Agent A
    evaluation.py         映射质量评测（P/R/F1、按知识点分解）            → Agent A
    learning_path.py      双依赖 JIT 学习路径规划器                        → Agent B
    risk.py               多因子结构风险模型                              → Agent C
    impact.py             快照差异 + 衰减影响传播 + 知识复核               → Agent C
  ports.py                Repository 端口（Protocol）✅
  adapters/
    python_parser.py      AST 解析器（作用域链、self 方法解析、继承边、复杂度）→ Agent D
    sqlite_repository.py  默认存储（零配置）                              → Agent E
    mysql_repository.py   可选存储（pip install .[mysql]）                → Agent E
    memory_repository.py  测试/临时存储                                   → Agent E
    repository_factory.py open_repository(url, data_dir)                  → Agent E
    migrate.py            任意两后端之间复制数据                           → Agent E
    locks.py              OS 项目锁（保留）
  application/service.py  AtlasService 门面：唯一被 UI/CLI 调用的入口     → 主控
  application/explain.py  静态代码解答生成（职责、依赖、知识、风险）       → 主控
  application/knowledge.py 知识库文档投影 + 本地 RAG 回答编排             → 主控
  config/knowledge.json   统一知识目录 schema v2                          → Agent A
  config/rules/defaults.yaml  阈值与权重配置（JSON 语法）                 → 各 Agent 只增自己的段
  ui/                     Streamlit（消费 AtlasService 与应用层投影）       → Agent F
  cli.py                  CLI（只调 AtlasService）                        → 主控
```

旧的顶层 `core/ lib/ ui/ config/` 是第二套并行实现，重构完成后删除。Agent 不要修改它们，也不要依赖它们。

## 2. 解析器证据词表（Agent D 产出，Agent A 规则消费）

`Evidence(node_key, path, line, predicate, value, context)`，其中 value 一律为**规范化全名**：会沿 import 别名解析头部（`import numpy as np; np.array()` → `numpy.array`；`from dataclasses import dataclass; @dataclass` → `dataclasses.dataclass`），无法解析的保持源码文本（`conn.execute`、`self.save`）。

| predicate | value 取值 |
|---|---|
| `syntax` | `FunctionDef` `AsyncFunctionDef` `ClassDef` `Await` `AsyncFor` `AsyncWith` `Try` `Raise` `With` `Yield` `Comprehension` `Lambda` `Match` `NamedExpr` `Global` `Recursion` `Assert` |
| `import` | 绝对模块名（相对导入已解析）；`from x import y` 同时产出 `x` 与 `x.y` |
| `call` | 规范化被调用名，如 `sqlite3.connect` `threading.Lock` `asyncio.gather` `sorted` `open` |
| `decorator` | 规范化装饰器名，如 `dataclasses.dataclass` `functools.lru_cache` `property` `contextlib.contextmanager` `abc.abstractmethod` `pytest.fixture` |
| `base` | 类的基类规范名，如 `abc.ABC` `Exception` `enum.Enum` `typing.Protocol` `threading.Thread`；项目内基类用模块全名 `pkg.store.Repository` |

证据归属：写在哪个定义体内（不含嵌套定义），就归属于那个 node（module/class/function）。

`Node` 新字段由解析器填充：`complexity`（McCabe = 1 + 判定点数，不含嵌套定义）、`loc`（end_line-line+1）、`identifiers`（空格分隔：定义名、参数名、局部赋值名、属性名、被调用名、docstring 首行，最多 300 个 token）、`parent`（包含它的节点 key；module 为空串）。

`Edge.kind`：`call`（调用方→被调用定义）、`import`（导入方模块→被导入模块/定义）、`contains`（父→子）、`inherits`（子类→项目内基类）。

## 3. 领域接口签名

### mapping.py（Agent A）
```python
class MappingEngine:
    def __init__(self, config: Mapping | None = None) -> None   # config = defaults.yaml 的 "mapping" 段
    def map(self, nodes: Sequence[Node], edges: Sequence[Edge], evidence: Sequence[Evidence],
            catalog: Mapping, decisions: Sequence[MappingDecision] = ()) -> tuple[MappingResult, ...]
```
返回已过阈值的结果（按 node_key, -confidence, knowledge_id 排序）。`MappingResult.signals` 记录每路信号（kind ∈ `rule` `lexical` `propagated` `manual`），`origin` ∈ `automatic` `propagated` `manual`。人工 `confirmed` 决策强制纳入，`rejected` 强制剔除。复杂度**不**进入置信度。

### evaluation.py（Agent A）
```python
@dataclass(frozen=True) class EvaluationReport: precision, recall, f1, support, true_positive, false_positive, false_negative, per_knowledge: dict[str, dict]
def evaluate(predicted: Iterable[tuple[str, str]], gold: Iterable[tuple[str, str]]) -> EvaluationReport   # (node_key 或 qualified_name, knowledge_id)
```

### learning_path.py（Agent B）
```python
@dataclass(frozen=True) class LearningStep: kind("knowledge"|"code"), key, title, stage(int), stage_name, difficulty(float), minutes(int), files(tuple), knowledge_ids(tuple), node_keys(tuple), reason(str), skim(bool)
@dataclass(frozen=True) class LearningPlan: steps, stage_names, total_minutes, removed_prerequisites(tuple[tuple[str,str,float]]), warnings, truncated(bool), coverage(float)
class LearningPathPlanner:
    def __init__(self, config: Mapping | None = None) -> None   # "learning" 段
    def plan(self, nodes, edges, points: Mapping[str, KnowledgePoint], mappings: Sequence[MappingResult],
             mastery: Mapping[str, float] | None = None, target: str | None = None,
             budget_minutes: int | None = None, difficulty: Mapping[str, float] | None = None) -> LearningPlan
```

### risk.py / impact.py（Agent C）
```python
@dataclass(frozen=True) class RiskFactor: code, label, value(float), score(float 0..1), detail(str)
@dataclass(frozen=True) class RiskItem: node_key, name, path, line, level("high"|"medium"|"low"), score(float), factors(tuple[RiskFactor,...]), recommendation(str)
class RiskAnalyzer:
    def __init__(self, config: Mapping | None = None) -> None   # "risk" 段
    def analyze(self, nodes, edges, mappings, points, annotated: Collection[str] = ()) -> tuple[RiskItem, ...]

@dataclass(frozen=True) class NodeChange: kind("added"|"deleted"|"modified"|"moved"), node_key, name, path, previous_key=""
@dataclass(frozen=True) class ImpactedNode: node_key, name, path, distance(int), score(float), via(str), is_test(bool)
@dataclass(frozen=True) class KnowledgeReview: knowledge_id, node_key, reason
@dataclass(frozen=True) class ChangeImpact: baseline, current, scope_changed(bool), changes, impacted, tests, reviews
class ChangeImpactAnalyzer:
    def __init__(self, config: Mapping | None = None) -> None   # "impact" 段
    def analyze(self, old: Snapshot, new: Snapshot, old_mappings=(), new_mappings=()) -> ChangeImpact
```

### Repository（Agent E）
见 `forest_atlas/ports.py`。`open_repository(url: str | None, data_dir: Path) -> Repository`：
`None`/`""`/`"sqlite"` → `data_dir/atlas.sqlite3`；`sqlite:///<path>`；`memory://`；`mysql+pymysql://…`（懒加载，缺依赖时报 `AtlasError("mysql_driver_missing", …)`）。
环境变量 `FOREST_ATLAS_DATABASE_URL` 可覆盖。

## 4. 通用约束

- 注释密度与现有代码一致：少量 docstring 解释算法，不写逐行注释。
- 所有排序必须确定性（平局按 id）。
- 每个 Agent 为自己的模块写 `tests/test_<模块>.py`，只运行自己的测试；全量测试由主控在集成阶段跑。
- 不修改其他 Agent 负责的文件；需要改契约时在汇报中说明，不要自行改 models.py。
