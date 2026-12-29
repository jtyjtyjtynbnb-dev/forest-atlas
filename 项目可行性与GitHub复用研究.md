# 代码知识森林系统：可行性与 GitHub 复用研究

> 本文件是历史选型研究，不是当前实施指令；执行以 [实施方案 v3](docs/implementation-plan.md) 及 [G1 具体契约](docs/g1-contracts.md) 为准。首版使用 Python AST、SQLite、规则映射和双快照比较；本机 Streamlit 直调应用服务，FastAPI 和 MySQL 留待后续阶段。此轮整改没有重新联网核验许可证或仓库状态，引用仍以原研究为限。

> 研究日期：2026-09-21。优先核验官方仓库、官方文档、源码和许可证；GitHub 星数会变化，不作为成熟度的主要依据。

## 大白话结论

这个系统要把四件事连起来：找出代码事实；解释代码对应的技术知识；按某个人的基础安排学习顺序；代码变更后提示影响、知识复核和团队风险。开源组件已经能解决第一件事的大部分底座，但第二至第四件事仍需自研。

**项目能走通，也有实际价值，但首版必须收缩承诺。** Python 优先、离线默认、带源码位置和置信度的代码图、规则知识候选、人工确认和学习路径，是可落地的第一版。不能诚实承诺仅靠静态分析得到百分之百准确的动态 Python 调用图，也不能仅凭代码判断“团队没人会某模块”。

## 基础组件复用

### Tree-sitter

