# G1 具体契约

日期：2026-09-21。所属基线：[实施方案 v3](implementation-plan.md)。这是待实现、待测试的契约，不是功能完成报告。

## C1：分析互斥、发布与恢复

G1 仅支持单主机本地磁盘。每个项目以持久 project_id 建立 OS 文件锁；Windows 使用字节锁、POSIX 使用 flock，非阻塞获取。锁文件留存，不靠“文件存在”判断锁，不删除/重建正在使用的锁文件。锁从创建 analysis_run 持有到终态提交，异常 finally 释放，进程退出由 OS 释放。所有入口，包括 Streamlit rerun 和 CLI，走同一用例。不同项目可解析并行，SQLite 写入保持短事务。SQLite 没有通用 advisory lock，不能用该名称代替实现。

analysis_runs 保存 run_id、project_id、状态、开始/结束时间、错误码、解析/规则/配置版本；状态机为 `running → succeeded | failed | interrupted`，scanning/parsing/validating 是进度字段，不另建易失真的事务状态。先锁定项目，再用短事务建立 running 记录。每项目 running 的部分唯一索引防止重复运行。获取锁失败返回“项目正在分析”，不创建新运行，不抢占已有运行。

最终使用 BEGIN IMMEDIATE 事务：验证本项目运行仍为 running；写入已验证的不可变快照；标记 succeeded；更新 projects.active_analysis_id；一次提交。失败整体回滚，另一个短事务记录 failed。projects 每项目只有一个 active 指针，不在多个快照上重复维护 active 布尔值。联合外键 `(project_id, active_analysis_id)` 只能引用同项目运行，发布用例与数据库触发器共同拒绝指向非 succeeded/无快照的运行。每个连接启用 foreign_keys、busy_timeout=5000ms，数据库启用 WAL。快照写后不可更新；旧结果读取先固定 analysis_id，再查询全部内容。

恢复时逐项目尝试获取同一 OS 锁：未取得说明其他实例仍在工作，不改状态；取得后遗留 running 置 interrupted，保留旧 active。不能仅凭心跳过期宣布任务死亡。崩溃在发布提交之前由 SQLite 回滚，提交之后保留 succeeded；不自动重跑。重新分析产生新 run_id。暂存源只存在内存或受控临时目录，不冒充成功快照。

验收：双进程竞争只有一方运行；写快照/切换 active 之间注入故障，重启后仍读取旧快照；提交后崩溃保留新快照；活进程锁未释放时恢复不能终止它；跨项目 active 指针被拒绝；忙超时有可见错误且不损坏旧结果。

## C2：快照证据和本机源码数据

扫描先固定文件清单与文件字节，结束前再次核对清单及哈希；新增、删除、变化导致本次失败并提示重新分析。排除规则与实际解析根目录写入配置摘要。逐文件核对仍不能证明工作区对应某一原子 Git 提交，界面不得这样宣称。解析只消费冻结内容，不执行仓库中的 Python。

快照存文件相对路径、原始 SHA-256、解码方式、源码文本、行号、诊断、解析器版本和 Python 运行时版本。源码详情、学习路径证据、备注原始来源、变更报告都按 project_id + analysis_id 读取快照；工作区文件改变后展示仍须与该版本一致。行号对应原始快照文本，不能从规范化 AST 反推行号。

数据库、WAL/SHM、备份、导出与临时源都属于敏感源码副本。G1 数据目录使用本机专用目录，不放仓库/共享目录；新建目录限制当前账户访问（POSIX 0700/文件0600；Windows 检查 DACL，允许当前账户及必要系统/管理员）。不擅自递归修改用户已有目录权限，无法达到要求则提示选择新目录并拒绝写入。loopback 限制不是操作系统账户隔离或静态加密。

日志采用字段白名单：run_id、project_id、错误码、相对路径摘要、耗时、计数。不得记录源代码、备注正文、绝对路径、原始异常文本或密钥；SyntaxError 的源码行只进受保护快照诊断。UI 仅显示用户当前选定项目的诊断，Markdown 不启用任意 HTML。

G1 默认不提供源码导出；未来显式导出须选择版本、目标位置与是否包含源码，不自动上传。默认保留全部成功快照与人工记录；不做后台清理。磁盘不足时拒绝新分析，保留旧版本。首版若暂不实现清理入口，文档需明确增长限制；以后清理必须保护 active、路径/报告/备注引用的版本并先显示候选清单。

G1 提供本机备份/恢复用例：使用 SQLite backup API 生成一致副本，不在 WAL 活跃时直接复制主 DB 文件；备份继承受限目录权限。恢复到新数据库路径，检查 integrity_check、foreign_key_check、schema 版本、快照摘要和 active 引用后才允许切换，不覆盖在用数据库。数据库迁移有 schema_version，升级前备份，未知较新版本拒绝启动。备份不是加密，不能当作可公开分享文件。

