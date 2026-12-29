# 竞品一手资料核查（2026-09-28）

本笔记只记录官方仓库、官方文档和项目自有页面明确写出的事实；“未发现”表示在截至 2026-09-28 检查的公开一手资料中没有看到对应信息，不等于该项目绝对没有该能力。

## 快速结论

| 竞品 | 官方定位 | 主要能力 | 开源/收费信号 | 对本项目的直接启示 |
| --- | --- | --- | --- | --- |
| GitNexus | 面向企业代码库的 context engine | 将依赖、调用链、聚类、执行流建成知识图谱；CLI + MCP 连接 Cursor、Claude Code、Codex 等；另有 Web UI | 仓库为 PolyForm Noncommercial；官方说明提供商业许可、托管 SaaS 和自托管企业版。README 给出 Render 示例部署约 35 美元/月，不是产品统一价 | 竞争重点是“让 AI agent 不漏掉依赖”；本项目需要突出新人学习、知识沉淀和变更风险闭环，而不是只做图谱查询 |
| CodeWiki（FSoft-AI4Code） | 用依赖图为大型代码库生成 repository-level 文档 | 依赖图、模块层级、每模块 AI 文档和 Mermaid 图；支持增量更新、11 种语言、GitHub Pages viewer、MCP IDE 模式 | MIT；需外部 LLM API，或通过 Claude Code/Codex 订阅调用；官方仓库没有独立 SaaS 标价 | 文档自动生成是成熟替代方案；本项目的差异应落在“结构图谱 + 学习路径 + 风险动作”，不能只承诺自动写文档 |
| Code-Graph-RAG | 面向多语言 monorepo 的图谱增强代码 RAG/agent | Tree-sitter 为主，叠加 compiler frontends 和运行时 trace；Memgraph 存图；自然语言查询、代码检索、AST 安全编辑、死代码分析、代码优化 | MIT、开源免费；官方提供托管云、on-prem、定制开发/咨询/支持/培训，企业计划见官网 | 技术深度覆盖查询和变更操作；本项目应避免与其在“通用代码问答/编辑”正面竞争，优先打造面向团队的知识资产与培养工作流 |

## 1. GitNexus

### 官方事实

