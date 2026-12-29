# Forest Atlas（代码知识森林）

面向"新人接手陌生 Python 项目"的本地工具：解析源码 → 把代码映射到知识点 → 生成"先学什么知识、再读哪段代码"的个性化学习路线，并给出结构风险和变更影响。全程离线，不 import、不执行、不上传被分析项目。

- 使用文档：[docs/user-guide.md](docs/user-guide.md)
- 架构契约：[docs/architecture-v2.md](docs/architecture-v2.md)
- 产品文档（PRD、指标、试点方案、简历与面试）：[docs/product/](docs/product/)

## 核心能力

| 能力 | 做法 | 代码 |
|---|---|---|
| 代码解析 | 标准库 AST；作用域链、`self.method()` 解析、继承边、相对导入、McCabe 复杂度；源码哈希复核防止分析期间文件变化 | `adapters/python_parser.py` |
| 图算法 | 自研零依赖图库：Tarjan SCC、缩点、Eades 反馈弧集、优先级拓扑、个性化 PageRank、Brandes 介数 | `domain/graph.py` |
| 知识映射 | 多信号证据融合：AST 规则（noisy-OR）+ BM25 词法 + 包含关系自底向上传播；每条结果附可解释信号；人工确认/驳回优先 | `domain/mapping.py` |
| 映射评测 | 对照人工标注集计算 Precision / Recall / F1，按知识点分解 | `domain/evaluation.py` |
| 学习路线 | 双依赖 JIT 规划：代码依赖序 + 知识前置 DAG，知识点在第一次需要时插入；按掌握度跳过/略读；时间预算下依赖闭包贪心选择；DP 最优分段 | `domain/learning_path.py` |
| 结构风险 | 多因子评分：影响半径、中心性、复杂度、测试缺口、文档缺口、知识孤岛 | `domain/risk.py` |
| 变更影响 | 两次快照差异 + 依赖图衰减传播 + 受影响测试 + 需复核的知识映射 | `domain/impact.py` |
| 业务知识冷启动 | 从标识符挖掘项目术语，一键沉淀为项目知识包，无需重新分析即生效 | `domain/terms.py` |
| 项目知识库 | 手记、导入资料、代码解答、问答沉淀统一保存；条目随项目备份，可导出 JSON 分享 | `ui/views/knowledge.py` |
| 本地 RAG | 512 维哈希 embedding + BM25 混合检索；回答带来源、相关度和原文引用；零模型下载、不联网 | `domain/embedding.py`、`domain/retrieval.py`、`application/knowledge.py` |

分层：`domain/` 只依赖标准库；领域契约按 `contracts.py`、`workspace.py`、`snapshot.py` 分开，`models.py` 仅保留兼容导出；`ports.py` 定义存储端口；`adapters/` 实现解析和存储；`application/service.py` 是 UI 与 CLI 的主要门面。项目结构图默认聚焦产品源码，测试、示例和脚本保留在分析快照中但不混入产品主图。

## 安装

需要 Python 3.12 或更高版本。在项目目录执行：

```powershell
py -m pip install -e ".[dev]"
```

默认只依赖 Streamlit。需要 MySQL 时再装可选依赖：`py -m pip install -e ".[mysql]"`。

## 启动

双击 `start_forest_atlas.bat`。首次运行会自动安装依赖，然后打开 `http://127.0.0.1:8002/`（端口被占用时自动尝试 8003–8011，重复双击会复用已运行的实例）。不打开浏览器：`start_forest_atlas_no_browser.bat`。日志：`%LOCALAPPDATA%\ForestAtlas\logs\streamlit.log`。

创建桌面快捷方式：双击 `create_desktop_shortcut.bat`（无黑框启动，同时加入开始菜单）。

首次打开后点"打开示例项目"即可体验完整流程（`example/` 是一个书店订单系统演示项目）。

## 存储（可选数据库）

| 地址 | 说明 |
|---|---|
| 不设置（默认） | SQLite，文件在 `~/.forest-atlas/atlas.sqlite3`，零配置 |
| `sqlite:///C:/path/atlas.sqlite3` | 指定 SQLite 文件 |
| `memory://` | 内存，不持久化（测试/演示） |
| `mysql+pymysql://user:pass@host:3306/db` | MySQL，需要 `.[mysql]` 依赖 |

通过环境变量 `FOREST_ATLAS_DATABASE_URL` 或 CLI 参数 `--database-url` 指定。MySQL 连接失败时界面会提示原因并回退到默认 SQLite。数据在后端之间迁移见 [docs/mysql.md](docs/mysql.md)。

## CLI

```powershell
$p = forest-atlas init example
forest-atlas analyze $p
forest-atlas plan $p --mastered python-basics --budget 240
forest-atlas risks $p --limit 10
forest-atlas terms $p
forest-atlas runs $p
forest-atlas compare $p <基线分析ID> <当前分析ID>
```

## 验证

```powershell
py -m ruff check forest_atlas tests example
py -m pytest -q
```

MySQL 集成测试默认跳过；设置 `FOREST_ATLAS_TEST_DATABASE_URL` 后才会运行。