验收：扫描后改工作区仍显示原证据；读取中变化不发布；日志中植入源码/密钥哨兵不出现；备份恢复后项目、快照、备注和审计一致；破损/较新 schema 备份被拒绝；中文空格路径可用，符号链接和 Windows junction 不越界。

## C3：人工资产、指纹与重绑

natural_key 为 project_id + POSIX 格式相对路径 + node_type + qualified_name，编码为结构化元组再求摘要，不使用易歧义字符串拼接。保留大小写，不在 Windows 上强制小写导致跨平台身份合并。同一文件重定义同名符号属于歧义，不静默覆盖或连确定调用边。

人工资产独立保存：annotation_id（UUID）、mapping_decision_id（UUID）、project_id、node_key、origin_analysis_id、origin_node_key、source_fingerprint、revision、actor、时间。备注保存 Markdown、标签、来源、状态；映射决策保存 knowledge_id、confirmed/rejected、理由、规则指纹。数据库枚举 CHECK 限制状态，同项目外键限制引用。stale/orphaned 是适用性状态，不覆盖用户原始 confirmed/rejected 决策。

原始文件哈希用于快照完整性；规范化指纹使用 `ast.dump(..., include_attributes=False)` 的 SHA-256，并记录指纹算法版本与 Python AST 版本，保留装饰器、参数、类型注解、字符串/docstring 和常量。它只忽略格式、普通注释和位置差异，不声称证明语义等价。纯空行不 stale，docstring/常量/逻辑变化需要复核；算法版本变化同样需要复核。映射决策额外绑定匹配规则内容及可解析导入环境，防止函数文本未变但导入目标改变仍沿用确认。

适用性按新快照计算：同 key 且相关指纹相同为 current；同 key 指纹变化为 stale；仅当新快照 coverage=complete 且该文件在完整清单中不再存在时，key 消失才为 orphaned。coverage=partial、文件解析失败、source_roots/忽略规则变化、解析器不支持或诊断不完整时，旧资产标为 `unknown_missing`，不能当作实体已删除，也不能触发自动迁移或删除。rejected 的历史在 stale 后仍可见，自动规则不能将它变回待确认/已确认，复核需要新人工决策。规则知识 ID 被移除同样保留孤立决策。不依赖自动命中结果存在才能检索人工数据。

G1 应用接口（不是承诺已存在的 HTTP API）：

| 用例 | 输入与行为 |
| --- | --- |
| list_annotations | project_id、analysis_id、current/stale/orphaned 过滤；显示旧来源与内容 |
| list_mapping_decisions | 同样可独立检索未被当前规则命中的确认/否决 |
| rebind_annotation | project_id、annotation_id、target_analysis_id、target_node_key、expected_revision、actor、reason |
| rebind_mapping_decision | 同上，加目标 knowledge_id；原决策历史不变，新绑定先为 stale 待人工复核 |
| review_decision | 对当前证据显式确认/否决，记录新 revision；旧 revision 不覆盖 |

重绑验证目标属于本项目且存在、reason 非空、revision 一致；事务内更新绑定并追加审计（旧/新引用、actor、reason、时间）。跨项目重绑和并发过期写入拒绝。相似函数不自动迁移；备注重绑后仍待复核。G1 actor 为受信本机用户身份标签，不表示多人认证已实现。

验收：空行变动保留结论；逻辑/规则/导入环境变化 stale；改名/删除可查旧备注；两个相似函数不串绑；手动重绑保留原文及历史；否决不复活；过期 revision 更新失败。

## C4：Python AST 支持矩阵

解析器使用主程序 Python 的语法版本，不支持的较新语法按语法错误诊断，不声称支持所有 Python 3 语法。配置 source_roots 明确导入根（默认仓库根；src 布局须选 src），不修改 sys.path、不 import、不运行 setup.py、不搜索目标虚拟环境。节点、关系均附 analysis_id、文件/行号、方法、规则置信等级；静态确定仅指可解析语法绑定，不保证运行时执行。

| 场景 | G1 行为 |
| --- | --- |
| module、class、同步/异步函数、嵌套定义 | 两遍提取定义与词法绑定；方法可建节点，不等于调用目标可确定 |
| 包与 __init__.py | 包入口映射到初始化模块；无歧义相对路径按 source_roots 解析 |
| 绝对/相对 import、from-import、as 别名 | 唯一仓内目标才建内部关系；第三方依赖保留外部导入证据，不伪造仓内源码 |
| 本地函数直接调用、导入函数/模块属性调用 | 未遮蔽、未重绑定且目标唯一才建边；参数遮蔽/赋值/global/nonlocal 歧义则 unresolved |
| 星号导入、重导出环、多个导入根同名 | unresolved + 原因，不靠文件顺序猜目标 |
| 实例方法、self、super、属性链、继承分派 | 提取调用位置，G1 不推断实例类型；unresolved |
| 装饰器和默认参数中的调用 | 记录定义时上下文，不当作函数体调用；被装饰函数的运行时目标不确定时降级 |
| 类型注解 | 提取语法位置，不执行/求值，不当作普通运行调用边 |
| getattr、动态 import、高阶函数、回调 | unresolved，不执行求证 |
| SyntaxError、编码失败、重复定义 | 文件/节点诊断，不留下半个 AST 或静默覆盖；无法解析文件无推测节点/边 |

