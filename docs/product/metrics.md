# 指标体系

> 当前版本**不包含任何遥测**，这是有意的设计：不联网，不采集数据。下表中的数值都是目标或假设，需要在试点中验证。

## 1. 北极星指标

**Time-to-First-PR（TTFPR）**：新人从拿到仓库，到第一个被合入的有效 PR（非纯文档、非格式调整）所用的工作日数。

- 为什么选它：它直接对应新人和导师都关心的结果"能独立贡献"，而且在 Git 平台上可以客观获取。
- 假设：使用本工具后，TTFPR 中位数比对照组缩短（幅度待验证，不预设数字）。
- 测量方法：试点中由组织者记录"仓库分配日期"和"首个 PR 合入日期"，扣除非工作日。
- 局限：受任务难度和评审速度影响大，需要尽量给两组分配难度相近的 issue；样本小时只看方向。

## 2. 输入指标（可被产品直接影响）

| 指标 | 定义 | 数据来源 | 目标（假设） |
|---|---|---|---|
| 首次分析成功率 | 首次分析成功的项目数 / 发起分析的项目数 | 本地事件日志 | ≥ 90% |
| 首图时间 | 启动到看到第一张图谱的时长 | 事件日志 / 可用性测试计时 | 中位数 ≤ 10 分钟 |
| 知识覆盖率 | 有映射的代码单元数 / 代码单元总数（`onboarding_metrics.knowledge_coverage`） | 产品内计算 | 收入知识包后提升 ≥ 15 个百分点 |
| 业务知识数 | 项目知识包中的知识点数 | 产品内计算 | 每个项目 ≥ 8 个 |
| 路径完成率 | 已完成步骤的分钟数 / 路径总分钟数 | 产品内计算 | 试点结束时 ≥ 60% |
| 人工复核量 | 确认或驳回映射的次数 | 事件日志 | 每个项目 ≥ 20 次，说明导师在参与 |
| 影响分析使用率 | 提交 PR 前做过快照对比的比例 | 事件日志 + 访谈 | ≥ 50% |

## 3. 护栏指标（不能恶化）

| 指标 | 说明 | 阈值（假设） |
|---|---|---|
| 映射精确率 | 对照 gold 集的 Precision | 不低于上一版本 |
| 导师额外耗时 | 每个项目用于筛选术语和复核映射的时间 | ≤ 30 分钟 |
| 分析耗时 | 500 个文件以内的仓库 | ≤ 60 秒 |
| 崩溃 / 分析失败率 | 失败次数 / 分析次数 | ≤ 5% |
| 隐私 | 事件日志里不得出现源码、路径明文、标识符 | 0 次违规，由代码审查和测试保证 |

## 4. AARRR 漏斗

| 阶段 | 定义 | 衡量方式 |
|---|---|---|
| Acquisition 获取 | 访问 README 或下载发布包 | GitHub / Gitee 的 Star、Clone、Release 下载数；文章阅读量 |
| Activation 激活 | 成功分析一个仓库，并打开学习路径 | 本地事件 `analysis_succeeded` + `plan_generated`（试点中导出） |
| Retention 留存 | 第 7 天或第 14 天仍在打卡或重新分析 | 事件日志中的活跃日期 |
| Referral 传播 | 分享知识包或推荐给同学、同事 | 知识包导出次数；问卷中的 NPS 问题 |
| Revenue 收入 | 团队版意向或付费 | 意向登记表；团队版试用申请数（远期） |

## 5. 埋点方案：需主动开启的本地事件日志（V1 规划）

原则：

- 默认关闭，在设置页由用户显式开启。
- 只写入本地文件 `~/.forest-atlas/events.jsonl`，产品没有任何上传通道。
- 用户在"导出"页查看内容后，手动把文件发给试点组织者。
- 属性中只记录计数、比例、枚举值和 id 的哈希；不记录源码、文件路径、标识符和知识包内容。
- 公共属性：`ts`、`app_version`、`session_id`（随机值）、`project_hash`（项目 id 的 SHA-256 前 8 位）。

| 事件 | 触发时机 | 属性 |
|---|---|---|
| `app_started` | 启动器成功打开页面 | `storage`（sqlite/mysql）、`port_fallback`（bool） |
| `project_registered` | 注册新项目 | `project_hash` |
| `analysis_succeeded` | 分析完成并发布快照 | `files_scanned`、`files_parsed`、`nodes`、`edges`、`diagnostics`、`duration_ms`、`coverage`（complete/partial） |
| `analysis_failed` | 分析失败 | `error_code`（如 `no_sources`、`source_changed`） |
| `terms_suggested` | 打开术语候选 | `candidates` |
| `term_promoted` | 候选收入知识包 | `rank`（候选排名）、`is_bigram` |
| `mapping_reviewed` | 确认或驳回映射 | `decision`、`signal_kinds`、`confidence_bucket` |
| `plan_generated` | 生成学习路径 | `steps`、`total_minutes`、`budget_minutes`、`mastered_count`、`truncated` |
| `step_toggled` | 打卡或取消打卡 | `step_kind`（knowledge/code）、`done`、`completion_after` |
| `risk_viewed` | 查看风险详情 | `level`、`top_factor` |
| `impact_compared` | 对比两个快照 | `changes`、`impacted`、`tests`、`reviews` |
| `manual_edge_added` | 人工补边 | `kind`（call/import） |
| `events_exported` | 用户导出日志 | `event_count` |

## 6. 指标与决策

| 若观察到 | 则说明 | 行动 |
|---|---|---|
| 激活率低，卡在分析失败 | 解析兼容性有问题 | 按 `error_code` 排查，优先修复最常见的原因 |
| 术语候选大量排名靠后才被收入 | 打分公式不准 | 调整过滤词表和 spread 权重 |
| 驳回率高且集中在某个知识点 | 对应规则有问题 | 用 P/R/F1 的按知识点拆分定位规则 |
| 完成率高，但 TTFPR 没有改善 | 路径内容和实际任务脱节 | 加强"目标节点"导向的路径 |