- README 将其称为 “The context engine for Enterprise Codebases”，并说明它把代码库索引为 knowledge graph，覆盖 dependency、call chain、cluster、execution flow；来源：[官方 README](https://github.com/abhigyanpatwari/GitNexus/blob/main/README.md)。
- 官方推荐使用 `npx gitnexus analyze` 建索引、`npx gitnexus setup` 接入编辑器；CLI + MCP 是日常开发路径，Web UI 用于浏览图谱和聊天；来源：[官方 README](https://github.com/abhigyanpatwari/GitNexus/blob/main/README.md)。
- 许可证文件是 PolyForm Noncommercial 1.0.0；来源：[LICENSE](https://github.com/abhigyanpatwari/GitNexus/blob/main/LICENSE)。这意味着不能简单按“宽松开源 MIT”理解其商业使用边界。
- README 的 Enterprise 段落明确写出 fully managed SaaS、self-hosted、商业许可，并列出 multi-repo、额外语言支持和优先支持；来源：[官方 README Enterprise](https://github.com/abhigyanpatwari/GitNexus/blob/main/README.md#enterprise)。
- 官方 Render 部署说明以默认资源估算约 35 美元/月（服务 25 美元、Web 7 美元、磁盘 2.50 美元）；这是部署样例成本，不是 GitNexus 的统一订阅价；来源：[官方 README Deploy to Render](https://github.com/abhigyanpatwari/GitNexus/blob/main/README.md#deploy-to-render)。

### 产品判断

GitNexus 的核心购买理由是“给 AI agent 一个全局架构上下文”，价值链偏向编码时的检索、影响分析和防止盲改。其图谱和 MCP 生态形成较强开发者工具壁垒，但对新人培养、知识内容运营和组织级学习结果没有明确承诺，这正是本项目可避开的正面战场。

## 2. CodeWiki（以及常被并称的 DeepWiki 类代码文档产品）

### 官方事实

- FSoft-AI4Code/CodeWiki README 的一句话定位是 “Repository-level documentation for large codebases, written by AI agents from the dependency graph”；来源：[官方 README](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/README.md)。
- 工作流是读取仓库、构建依赖图、将图切成模块层级，再由 agents 为每个模块和总览写文档并生成 Mermaid 图；支持增量更新，只修复受影响模块；来源：[官方 README Features/What's new](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/README.md#features)。
- README 列出 Python、Java、JavaScript、TypeScript、C、C++、C#、Kotlin、PHP、Ruby、Scala 共 11 种语言，并支持 `codewiki mcp` 让 IDE agent 驱动分析；来源：[官方 README](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/README.md#features)。
- 许可证是 MIT；来源：[LICENSE](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/LICENSE)。
- 官方 provider 文档说明：可使用 OpenAI-compatible、Anthropic、Azure OpenAI、Bedrock 等 API key；也可通过已登录的 Claude Code 或 Codex CLI 订阅运行，不按 token 另付费；来源：[Providers and models](https://github.com/FSoft-AI4Code/CodeWiki/blob/main/guides/providers.md)。
- 截至核查日期，官方仓库公开资料没有独立 hosted SaaS 套餐或统一产品标价；使用成本主要来自所选模型/API 或已有 Claude/Codex 订阅。

### 关于“DeepWiki”称呼

GitNexus 自己的 README 用 “Like DeepWiki, but deeper” 作对比语句，但这不是 CodeWiki 项目的官方同名关系。做竞品报告时建议把“CodeWiki（FSoft-AI4Code）”作为可核查的开源代码文档竞品；如需比较 DeepWiki 托管服务，应单独核验其官方产品页和条款，不要把两个名称的能力、价格或许可证混写。

### 产品判断

CodeWiki 把“代码结构理解”转化为可读文档，适合交接和架构阅读，且 MIT 降低了试用门槛。它的短板是结果主要是静态文档，学习路径、变更联动和风险处置不是核心闭环。本项目应把文档视为知识森林节点的输出，而不是最终产品形态。

## 3. Code-Graph-RAG

### 官方事实

- README 定位为：用 Tree-sitter 解析多语言代码库，结合 compiler-grade frontends 和 runtime traces 构建 Memgraph 知识图，再用自然语言查询、编辑和优化代码；来源：[官方 README](https://github.com/vitali87/code-graph-rag/blob/main/README.md)。
- 功能清单包括自然语言问答、按名称/意图检索真实源码、AST-grep 结构化重写、diff preview、死代码分析和运行时调用覆盖；来源：[官方 README What It Does](https://github.com/vitali87/code-graph-rag/blob/main/README.md#what-it-does)。
- 官方语言支持页/README 声明 Python、TypeScript/TSX、JavaScript、Rust、Go、Java、C/C++、C#、PHP、Lua、Dart 等完整支持，另有 Scala 及多种语言的结构化支持；来源：[官方 README Supported Languages](https://github.com/vitali87/code-graph-rag/blob/main/README.md#supported-languages)。
- 依赖和运行门槛包括 Python 3.12+、Docker（Memgraph）、cmake 和 ripgrep；安装包通过 PyPI 发布；来源：[官方 README Installation](https://github.com/vitali87/code-graph-rag/blob/main/README.md#installation)。
- 许可证是 MIT；README 明确写出 “open source and free to use”，并提供 fully managed cloud-hosted、on-premise、定制开发、集成咨询、技术支持合同和团队培训；来源：[官方 README Enterprise Services](https://github.com/vitali87/code-graph-rag/blob/main/README.md#enterprise-services) 与 [LICENSE](https://github.com/vitali87/code-graph-rag/blob/main/LICENSE)。官网套餐链接为 [code-graph-rag.com/enterprise](https://code-graph-rag.com/enterprise)，公开仓库未给出统一价格数字。

### 产品判断

Code-Graph-RAG 已覆盖“图谱 + RAG + agent 操作”，技术能力比纯可视化图谱更深，且直接面向 monorepo 和多语言场景。若本项目也把主叙事放在代码问答、搜索、自动修改，容易陷入高成本同质化；更可行的差异是利用已有解析结果组织中文知识卡片、角色化学习路径、变更到知识点的联动和团队风险指标。

## 对比边界与证据使用规则

1. “开源”不代表“无成本”：CodeWiki 和 Code-Graph-RAG 的软件许可证宽松，但都要承担模型、基础设施或运维成本；GitNexus 的 PolyForm Noncommercial 更需先核对商业许可。
2. 公开资料中的部署示例费用不应写成产品订阅价。当前只有 GitNexus README 给出 Render 资源估算；CodeWiki 未给 SaaS 标价；Code-Graph-RAG 仅公开企业服务入口。
3. 以上结论均基于项目官方 README、LICENSE、官方指南或项目官网链接，未用第三方博客、星标量或营销榜单推断产品成熟度。