部分文件失败允许发布标明 coverage=partial 的快照；相关文件在变更比较中为 unknown，不误报其所有函数被删除。零文件成功不发布。文件确实从清单删除才按删除处理；当前语法错误必须与真实删除区分。来自失败文件的旧关系不得伪装成本次解析关系。双快照比较前必须比较 source_roots、忽略目录、单文件/总大小限制、解析器版本、Python 语法版本和规则配置摘要；这些元数据变化造成的节点缺失标为 `analysis_scope_changed`，不得输出真实删除或确定影响，除非在相同分析范围下有完整快照证据。

UI 展示扫描/成功/失败/忽略文件数量、内部已解析调用、外部已识别调用、unresolved 调用数、coverage 和各诊断原因；无法解析不代表无影响。每条调用只归入一个计数类别，注解另计。验收矩阵逐行有确定样例，包含相对导入别名、包入口、参数遮蔽、局部重绑定、嵌套同名、语法失败及删除对照；扫描危险代码哨兵不能执行。

## C5：知识规则发布与持久约束

知识目录包含 schema_version、rules_version、知识节点（唯一 id/name/category/difficulty）、规则（唯一 id、允许的 AST 谓词、结论、证据需求）、前置边（prerequisite_id、dependent_id、来源、状态）。difficulty 范围 1–5，禁止任意 eval/可执行插件。规则只输出证据支持的候选，不以 import redis 证明缓存或锁。

启动与每次分析前校验 schema、唯一键、引用、枚举、取值范围、自环与硬前置图环，失败返回具体 ID/环路径，拒绝本次分析；历史成功快照仍可只读展示。前置边只允许 confirmed 进入学习硬约束，proposed/rejected 保留而不参加排序。人工编辑确认前也运行同一校验器。

规范化规则 JSON 的 SHA-256 为 rules_digest；同 rules_version 内容不同必须拒绝。快照存版本、digest 和实际使用的规则目录内容，不能仅存一个将来会变化的文件路径。运行中配置文件变化不替换已冻结目录。历史分析只能解释其自身规则版本。

仓储保存版本化知识目录与 edges；主键防重复、外键防悬空、CHECK 约束方向类型/状态/禁止自环；环约束由发布事务前领域校验器执行，不能声称普通 SQL CHECK 会检查传递环。JSON 快照不豁免这些语义校验，唯一合法写入口校验后再提交，读取检测不合法结构并拒绝消费。自动候选与人工决策分层，不覆盖人工状态。

验收：重复 ID、缺少前置节点、非法难度/状态、自环/多节点环和同版本不同内容均拒绝；proposed 前置不成为硬约束；运行中规则变更不影响该快照；旧规则移除不删人工决策。

## C6：结构风险指标与可解释排序

G1 页面名称固定“结构风险”。不收集团队能力数据时，人员覆盖和维护活跃度显示 unknown，不把它们作为 0 参与乘法；查看次数和学习完成均不能证明能力。G1 不发布未经校准的综合风险概率，也不采用五因子相乘得到伪精确分数。

规则版本 risk-v1 对函数/方法逐项输出事实、单位、阈值、原因和版本：

| 指标 | 确定计算 | 默认提示阈值 |
| --- | --- | --- |
| 结构分支数 | 自身作用域 AST 中 If/For/AsyncFor/While/IfExp/ExceptHandler 个数加 BoolOp 的 len(values)-1；不计嵌套函数/类 | >=10 高，>=5 中，其余不触发；不冒称精确圈复杂度 |
| 已知影响范围 | 同快照已解析 call 边反向可达不同节点数，排除自身，递归去重 | >=20 高，>=5 中，其余不触发 |
| 说明缺失 | 非空 docstring 或 current 且 confirmed 的非空人工备注视为有说明；只评价是否存在，不评价质量 | 两者都没有时触发“说明缺失”中级提示 |
| 人工复核 | 与节点相关的 stale 决策数量 | >0 触发待复核中级提示，不当作能力不足 |
| 维护/人员 | G1 无可信数据 | unknown，不触发高风险也不表示低风险 |

各阈值进入配置并随 analysis 或风险报告保存版本与摘要；无匹配规则时为“无已知触发项”，不是安全保证。未知指标放独立“数据不足”列表，不参与数值排序。图 coverage=partial 或 unresolved>0 时，影响范围标“已解析关系下界”，不推断缺失关系为零。

清单按严重级别降序、触发条数降序、已知影响范围降序、node_key 升序稳定排序；null 与数值分开。风险报告固定 analysis_id、人工覆盖层 revision 摘要和 risk_rules_digest，人工备注变更后生成新报告，不改写旧报告。验收阈值边界、同分顺序、递归去重、缺项 unknown、未解析下界提示及无成员数据时的页面命名。