官方 Python 绑定有预编译 wheel，可配合 `tree-sitter-python` 解析源码，支持语法树遍历、Query、增量重解析和 changed ranges。Python grammar 是 MIT。[py-tree-sitter README](https://github.com/tree-sitter/py-tree-sitter)｜[Python grammar](https://github.com/tree-sitter/tree-sitter-python)｜[Query 文档](https://tree-sitter.github.io/tree-sitter/using-parsers/queries/1-syntax.html)

可复用模块、类、函数、装饰器、导入、调用表达式、文件行号和源码片段提取；不能直接解决 import 别名、作用域、继承、实例类型和动态调用。每条边应记录证据、解析方式和置信度，不确定时标为候选边。

### PyCG

PyCG 的官方 README 说明它可静态生成 Python 调用图，支持高阶函数、继承、自动发现导入和嵌套定义，但也明确项目已归档、不再继续开发。[README](https://github.com/vitsalis/PyCG)｜[ICSE 2021 论文](https://arxiv.org/abs/2103.00587)

可学习论文方法、输出格式和测试样例；不建议当生产依赖。当前仓库无清晰 LICENSE 文件，不能直接复制代码。

### NetworkX

NetworkX 提供有向图、祖先/后代遍历、环检测、强连通分量、拓扑排序、路径和中心性算法，许可证是 BSD-3-Clause。[仓库](https://github.com/networkx/networkx)｜[DAG 算法](https://networkx.org/documentation/stable/reference/algorithms/dag.html)｜[许可证](https://github.com/networkx/networkx/blob/main/LICENSE.txt)

适合做影响传播、依赖分层、环折叠和结构风险指标；它是内存图算法库，不是多人持久化数据库。节点和边仍应保存到 SQLite/MySQL。

### Sentence Transformers / BGE 与 FAISS

Sentence Transformers 支持文本向量、语义搜索、聚类和重排，框架仓库为 Apache-2.0。[仓库](https://github.com/huggingface/sentence-transformers)｜[语义搜索文档](https://www.sbert.net/examples/sentence_transformer/applications/semantic-search/README.html)

FAISS 是 Meta 的稠密向量相似搜索和聚类库，支持 L2、点积和归一化向量余弦相似度，MIT 许可。[仓库](https://github.com/facebookresearch/faiss)｜[入门文档](https://github.com/facebookresearch/faiss/wiki/Getting-started)

它们只能召回“可能相关的知识点”，不负责理解业务、生成正确前置关系或证明某技术确实被使用。当前首版不接向量模型或 FAISS；后续语义增强才考虑余弦相似度与索引。离线模型需显式准备本地权重，不能运行时联网下载。

### FastAPI、Streamlit、SQLAlchemy/SQLModel

FastAPI 是 MIT 许可的 API 框架，提供类型校验和 OpenAPI。[仓库](https://github.com/fastapi/fastapi)｜[安全教程](https://fastapi.tiangolo.com/tutorial/security/)

Streamlit 是 Apache-2.0，适合快速做界面。[仓库](https://github.com/streamlit/streamlit)｜[多页面文档](https://docs.streamlit.io/develop/concepts/multipage-apps)

SQLAlchemy 支持 SQLite、MySQL 等方言，MIT 许可。[仓库](https://github.com/sqlalchemy/sqlalchemy)｜[方言文档](https://docs.sqlalchemy.org/en/20/dialects/)

SQLModel 建立在 Pydantic 与 SQLAlchemy 上，MIT 许可。[仓库](https://github.com/fastapi/sqlmodel)｜[多模型文档](https://sqlmodel.tiangolo.com/tutorial/fastapi/multiple-models/)

建议后续双库使用 SQLAlchemy 2.x + Alembic，Pydantic 只做边界 DTO。SQLite 用于本机；MySQL 内网阶段由主机提供 API，不能让多台电脑直接打开网络共享上的 SQLite 文件。本机 Streamlit 直调应用服务，内网阶段再经 FastAPI 调服务；权限、审计和并发写入由应用层负责。

### Neo4j、JWT 与认证

Neo4j Python 驱动通过 Bolt/Cypher 读写图数据库，驱动主要采用 Apache-2.0，部分代码使用 PSF-2.0。[驱动仓库](https://github.com/neo4j/neo4j-python-driver)｜[Driver Manual](https://neo4j.com/docs/python-manual/current/)｜[许可说明](https://neo4j.com/licensing/)

Neo4j 可作为未来图查询适配器，但首版 SQLite/MySQL + NetworkX 已足够；驱动许可证不能代表所有 Neo4j 服务器发行版。

PyJWT 提供 JWT 签发与验证，FastAPI 官方有 OAuth2/JWT 示例。[PyJWT](https://github.com/jpadilla/pyjwt)｜[用法](https://pyjwt.readthedocs.io/en/stable/usage.html)｜[FastAPI OAuth2/JWT](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)

JWT 不会自动提供用户、项目成员、角色、撤销和审计；这些仍需自研。`fastapi-users` 官方仓库处于 maintenance mode，只保证安全和依赖更新，不建议让核心认证完全绑定它。[仓库](https://github.com/fastapi-users/fastapi-users)

## 同类项目

### Code-Graph-RAG

用 Tree-sitter 把多语言代码的函数、类、方法、模块和关系存入 Memgraph，支持 Neo4j、运行时 trace、AST 编辑和 Gloss notes，MIT。[README](https://github.com/vitali87/code-graph-rag)｜[架构](https://github.com/vitali87/code-graph-rag/blob/main/docs/architecture/overview.md)｜[图模型](https://github.com/vitali87/code-graph-rag/blob/main/docs/architecture/graph-schema.md)｜[LICENSE](https://github.com/vitali87/code-graph-rag/blob/main/LICENSE)

可借鉴统一图模型、解析 Query、证据定位、备注节点和运行时补强；不能替代本项目的知识前置、用户基础、学习路径和团队能力数据。直接嵌入还带来 Memgraph/Docker 部署负担。

### CodeWiki

根据依赖图分层，再由 AI 为模块生成文档；支持多语言、增量更新和 OpenAI-compatible 提供方，MIT。[README](https://github.com/FSoft-AI4Code/CodeWiki)｜[LICENSE](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/LICENSE)

可借鉴层次拆分、受影响模块增量更新和兼容模型配置；不能替代纯离线规则、确认过的知识依赖和个性化学习路径。

### GitNexus

将代码索引为依赖、调用链、集群和执行流图，提供 CLI、MCP 和 Web UI。[README](https://github.com/abhigyanpatwari/GitNexus)

许可证是 **PolyForm Noncommercial 1.0.0**，仅允许非商业用途。[LICENSE](https://github.com/abhigyanpatwari/GitNexus/blob/main/LICENSE) 可以研究交互和流程，但未来可能商用，不应复制源码或做派生实现。

## 需要自研的核心

1. 统一证据模型：节点、边、知识映射带文件、行号、提取方式、置信度和分析版本。
2. 知识本体与规则：技术点、业务概念、同义词、前置关系和可观察证据。
3. 代码—知识映射：关键词、导入/装饰器/调用证据、向量相似和人工确认综合打分。
4. 学习路径：先处理递归和环，再结合已掌握知识、目标、难度和证据分层，并解释排序理由。
5. 变更联动：把 Git diff 映射到稳定节点 ID，沿正确方向传播，把知识标为“待复核”。
6. 团队盲区：没有成员技能、维护记录或代码所有权数据时，只能叫“结构风险”。
7. 备注校正：重扫不丢；确认、否决、过期和操作者都要留痕。

## 当前设计必须修正

- “核心域零第三方”与“所有实体用 Pydantic”冲突。建议核心域用标准库 dataclass/枚举，Pydantic 放 API/适配器。
- BGE 是向量表示模型，不是知识抽取器；离线抽取应靠规则、词典和代码证据。
- 首版不必同时实现 Neo4j、FAISS 和 NetworkX；关系库持久化 + NetworkX 计算足够。
- 双依赖拓扑排序要先折叠强连通分量；真实调用图经常有环。
- 若边是 `caller -> callee`，底层函数变更的影响沿反向可达传播；边方向和传播方向要写测试。
- 第一版 2–3 天可以做演示探针，不能完成可靠解析、双数据库、RBAC、增量分析和可验证路径。

## 推荐分阶段

### 阶段 0：探针

Python 小仓库提取文件/类/函数/导入/直接调用，显示行号和置信度；准备 20–30 条人工标注边，测准确率、召回率和稳定 ID。

### 阶段 1：离线闭环

实现多项目、SQLite、规则知识库、确认/备注、NetworkX、学习路径和 diff 影响。Streamlit 只做 UI，先不接 FAISS/Neo4j。验收：节点可回源码、映射有证据、用户基础改变会改变路径、重扫不丢备注。

### 阶段 2：内网协作

加入 FastAPI、MySQL、Alembic、登录、管理员/编辑者/查看者、项目成员和审计。同机用两个浏览器会话，再用手机或另一台内网电脑访问主机 IP。

### 阶段 3：AI 分支

实现 OpenAI-compatible HTTP 适配器，通过 `base_url`、`api_key`、`model` 支持不同服务。AI 只产候选，经过结构校验、证据检查和人工确认；断网/无 Key 时主线仍完整可用。

### 阶段 4：再扩展

Python 指标达标后加 Java/JavaScript；出现真实图查询瓶颈再接 Neo4j；向量规模足够大再接 FAISS。

## 价值、风险和最终判断

有价值的场景是新人面对中小型内部项目时获得有源码证据的阅读路线，团队把口头解释挂回代码节点，变更后知道哪些知识需要复核，以及识别高复杂度、低说明、少维护记录的风险区域。价值较弱的场景是只做通用代码问答、完全自动理解动态 Python，或没有人员数据却要求判断谁会什么。

**最终判断：走得通约 8/10；自动化精度风险高；推荐立项。** 先做 Python、离线、证据可追溯闭环，再做内网协作和 AI 增强。不要首期同时承诺多语言、Neo4j、FAISS、MySQL、完整 RBAC 和自动团队盲区判断。

## 来源索引

- https://github.com/tree-sitter/py-tree-sitter
- https://github.com/tree-sitter/tree-sitter-python
- https://github.com/vitsalis/PyCG
- https://github.com/networkx/networkx
- https://github.com/neo4j/neo4j-python-driver
- https://github.com/huggingface/sentence-transformers
- https://github.com/facebookresearch/faiss
- https://github.com/fastapi/fastapi
- https://github.com/streamlit/streamlit
- https://github.com/sqlalchemy/sqlalchemy
- https://github.com/fastapi/sqlmodel
- https://github.com/jpadilla/pyjwt
- https://github.com/fastapi-users/fastapi-users
- https://github.com/vitali87/code-graph-rag
- https://github.com/FSoft-AI4Code/CodeWiki
- https://github.com/abhigyanpatwari/GitNexus
