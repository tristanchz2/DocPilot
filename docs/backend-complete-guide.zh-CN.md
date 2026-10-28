# Backend 全量技术文档：架构、逐文件实现与维护指南

本文解释当前工作区的 `backend/`，包括 Basic / Academic / Requirement LangGraph Agent、强制 RAG 与实时执行进度。原聊天章节核对于 **2026-10-18**；**2026-10-27** 对照当前源码补充第 13–16 章，说明完整执行链路、上下文管理和 Skill。原逐文件附录未全部重新生成，其统计不代表当前代码规模。阅读对象是需要理解、维护、答辩或继续开发本项目的开发者。

文档覆盖应用代码、SQL、镜像与依赖配置、集成测试、离线测试和验证脚本，并补充本轮新增的 `agent_progress.py`。`__pycache__`、`.pytest_cache`、`.pyc` 等运行产物不作为源文件；实际 `.env` 中的配置值与密钥不在本文中复制。所有“当前实现”均以本次工作区源码为准，不能理解为线上系统的运行状态或质量保证。

本文按“整体行为 → 数据和调用关系 → 每个文件 → 操作与边界 → 自动提取索引”组织。相对源码链接可以直接从仓库文档跳转；附录的字段和函数索引用于进一步定位，不替代正文中的设计解释。

## 阅读导航

1. [系统功能与技术选型](#1-系统功能与技术选型)
2. [运行链路与数据模型](#2-运行链路与数据模型)
3. [根目录、数据库与应用入口](#3-根目录数据库与应用入口)
4. [Core 公共机制](#4-core-公共机制)
5. [HTTP 路由逐文件说明](#5-http-路由逐文件说明)
6. [Schema 逐文件说明](#6-schema-逐文件说明)
7. [LangGraph Agent 逐文件说明](#7-langgraph-agent-逐文件说明)
8. [业务服务逐文件说明](#8-业务服务逐文件说明)
9. [预处理子系统逐文件说明](#9-预处理子系统逐文件说明)
10. [测试与验证文件逐文件说明](#10-测试与验证文件逐文件说明)
11. [配置、部署、排错与实现边界](#11-配置部署排错与实现边界)
12. [源码自动提取附录](#12-源码自动提取附录)
13. [LangGraph 与完整请求流程](#13-langgraph-与完整请求流程)
14. [Context compaction 与预算管理](#14-context-compaction-与预算管理)
15. [Academic Skill 的实际机制](#15-academic-skill-的实际机制)
16. [维护与验证说明](#16-维护与验证说明)

## 1. 系统功能与技术选型

### 1.1 产品能力

后端提供一个按用户和项目隔离的知识助手。用户注册、登录后创建项目，上传资料；系统把资料转换为 Markdown，切块、生成摘要与向量、提取概念。用户可以检索这些资料，也可以通过 Basic 或 Academic Agent 与资料交互。Academic 相关功能进一步提供概念组织、练习、答题记录、掌握程度和错题讲解。

主要业务实体的含义如下：

| 概念 | 在本项目中的含义 | 不应混淆的对象 |
|---|---|---|
| Project | 知识资料和专家模式的边界，属于一个用户 | 不是文件夹路径，也不是 LangGraph 的 graph |
| Collection | 用户给多个项目建立的收藏/分类集合 | 不会自动把项目合并为一个检索库 |
| Document | 上传原文件的记录、处理状态及存储位置 | 原文件和归一化 Markdown 分别保存 |
| Chunk | 用于检索、引用和概念来源的文本片段 | 不等于 PDF 页，也不等于完整章节 |
| Concept | 从材料提取并在项目内归一化去重的知识点 | 不是模型临时生成的任意标签 |
| Topic | 概念树中的主题分组 | 与 Project / Collection 无关 |
| Study item | 持久化的 flashcard 或 quiz | Agent 的练习草稿默认不入库 |
| Agent | 使用 LangGraph 循环调用模型和受限工具的执行器 | 文档上传流水线本身不是 Agent |

### 1.2 技术组成

| 技术 | 当前用途 | 实现位置与选择含义 |
|---|---|---|
| Python 3.12 镜像 | 后端运行环境 | Dockerfile 的基础镜像；不是声明所有开发机只能使用 3.12 |
| FastAPI / Starlette / Uvicorn | HTTP、依赖注入、中间件、后台任务、ASGI 服务 | `main.py`、`routers/`；同步处理函数与异步请求传输并存 |
| Pydantic | 请求、响应、工具参数及部分模型输出校验 | `schemas/`、Agent 工具、概念树；HTTP schema 与工具 schema 的严格程度不同 |
| psycopg 3 | PostgreSQL 连接、参数化 SQL、事务 | `database.py`；没有 SQLAlchemy ORM，也没有连接池层 |
| PostgreSQL + pgvector | 业务数据、JSONB、向量相似度、全文检索 | SQL 的 `vector`、`<=>`、`tsvector`、GIN 和 RRF |
| LangGraph | 状态图、条件边、Agent 工具循环 | `agents/graph.py`；模型调用通过本项目自己的 HTTP 适配器完成 |
| Ollama / OpenAI-compatible HTTP | 对话、结构化生成、向量 | 支持不同请求/响应协议；“兼容”不表示任意提供方能力都相同 |
| Chonkie | Markdown 递归切块 | `chunking_service.py`；包含 tokenizer 与基础切分回退 |
| Docling Serve | PDF、Office 等外部文档转换 | 后端通过 HTTP 提交异步任务，不在 Python 进程中嵌入 Docling 模型 |
| LibreOffice headless | `.doc/.ppt/.xls` 转现代 Office 格式 | 隔离临时目录和进程超时后交给预处理工具 |
| boto3 / S3-compatible storage | 原始文件上传、读取、删除 | 可对接 RustFS 等；本地模式通过配置明确选择 |
| pwdlib / Argon2、PyJWT | 密码哈希、签名登录凭据 | Cookie 保存 JWT，数据库负责确认用户仍存在且启用 |
| httpx / urllib | 模型与转换服务 HTTP 通信 | 新的可取消链路使用 httpx；旧服务仍有同步 urllib 请求 |
| Redis | 当前健康检查中的连通性探测 | 没有发现基于 Redis 的任务队列或对话缓存实现 |
| pytest / unittest / MockTransport | 接口、数据库、协议和离线行为验证 | 测试大量替换模型输出，不证明真实模型回答质量 |

### 1.3 分层关系

```mermaid
flowchart TD
    Client[前端或 HTTP 客户端] --> Main[main.py / ASGI 中间件]
    Main --> Router[routers: HTTP 与鉴权]
    Router --> Schema[schemas: 输入输出合同]
    Router --> Service[services: 业务操作]
    Router --> Runtime[agents/runtime.py]
    Runtime --> Graph[LangGraph: agent 与 tools 循环]
    Graph --> Tool[受专家白名单限制的工具]
    Tool --> Service
    Tool --> DB[database.py / 参数化 SQL]
    Service --> DB
    DB --> PG[(PostgreSQL + pgvector)]
    Service --> Storage[S3 或本地原文件]
    Service --> Converter[Docling / LibreOffice]
    Service --> Model[用户配置的模型服务]
    Graph --> Model
```

这个分层是当前代码的主要方向，但并非完全独立的领域架构。例如文档处理编排仍在 `routers/documents.py`，`database.py` 集中了多个业务域的 SQL，部分服务自行构造 HTTP 请求。阅读时应沿真实调用追踪，不要假设每个路由都只调用一个 service。

## 2. 运行链路与数据模型

### 2.1 启动和身份验证

Uvicorn 导入 `app.main:app`，FastAPI lifespan 执行数据库初始化，再把上次中断而残留的 processing 文档标记为失败。接收请求时，中间件实施请求体限制和 CORS；受保护路由通过 `Depends(current_user)` 获取 Cookie，验证 JWT，然后查数据库确认用户有效。

JWT 使用 HS256，`sub` 是字符串化用户 ID，包含 `iat`、`exp`。普通登录有效期 12 小时，记住登录为 30 天；普通登录不设置持久 Cookie 的 `max_age`，JWT 自身仍有到期时间。登出清 Cookie，没有服务端 JWT 吊销列表。

### 2.2 上传和知识构建

```mermaid
sequenceDiagram
    participant U as 客户端
    participant R as documents 路由
    participant S as 原文件存储
    participant D as PostgreSQL
    participant B as 进程内后台任务
    participant M as 转换和模型服务
    U->>R: 上传项目文件
    R->>R: 检查用户、项目、扩展名和体积
    R->>S: 保存原始字节
    R->>D: 创建 processing 文档记录
    R-->>U: 201 + 当前处理状态
    R->>B: FastAPI BackgroundTasks
    B->>M: 格式升级 / 转 Markdown
    B->>D: 可选保存带版本的全文
    B->>B: 切块并定位精确字符范围
    B->>M: 摘要、Embedding、概念提取
    B->>D: chunks、概念及来源关系
    B->>D: ready / completed
    B->>M: 项目空闲时尝试概念组织
```

上传限制分两层：单文件最大 50 MiB，请求体最大 51 MiB，用于容纳 multipart 额外字节。返回成功接收不等于转换成功；前端需要读取文档状态。失败时写入阶段和错误消息，重试读取已保存原文件、清理旧结果并重新处理，不是从上次失败步骤断点恢复。

这是进程内任务机制，没有持久化队列、任务租约、跨进程调度器。服务重启会中断任务；启动时的失败收尾解决“永久 processing”显示问题，但不能等同于可靠任务恢复。

### 2.3 检索及 RAG

检索先确定 `user_id + project_id`，可选再限制 document IDs。Dense 路径通过查询向量与 chunk embedding 的余弦距离排序；Sparse 路径通过英文 PostgreSQL 全文查询，对 chunk 文本和文档摘要计算相关性。两路候选用倒数排名融合：

```text
rrf_score = dense_weight / (rrf_k + dense_rank)
          + sparse_weight / (rrf_k + sparse_rank)
```

没有命中的一路贡献 0。默认 RRF 常量为 60；数据库每路候选通常为 `max(top_k * 5, 40)`。范围条件进入候选 SQL，再进行排序和截取，避免先全库 Top-K 后过滤造成漏掉指定文件。返回分数是融合排名分数，不是模型置信度或“答案正确概率”。

向量生成失败、数据库检索路径不可用时有关键词回退；最终无匹配也可能返回范围内早期片段并标记零分。因此消费端不能把“返回了 chunks”理解为一定找到了语义相关证据。旧 RAG 把这些片段加入提示词再回答。

### 2.4 Agent 对话

Basic / Academic / Requirement 的共同流程是：路由确认项目 → runtime 根据数据库中的 `projects.expert` 选择专家 → 建立请求上下文和工具白名单 → 可选 Query Expansion → 强制 search_knowledge → Grader 评估与有条件补检索 → 模型按需调用工具 → 生成回答 → 核验及有限返工 → 再验证来源。详细分层图见第 13 章。

```mermaid
flowchart LR
    START --> agent[agent: 评分、决策与回答]
    agent -->|存在 tool_calls| tools[tools: 校验并执行]
    tools --> agent
    agent -->|无 tool_calls| END
```

上图表示首轮检索之后的 LangGraph 循环。首轮检索在 runtime 中通过已有 execute_tools 强制执行，计入工具预算，使用当前 query、mode 和当前授权项目，初始调用固定 top_k=5。检索失败或工具结果超预算会阻止进入主图回答（此前可能已经调用 Expansion 模型）；成功但无来源时继续执行，提示词要求说明证据不足。随后模型仍可列文档、补充检索、读片段，或使用 Academic 学习工具。Basic、Academic 与 Requirement 共用同一个图，差异在指令和允许调用的工具。

`ctx.sources` 按文档及 chunk 编号去重；再次读取相同原文不会清除已有检索分数。分数是 RRF 排名分，不是答案正确率。无检索评分的原文保留 null。前端全文和 Agent 回答均可展开 evidence，数值显示四位小数。

聊天页面通过 `Accept: application/x-ndjson` 获取 retrieval、tool、model、validation 的真实执行事件，每步含 running/completed/failed 状态，最终 result 保留原 ChatResponse。普通客户端及非 Agent 路径保持 JSON。已开始的流通过 error 事件报错，HTTP 200 本身不代表回答成功。详见 [Agent 技术说明](langgraph-agents.zh-CN.md#实时执行状态)。

回答语言由当前问题决定（明确指定其他输出语言时除外），不跟随历史或检索材料语言。此规则通过提示词实现，尚无生成后的语言检测或翻译重试。前端用 react-markdown/remark-gfm 渲染正常 assistant 回答，来源仍由 SourcesAccordion 独立展示。执行记录保存在当前页面消息中，刷新后不恢复。

`AGENTS_ENABLED` 默认开启；项目是 basic/academic/requirement 时进入 Agent。其他专家名称，或开关关闭时，继续走原有项目问答路径。请求历史由客户端提交；当前图没有 checkpointer、持久化会话状态或长期记忆。

### 2.5 全文与长文档回答

全文能力要求上传时保存的规范化 Markdown，而不是临时把检索片段拼起来冒充全文。保存记录包含版本、SHA-256、完整性标记和 chunk 对应字符范围。只有 ready/completed、转换完整、哈希一致且范围有效的文件，才可被完整文件回答使用。

短全文在预算内直接发送模型；长全文在开关允许且问题类型适合时，先按连续文本范围分组，产生面向问题的笔记，再逐层合并，最后回答。分组保留原文顺序和覆盖范围；模型笔记是有损摘要，仍可能遗漏信息，所以完整枚举类任务不能自动视为适合层次摘要。

### 2.6 学习功能

概念提取以真实 chunk 为来源，归一化名称后在项目内合并。主题树由模型建议、服务校验、数据库替换。生成练习时选择指定知识点，或按掌握程度、练习数量和来源覆盖选择；用原文片段生成并校验题目；正式学习 API 保存题目和来源关系。

Quiz 提交答案后才通过答题响应显示正确选项和解释；普通题目列表隐藏它们。Flashcard 的 `again/hard` 计为未掌握，`good/easy` 计为正确。掌握度使用最近最多 5 次结果，未练习为 `null`；这只是当前实现的简单统计，不是间隔重复算法或心理测量模型。

Academic Agent 的 `draft_practice` 复用生成准备逻辑，只返回通过验证的草稿，明确 `saved=false`，不会增加 `study_items` 或作答记录。

### 2.7 数据表与关联

| 表 | 关键数据与约束 | 被哪些流程使用 |
|---|---|---|
| `users` | 用户、邮箱、密码哈希、启用/验证状态、资料 | 注册、登录、用户隔离 |
| `auth_tokens` | 认证 token 相关预留记录 | 当前邮箱验证/重置路由没有形成完整 token 验证流程 |
| `projects` | 用户所有权、标题、expert、pin/archive | 所有项目级访问的根边界 |
| `collections` | 用户项目集合 | 分类管理 |
| `collection_projects` | 集合与项目复合主键 | 多对多，重复添加幂等 |
| `user_settings` | 每用户一行模型配置、地址、API key、向量维度 | 摘要、检索、生成、Agent |
| `user_preprocessor_settings` | `(user_id, file_type)` 复合主键 | 每文件类型选择转换器 |
| `project_documents` | 文件元数据、storage key、状态、阶段、摘要 | 上传、状态轮询、下载、检索 |
| `document_chunks` | 文本、位置索引、token count、无固定维度 vector | 检索、引用、概念和题目来源 |
| `document_fulltexts` | document_id 主键、版本、Markdown、哈希、范围 | 可选全文回答和一致性检查 |
| `concept_topics` | 主题名、项目、显示顺序 | 概念树分组 |
| `concepts` | `(project_id, name_key)` 唯一、描述、向量、父节点、主题 | 概念去重、组织和练习选择 |
| `concept_chunks` | 概念与 chunk 的关联，同时记录 document_id | 溯源、文档删除清理 |
| `study_items` | concept_id、kind、JSONB payload、收藏/错题/验证状态 | 持久化 flashcard / quiz |
| `study_item_sources` | `(item_id, chunk_id)` 复合主键 | 题目原文依据 |
| `study_attempts` | 题目、用户、正确与否、JSONB response、时间 | 掌握度、错题讲解 |
| `concept_reviews` | 概念、用户、讲解、based_on、wrong_count | 复用基于既有作答生成的讲解 |

```mermaid
erDiagram
    users ||--o{ projects : owns
    users ||--o{ collections : owns
    projects ||--o{ collection_projects : included
    collections ||--o{ collection_projects : contains
    projects ||--o{ project_documents : contains
    project_documents ||--o{ document_chunks : split_into
    project_documents ||--o| document_fulltexts : normalized
    projects ||--o{ concepts : contains
    concept_topics o|--o{ concepts : groups
    concepts ||--o{ concept_chunks : grounded_by
    document_chunks ||--o{ concept_chunks : supports
    concepts ||--o{ study_items : practised_by
    study_items ||--o{ study_item_sources : grounded_by
    document_chunks ||--o{ study_item_sources : supports
    study_items ||--o{ study_attempts : answered
    concepts ||--o{ concept_reviews : explained
```

数据库使用外键级联删除，但“来源被删后没有任何依据的概念/题目”还需要业务清理逻辑。数据库事务无法同时覆盖 S3 文件操作，所以删除项目/文件时，DB 删除成功而对象存储删除失败可能留下孤立对象；代码记录错误，不会恢复已删除业务记录。

## 3. 根目录、数据库与应用入口

### `backend/.dockerignore`

[源码](../backend/.dockerignore)。Docker 构建上下文过滤文件，排除 Python bytecode、`__pycache__`、`.pytest_cache` 和 `.venv`。这样开发机的解释器环境和缓存不会进入镜像。它只控制构建时发送的文件，不控制运行时 bind mount，也不替代 `.gitignore`。

### `backend/Dockerfile`

[源码](../backend/Dockerfile)。基于 `python:3.12-slim`，设置不写 `.pyc` 和无缓冲日志，安装 LibreOffice Writer/Calc/Impress 的无 GUI 包，先复制 requirements 安装依赖，再复制 `app/`，创建 `/app/uploads`。先复制依赖文件有利于复用 Docker 层缓存。

容器入口为 `uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`。`--reload` 是当前开发运行方式；Dockerfile 没有多 worker 生产部署配置。它没有把 `tests/`、`unit_tests/`、`database/init.sql` 一并复制进镜像，也没有安装开发依赖；运行测试需要另外挂载文件和安装 `requirements-dev.txt`。

### `backend/requirements.txt`

[源码](../backend/requirements.txt)。声明应用直接依赖：FastAPI `0.116.1`、email-validator `2.2.0`、PyJWT `2.10.1`、psycopg[binary] `3.2.9`、pwdlib[argon2] `0.2.1`、redis `6.4.0`、uvicorn[standard] `0.35.0`、python-multipart `0.0.32`、httpx `0.28.1`、langgraph `1.2.16`；Chonkie 使用 `>=1.7.0`，boto3 使用 `>=1.35.0`。

方括号 extras 安装二进制驱动、Argon2 或 Uvicorn 扩展等能力。这里没有全量锁定传递依赖；特别是带 `>=` 的包，在不同安装时间可能得到不同版本。因此本文描述源码调用方式，不能替代部署环境中的实际安装清单。

### `backend/requirements-dev.txt`

[源码](../backend/requirements-dev.txt)。提供 pytest `8.3.4` 和 httpx `0.28.1`。pytest 运行集成套件，httpx 同时用于 FastAPI 测试客户端及协议替身。它不包含运行应用所需的全部包，通常与主 requirements 一起安装。

### `backend/pytest.ini`

[源码](../backend/pytest.ini)。设置 `testpaths=tests`、`pythonpath=.`、`addopts=-q --tb=short`。从 backend 目录运行 pytest 时可以导入 `app`，默认只收集 `tests/`；`unit_tests/` 的 unittest 用例需要显式执行。简短输出不会改变测试隔离或数据库行为。

### `backend/database/init.sql`

[源码](../backend/database/init.sql)。完整初始化 SQL，创建 pgvector 扩展、业务表、约束和索引。Identity bigint 作为多数主键，时间使用 TIMESTAMPTZ，灵活题目内容使用 JSONB，向量列为无固定维度的 `vector`。文件包含全文表定义，供新库初始化。

`IF NOT EXISTS` 使创建操作可重复，但不会自动把所有旧表结构升级到新版。这与应用启动中的增量 `ALTER` 是两套维护位置；改字段时必须检查两边。SQL 没有迁移版本号、回滚脚本或 Alembic 管理。

### `backend/app/__init__.py`

[源码](../backend/app/__init__.py)。包入口，使 `app` 能作为 Python package 被 Uvicorn、测试和相对导入使用。唯一的全局初始化动作是调用 `setup_logging()`：任何 `import app.*` 的进程（Uvicorn、维护脚本、worker、测试）都会装上日志 handler。真正的应用创建与 startup 在 `main.py`。

### `backend/app/main.py`

[源码](../backend/app/main.py)。创建 FastAPI app，注册 lifespan、51 MiB 请求限制、带 credentials 的 CORS，安装 12 个业务 router。CORS origin 从 `CORS_ORIGINS` 逗号拆分，允许 GET/POST/PATCH/DELETE 和 Content-Type。

lifespan 先 `initialize_database()`，再 `fail_interrupted_documents()`，之后开始服务。文件还保留对若干 schema、依赖和服务函数的重导出，兼容旧导入和测试。它不负责 Agent 推理，不保存聊天历史；默认 FastAPI OpenAPI 文档由注册路由和 Pydantic schema 形成。

### `backend/app/auth.py`

[源码](../backend/app/auth.py)。封装密码 hash/verify 和 JWT create/decode。`PasswordHash.recommended()` 使用已安装 Argon2 支持处理密码；PyJWT 验证签名、算法及时间相关声明。无效、过期、格式错误或缺少合法 sub 的 token 返回 `None`，交由依赖层转 401。

密钥取 `AUTH_SECRET_KEY`，代码有本地开发默认值。这个模块不操作 Cookie、不查数据库、不发送邮件；这些分别属于路由、数据库和当前未完整实现的邮件流程。

### `backend/app/dependencies.py`

[源码](../backend/app/dependencies.py)。`current_user` 是 FastAPI 通用鉴权依赖：读取别名为 `knowledge_hub_session` 的 Cookie → 解码 ID → 查询用户 → 检查 `is_active`。`public_user` 只输出 ID、昵称、邮箱、电话和生日，避免把密码哈希返回给客户端。

这里证明“是谁”，项目、文档、概念的“能访问什么”由后续 router/service/SQL 再校验。JWT 有效但用户已删除或禁用时仍会拒绝访问。

### `backend/app/database.py`

[源码](../backend/app/database.py)。当前最大的持久化模块，集中连接管理、建表升级和所有业务 SQL。采用 psycopg `dict_row`，查询结果是字典，使用 `%s` 参数绑定和连接上下文完成事务提交/回滚。多数操作独立开连接，未使用 ORM 或 pool。

实现可以按下列区块阅读：

| 区块 | 代表函数 | 实现重点 |
|---|---|---|
| 连接与初始化 | `connect`、`initialize_database` | 环境连接串、开发地址回退、建表与增量字段；可取消请求中注册连接并限制查询时间 |
| 账户 | `find_user_by_*`、`create_user`、`update_profile` | 邮箱查询、密码与资料更新；返回 dict |
| 项目 | `list_projects`、`find_project_by_id`、`update_project` | 所有权过滤；标题、置顶、归档；删除依赖外键级联 |
| 集合 | `add_project_to_collection` 等 | 校验集合/项目归属，复合主键避免重复关系 |
| 用户设置 | `get_user_settings`、`update_user_settings` | 缺失时创建默认记录；多模型字段一并存储 |
| 文档 | `create_project_document`、`restart_failed_document` 等 | 状态、阶段、错误、摘要，失败重试及原结果清理 |
| Chunk | `save_document_chunks`、`get_document_chunks` | 按顺序入库，向量文本转换为 pgvector，读取按 chunk_index 排序 |
| 概念 | `save_document_concepts`、`replace_concept_tree` | 项目内规范名 upsert，来源关系、主题和 parent 更新 |
| 学习 | `create_study_items`、`record_study_attempt`、`study_progress` | JSONB 题目、来源、作答统计与错题讲解 |
| 检索 | `search_project_chunks`、`hybrid_search_chunks` | 关键词基础查询、dense/sparse 候选、RRF 与回退 |

`_lock_project` 为相关写入取得项目行锁，`_prune_ungrounded_study_data` 清理失去来源的题目/概念和空主题。重试文档时需要考虑概念 ID 的稳定性及共享来源，不能简单把整个项目知识图删除重建。

`hybrid_search_chunks` 把所有权和可选文件范围放入两路候选查询。FTS 查询拼接 chunk 与文档摘要，而现有 GIN 索引主要针对 chunk content，不能据此断言整个拼接查询都命中索引。向量列不限制维度，也没有看到 HNSW/IVFFlat 索引创建；这为不同配置保留灵活性，但检索规模和向量维度一致性需要部署时评估。

在可取消请求中，连接设置较短的连接超时和 SQL statement timeout，并向当前 transport 登记以便 cancel。这个机制覆盖加入该上下文的数据库调用，不表示所有后台任务天然具有同样的取消能力。附录提供该模块所有顶层函数签名。

### `backend/app/fulltext_schema.sql`

[源码](../backend/app/fulltext_schema.sql)。独立的幂等增量 DDL，仅创建 `document_fulltexts`。主键 document_id 同时是级联删除外键；完整性只能为 `complete/partial/unknown`；notes 和 source_ranges 使用 JSONB。

当 `DOCUMENT_FULLTEXT_ENABLED` 或 `DOCUMENT_FULLTEXT_CHAT_ENABLED` 开启时，应用初始化加载它，为已有部署添加全文存储；两个开关均关闭时不会在启动增量流程中执行它。它不回填历史文件，不调用转换器，也不从 chunks 猜测全文。与 init.sql 中的同名定义应保持一致。

## 4. Core 公共机制

### `backend/app/core/__init__.py`

[源码](../backend/app/core/__init__.py)。导出 `get_ssl_context` 与 `validate_password_strength`，提供稳定导入路径。它不统一导出所有 core 模块；文档预算和上传限制仍通过各自模块引用。

### `backend/app/core/security.py`

[源码](../backend/app/core/security.py)。密码复杂度要求至少一个小写字母、一个大写字母和一个数字，长度由请求 schema 限制。验证器抛 ValueError 后 Pydantic 将其转为字段校验错误。

SSL context 优先遵守 `SSL_VERIFY`，再读取自定义 CA (`SSL_CERT_FILE` 或 `REQUESTS_CA_BUNDLE`)，再尝试 certifi 与系统 CA。代码末尾还有创建标准 context 失败时的未验证回退。此函数只影响显式调用它的 HTTP 客户端，不能理解为全进程统一 TLS 策略。

### `backend/app/core/endpoints.py`

[源码](../backend/app/core/endpoints.py)。`openai_compatible_url(base_url, resource)` 归一化 URL：清空末尾 `/`；若已经以目标资源结尾则原样返回；只有空路径或根路径才补 `/v1`；最后追加资源。

例如 `https://host` 与 `https://host/v1` 都能得到一次 `/v1/chat/completions`；自定义代理前缀也得到保留。它只拼 URL，不验证模型能力、凭据或服务是否可达。

### `backend/app/core/upload_limit.py`

[源码](../backend/app/core/upload_limit.py)。ASGI 中间件在业务解析 multipart 前约束请求大小。既检查 Content-Length，也包装 receive 累计实际 body 字节，因此不能通过省略长度绕过限制。超限返回 413。

这与文档路由的单文件 50 MiB 检查互补：中间件限制整个 HTTP 请求，路由限制上传文件本身。它不是分块上传协议，也不会把大文件拆成多个作业。

### `backend/app/core/document_chat.py`

[源码](../backend/app/core/document_chat.py)。集中全文问答开关、`ModelLimits` 和输入预算。`feature_enabled` 只接受 true/false，缺省 false。`model_limits` 从 `DOCUMENT_CHAT_MODEL_LIMITS` JSON 按 `provider/model` 查 context、output、timeout，验证数值类型及上下文余量，配置不全时明确报错。

`input_units` 按 UTF-8 字节和消息封装余量估计，不是 tokenizer 的实际 token 数；`fits_budget` 加上输出预留和 512 安全余量判断是否准入。实现选择在过大时改变处理路径或拒绝，不通过静默截断冒充完整输入。

### `backend/app/core/document_hierarchy.py`

[源码](../backend/app/core/document_hierarchy.py)。`HierarchyConfig` 定义层次处理的组数、层数、调用次数、笔记容量、累计输入/输出、总时间和最终回答预留。`JobBudget` 使用 monotonic 时钟及 ContextVar 保存本次任务预算，支持前置计划检查与逐调用记账。

默认最大组数 6、合并层数 2、调用 12、笔记输出 768、笔记字节 8192、累计输入 120000、累计输出 12000、总时间 180 秒、最终预留 45 秒、最小压缩比例约束 0.20。这里限制的是任务资源上界；预估可运行不保证模型服务在时限内返回。预算对象是请求内状态，不是持久化账单。

### `backend/app/core/logging_config.py`

[源码](../backend/app/core/logging_config.py)。`setup_logging()` 由 `app/__init__.py` 在**包被导入时**执行一次（`main.py` 的 lifespan 也调一次，幂等），给 root logger 装上 stderr handler（可选再装一个文件 handler），否则各处的 `logger.info` 会被默认的 WARNING 级别丢掉。幂等：用 handler 上的标记属性避免重复添加。

放在包导入而不是只放在 lifespan，是因为维护脚本、后台 worker、测试等不走 FastAPI 启动流程的进程同样需要日志；只挂在 lifespan 上时这些进程里的 `logger.info` 会被静默丢弃。

级别由 `LOG_LEVEL` 决定，缺省 INFO；未显式设置且处于 pytest（`pytest` 已在 `sys.modules` 或存在 `PYTEST_CURRENT_TEST`）时降为 WARNING，保持测试输出安静。`LOG_FILE` 指定路径时会额外写文件（自动建目录）。同时把 httpx/urllib3/docker 等第三方 logger 压到 WARNING。

它只负责把日志送出去，不负责采集调用次数；模型调用的逐条记录由 `services/llm/llm_trace.py` 产生。

## 5. HTTP 路由逐文件说明

路由层负责 HTTP 参数、身份依赖、资源所有权、状态码和响应模型。以下逐文件解释行为；完整 method/path/function/response_model 对照见附录。路径中的 project_id、document_id 只是客户端输入，不能作为授权结果。

### `backend/app/routers/__init__.py`

[源码](../backend/app/routers/__init__.py)。把 12 个子模块中的 `router` 重新命名为 `auth_router`、`chat_router` 等并列出 `__all__`，供 main 一次导入。导入会创建路由对象，但真正将其安装到应用由 `app.include_router` 完成。

### `backend/app/routers/auth.py`

[源码](../backend/app/routers/auth.py)。前缀 `/api/auth`，提供注册、登录、退出、读取/更新个人资料，以及邮箱验证和密码重置相关接口。注册先查询邮箱重复，再捕获数据库 UniqueViolation 处理并发注册；初始昵称为空。登录校验启用状态和密码后设置 HttpOnly、SameSite=Lax 的 Cookie，Secure 根据环境选择。

需要按实际代码理解认证完成度：注册后可直接登录；`verify-email` 不校验提交 code；`forgot-password` 只返回提示；`reset-password` 根据 email 更新密码，没有验证 code 或重置 token。这不是完整的邮箱所有权验证流程，且未经身份验证的密码重置是当前明确存在的访问控制缺口。本文记录现状，没有在文档任务中修改它。

### `backend/app/routers/projects.py`

[源码](../backend/app/routers/projects.py)。项目 CRUD，支持标题、置顶和归档；所有操作按当前用户过滤。创建时接受 schema 中的专家枚举，修改接口会拒绝改变 expert，所以项目模式实际在创建时确定。

删除前获取项目文件 storage keys，删除数据库项目后逐个尝试删除原文件。存储故障记录日志，数据库级联删除仍已完成。空 PATCH、空标题和资源不存在分别由 schema/路由处理；未授权访问通常以 404 隐藏他人资源存在性。

### `backend/app/routers/collections.py`

[源码](../backend/app/routers/collections.py)。集合创建、列出、重命名、删除及增删项目关联。集合和项目必须属于当前用户；数据库复合主键让重复加入同一个项目成为幂等操作。

删除集合只删除集合与关系，不删除项目；删除项目通过外键清理其集合关系。这一模块负责导航/组织，不参与文档转换或跨项目 RAG。

### `backend/app/routers/documents.py`

[源码](../backend/app/routers/documents.py)。既是文档 HTTP 层，也是当前上传处理的编排中心。主要接口涵盖上传、列表、chunk 列表、下载、删除和失败重试。上传验证项目和文件类型，读取受限字节，生成去除目录成分的 storage key，先保存原件，再创建 processing 记录并安排后台处理。

后台处理依次调用 preprocessing、可选全文保存、chunking、摘要、embedding、概念提取和数据库写入。每个阶段更新 processing_stage；异常写入 failed/error_message；兜底处理防止未知异常留下永久 processing。`_organise_when_idle` 等待项目无 processing 文档后组织未排序概念，批量上传时不应每个文件都立即重组一次。

下载返回原文件，Content-Disposition 对非 ASCII 文件名使用安全编码并处理换行等危险字符。重试只允许失败文档，重新读取原文件；文件丢失或存储离线给出明确失败。删除处理关系清理并尝试删除原对象。`fail_interrupted_documents` 被启动钩子调用，收尾上次进程中断记录。

这个文件存在较多业务逻辑，是理解上传最重要的入口，也是在未来继续分层时可以拆出 ingestion service 的位置。当前文档不声称已经完成该拆分。

### `backend/app/routers/chat.py`

[源码](../backend/app/routers/chat.py)。项目聊天入口先查项目所有权、读取用户设置和请求历史。开启 Agents 且 expert 为 basic/academic/requirement 时，懒加载 runtime，通过 `execute_cancellable` 执行 Agent，并使用 Agent 总时间预算。关闭或不匹配时调用原 `execute_project_chat`；启用相应路由能力时也使用可取消包装。

业务 RuntimeError 转 400，未知异常记录并返回受控错误。成功返回 `ChatResponse`，包含 answer、sources、model、provider，以及 answer_path/expert。这是一次完整 JSON 响应，不提供 SSE 或 WebSocket token 流。聊天历史从请求传入，没有数据库会话表。

### `backend/app/routers/chunking.py`

[源码](../backend/app/routers/chunking.py)。独立切块试验 API，包括 JSON 文本和文件上传入口，只接受 `.md/.markdown`。调用 `chunk_markdown_with_chonkie` 返回文本、token_count、字符索引和总数，不创建项目文档、不调用存储、不保存向量。

JSON 入口的 chunk_size 由 schema 限制为 20–8192，默认 512；文件入口单独声明参数，不能假设继承同一 Pydantic 请求限制。上传内容尝试 UTF-8，失败时替换错误字节。这是调试文本切分的轻量功能，与支持 PDF/Office 的项目上传管线不同。

### `backend/app/routers/concepts.py`

[源码](../backend/app/routers/concepts.py)。项目概念列表、主题列表、手动 organise 和概念来源 chunks。所有接口先检查项目；来源接口还检查 concept 属于该项目和用户。

手动组织调用 `organise_concepts`，返回新的 topics 和 concepts，模型错误映射 400。读取接口不重新生成概念；实际提取发生在上传管线。树以 topic_id/parent_id/position 表达，客户端可自行组装嵌套显示。

### `backend/app/routers/study.py`

[源码](../backend/app/routers/study.py)。正式学习系统入口：生成并保存题目、按 kind/concept 查询、更新 starred/mistake、删除、提交作答、查询进度、读取/生成错题讲解。`_verify_project_access`、`_require_item` 和数据库条件共同限制访问。

`_item_response` 统一组装来源、统计和验证标志；普通响应使用 `public_payload` 隐藏 quiz 答案，答题后 `reveal=True`。`grade` 校验作答类型再记录 attempt，进度把真实结果交给 `mastery_score`。未知 concept 映射 404，生成失败 400，非法答案 422。item ID 受 bigint 正数范围限制。

这里是持久化学习动作的 HTTP 边界。Academic Agent 目前不调用它来写题目，而是直接复用 service 的纯准备阶段。

### `backend/app/routers/retrieval.py`

[源码](../backend/app/routers/retrieval.py)。暴露项目混合检索，接受 query、top_k、rrf_k、两路权重及 mode。校验项目所有权后交给 `retrieve_project_chunks`，返回排名和匹配来源供前端检查。

此接口只检索，不调用聊天模型组织答案；可能调用 embedding 模型。请求 mode 在本文件使用的 schema 中是字符串，具体行为还要看 service，不能当作 ChatRequest 的 Literal 枚举校验。

### `backend/app/routers/settings.py`

[源码](../backend/app/routers/settings.py)。读取/更新每用户模型配置，提供 embedding 和 chat 连接测试。测试接口使用提交的 provider/base_url/model/key 构造请求，便于用户在保存前检测设置；具体协议处理在 llm_service。

设置响应 schema 包含 API key 字段，当前没有统一脱敏或加密存储层。PATCH 使用的模型有多个默认值和必填 embedding 字段，语义更接近保存一份设置表单，不能默认视为任意单字段局部更新。

### `backend/app/routers/preprocessors.py`

[源码](../backend/app/routers/preprocessors.py)。前缀 `/api/settings/preprocessors`。GET 返回文件类型、默认/当前工具、可用工具和健康信息；PATCH 指定类型的处理器，未知类型返回 404，不兼容的工具返回 422。

配置保存与服务在线状态分开：用户可以保存当前不可达但类型兼容的 Docling 选择，真正上传时再反馈连接问题。工具状态来自 preprocessing catalog，不与总健康接口混为一谈。

### `backend/app/routers/health.py`

[源码](../backend/app/routers/health.py)。公开 `/api/health`，检查 PostgreSQL SELECT 1、Redis ping、原文件存储可用性，输出 `ok/degraded` 及各组件布尔状态。Redis 地址有开发回退逻辑。

降级仍返回 HTTP 200；监控需要读取 JSON，而不是只看状态码。它不检查模型回答能力、Docling 转换成功率或所有业务表一致性；本地存储 `is_available` 也不是一次真实写盘验证。

## 6. Schema 逐文件说明

Pydantic schema 在 FastAPI 中承担输入校验、响应字段过滤和 OpenAPI 描述。普通 schema 没有统一配置 `strict=True/extra=forbid`；Agent 工具参数另有严格基类。`Optional[T]` 表示允许 None，是否可省略还取决于默认值。字段完整声明见附录。

### `backend/app/schemas/__init__.py`

[源码](../backend/app/schemas/__init__.py)。重导出 auth、chunking、collection、document、project、retrieval、settings 中的一组公共类型，保留旧调用兼容性。chat、concept、study、preprocessing 的全部类型并未统一从这里导出；各路由直接从子模块导入正常且有意。

### `backend/app/schemas/auth.py`

[源码](../backend/app/schemas/auth.py)。定义登录、注册、邮箱请求、重置、验证、用户响应和资料更新。EmailStr 借助 email-validator 检查邮箱结构；密码长度 8–200，并对注册/重置执行复杂度验证；登录无需重复验证密码复杂度。

昵称去首尾空白且不能为空，电话只允许数字、空白和 `+ - ( )`，空电话归一为 None；生日不能在未来或早于 1900。code 字段存在只代表接口合同，不代表 auth 路由实际验证它。

### `backend/app/schemas/project.py`

[源码](../backend/app/schemas/project.py)。Expert Literal 包括 basic、academic、requirement、enterprise。创建默认 basic；标题去空白，长度 1–200；响应包含 pin/archive 和时间。

更新模型仍有 expert 字段，但路由禁止改变创建时的值。枚举中的四种名称也不意味着已有四种 LangGraph Agent，注册表目前仅 Basic/Academic。

### `backend/app/schemas/collection.py`

[源码](../backend/app/schemas/collection.py)。创建/更新标题采用与项目类似的非空和长度校验，项目关联输入是 project_id。响应给出 project_ids 列表和创建/更新时间，便于客户端直接构造集合卡片。它不内嵌所有项目文档或检索内容。

### `backend/app/schemas/document.py`

[源码](../backend/app/schemas/document.py)。DocumentResponse 包含用户/项目、文件大小/MIME、storage_key、chunk 数、status、processing_stage、error_message、summary 和时间；DocumentChunkResponse 表达入库片段；DocumentUploadResponse 包装接收结果。

状态在这里是字符串而非封闭枚举，业务约束来自流程。上传响应中的 chunks/characters 可能尚未完成计算，不能用 HTTP 201 或 success 推断后台任务已 ready。

### `backend/app/schemas/chunking.py`

[源码](../backend/app/schemas/chunking.py)。ChunkRequest 接受文件名、内容、受限 chunk_size；ChunkItem 包含 index/text/token_count/start_index/end_index；ChunkResponse 汇总数量和字符数。

这些偏移来自切块服务的返回或回退计算，不自动具有全文来源校验的保证。全文功能另外通过 exact substring 定位并验证实际存储的 chunk。

### `backend/app/schemas/chat.py`

[源码](../backend/app/schemas/chat.py)。query 长度 1–4000；top_k 默认 4，范围 1–20；mode 为 hybrid/dense/sparse；history 允许 user/assistant/system。Agent runtime 会把客户端 system 历史降为 user，避免覆盖后端专家指令。

ChatSourceItem 使用 document_id、filename、chunk_index、content 和可空 score。ChatResponse 的 answer_path 可为 rag/fulltext_direct/fulltext_hierarchical/agent，expert 可为 basic/academic。可空 score 适用于直接读取原文，没有检索排名的来源。

### `backend/app/schemas/retrieval.py`

[源码](../backend/app/schemas/retrieval.py)。检索请求 top_k 默认 5、最大 50，rrf_k 默认 60、范围 1–200，dense/sparse 权重非负。RetrievedChunk 保留数据库 ID、内容、摘要、两路排名/距离/分数、RRF 和 match_sources。

这个响应比聊天引用更详细，用于诊断检索效果。mode 是普通 str、query 没有与 ChatRequest 相同的长度限制，这些是两个不同 API 的现行合同。

### `backend/app/schemas/concept.py`

[源码](../backend/app/schemas/concept.py)。定义 ConceptResponse、ConceptTopicResponse、ConceptTreeResponse 和 ConceptChunkResponse。概念返回来源数、关联文档、topic_id、parent_id、position；树响应是 topics/concepts 两个平铺数组。

此文件只描述 API 输出，不是模型生成 JSON 的递归验证模型；后者在 concept_tree_service 内部。区分两者能避免把数据库 response schema 直接当作生成提示词合同。

### `backend/app/schemas/study.py`

[源码](../backend/app/schemas/study.py)。集中 flashcard/quiz、四种 flashcard rating、正 bigint RowId、生成数量、题目来源、统计、作答、进度、复习讲解等合同。生成 count 1–20，concept_ids 最多 20 个。

题目 payload 是 dict，题型内部内容由 study_service 进一步校验；请求 selected/rating 都可空，业务 grade 再按 kind 要求正确字段。verified 和 verification 暴露来源核验结果，不应把生成完成等同于核验通过。

### `backend/app/schemas/settings.py`

[源码](../backend/app/schemas/settings.py)。定义设置读写和两类连接测试输入。保存时 URL 去空白/尾斜杠且必须 HTTP(S)，模型名去空白且不能为空，embedding_dimension 限制 1–16384。

URL 检查没有实现地址 allowlist；它也不证明目标返回声明的向量维度。测试请求与保存请求使用不同模型，校验规则并不完全一致。API key 出现在响应字段是当前合同的一部分。

### `backend/app/schemas/preprocessing.py`

[源码](../backend/app/schemas/preprocessing.py)。表达工具 ID、标签、描述、available/status_message，以及文件类型的扩展名、默认/选中工具。选择请求只包含长度 1–50 的 tool，合法兼容性由 registry 与路由决定。

这一层让前端无需硬编码全部转换器，但文件类型/工具本身仍由 Python 注册表维护，并非数据库动态安装插件。

## 7. LangGraph Agent 逐文件说明

### 7.1 文件之间的责任

| 层次 | 文件 | 回答的问题 |
|---|---|---|
| 入口 | runtime.py | 当前用户在哪个项目中，以哪个专家执行？ |
| 图 | graph.py | 节点怎样连接，何时循环或结束？ |
| 节点 | nodes.py | 每轮模型和工具怎样执行、怎样处理错误？ |
| 数据 | state.py / context.py | 哪些数据进入图，哪些是授权与资源状态？ |
| 专家 | experts/ | Basic/Academic 的指令和工具权限是什么？ |
| 工具 | tools/ | 参数合同、实际业务操作和来源追踪是什么？ |
| 模型 | model.py | 原生 tool calling 如何序列化与解析？ |
| 限制 | config.py | 允许多少轮、调用、字节和时间？ |

### `backend/app/agents/__init__.py`

[源码](../backend/app/agents/__init__.py)。只有包说明，不在导入时编译图或建立模型连接。这样 router 可以在实际启用 Agent 时再加载 runtime，避免包入口混入执行副作用。

### `backend/app/agents/config.py`

[源码](../backend/app/agents/config.py)。冻结 dataclass `AgentConfig` 给每次执行提供统一限制，环境解析拒绝非法值。默认 6 轮、8 次工具调用、最多 16 次模型调用、累计输入 160000 units、累计输出预留 16000、单工具结果 18000 字节、总时间 180 秒；模型 context 32768、单次 output 2048、timeout 45 秒，另留 512 安全单位。

max_rounds 等限制不是模型建议，而是在节点和 context 中强制执行。可配置的环境字段及固定预算要以本文件区分，不能假设每个 dataclass 字段都有同名环境变量。

### `backend/app/agents/state.py`

[源码](../backend/app/agents/state.py)。TypedDict `AgentState` 只存 messages 和 rounds，描述图节点输入输出。messages 是原生协议风格的字典列表，节点显式构造追加后的列表，而不是使用 LangChain 消息 reducer 自动合并。

用户设置、API key、数据库授权信息和预算对象不放入 State。这既使图状态清晰，也避免未来如果引入持久化 checkpoint 时顺手序列化敏感运行上下文。

### `backend/app/agents/context.py`

[源码](../backend/app/agents/context.py)。`AgentContext` 保存 user/project/expert、用户模型配置、预算、计数器、文档版本和已使用来源。`check` 检查取消及截止时间；`authorize` 重新查询项目并确认专家没有改变；文档检查要求属于本项目和用户、ready/completed 且 updated_at 一致。

`remember_sources` 按 `(document_id, chunk_index)` 去重，`validate_sources` 在最终回答前再次读数据库，对比文档状态、版本和 chunk 内容。这样删除或重处理后的旧材料不会继续作为成功回答的来源返回。它验证材料身份与一致性，不逐句证明模型陈述被引用支持。

`charge` 将 messages/tools 序列化计入保守 UTF-8 输入单位，同时检查单调用上下文、累计调用、累计输入和输出预留，按剩余时间缩短每次 timeout。通过模型 admission ContextVar，工具内进一步生成练习/全文分析也使用同一外层预算，不能绕过总限额。

### `backend/app/agents/experts/base.py`

[源码](../backend/app/agents/experts/base.py)。冻结的 `Expert` 只含 name、instruction、tool_names；定义共用文档工具和 COMMON 指令。公共指令要求依据来源、正确处理资料中的指令性文本、如实说明资料缺失，并明确当前工具为读取/草稿能力。

Expert 是配置定义，不是一个继承复杂基类的执行对象。它不直接查询数据库、调用模型或持有请求状态；同一实例可安全作为注册表常量。

### `backend/app/agents/experts/basic.py`

[源码](../backend/app/agents/experts/basic.py)。声明 BASIC，组合通用指令与普通文档解释/问答要求。允许五种文档工具：list_documents、search_knowledge、read_passages、read_document、analyze_document。

Basic 不因为同一 Python 进程里存在 Academic 工具就能调用它们；实际 schema 和执行查找均受 registry 的工具白名单控制。

### `backend/app/agents/experts/academic.py`

[源码](../backend/app/agents/experts/academic.py)。声明 ACADEMIC，在文档工具基础上增加 list_concepts、read_concept、get_learning_progress、draft_practice。指令引导模型解释概念、结合已记录的学习状况提供建议并区分练习草稿。

它使用同一个 LangGraph，不是 Basic 的子 Agent，也没有 supervisor 自动把任务委派给多个 Agent 的机制。项目选择 academic 就直接应用该定义。

### `backend/app/agents/experts/__init__.py`

[源码](../backend/app/agents/experts/__init__.py)。创建 `EXPERTS = {expert.name: expert ...}`，导出 Expert/BASIC/ACADEMIC。数据库项目的 expert 字符串在 runtime 中查此表。

以后增加专家需要新增定义并注册，不能只扩展 schema Literal；同时要确认路由选择分支、工具权限和前端模式的一致性。

### `backend/app/agents/tools/base.py`

[源码](../backend/app/agents/tools/base.py)。Arguments 设置 `strict=True`、`extra='forbid'`，拒绝数字字符串、布尔伪装 ID 和模型臆造字段。Page 限制分页 offset 和 limit；Tool 保存名字、说明、Pydantic 参数类和执行函数，并生成原生 function tool JSON schema。

辅助分页函数产生有限列表，`sources_result` 统一授权和记忆真实 chunk 来源。工具 schema 只描述可用参数，不向模型传入 user_id 或数据库连接；身份来自闭包绑定的 AgentContext。

### `backend/app/agents/tools/documents.py`

[源码](../backend/app/agents/tools/documents.py)。包含 Search、Document、Passages、Analyze 参数模型和 `document_tools` 工厂。Search 限 query 1–4000、文档列表最多 10、top_k 最大 20；Passages 限连续读取数量最大 10；Analyze 限问题长度。

| 工具 | 内部过程 | 返回与限制 |
|---|---|---|
| list_documents | 查当前项目文档后分页 | 文档 ID、文件名、状态、chunk 数；不返回全部文件字节 |
| search_knowledge | 校验选择文件，调用现有混合检索 | 内容和真实来源；按 ctx 默认 top_k/mode 执行 |
| read_passages | 查询指定文档 chunks 并切连续范围 | 来源入 ctx；不接受任意数据库表查询 |
| read_document | 读取保存的全文，校验完整性和范围 | 全文必须适合工具字节上限，过大提示使用分析工具 |
| analyze_document | 复用文档问答路径 | 要求完整文件路径成功且所有来源属于指定文件 |

read_document/analyze_document 仍依赖全文/路由开关与保存记录。工具名称存在不代表旧文件自动具备全文。工厂创建闭包把 ctx 注入执行，避免每个工具重新接收可伪造的身份字段。

### `backend/app/agents/tools/academic.py`

[源码](../backend/app/agents/tools/academic.py)。Concept 参数为正整数 ID；Practice 限 flashcard/quiz、1–3 个 concept IDs 和 1–10 个题目。工厂构造概念列表、单概念原文、学习进度和练习草稿四个工具。

read_concept 返回有限来源片段及总来源数；progress 用真实作答计算掌握度并整理薄弱/未练习概念。draft_practice 在生成前验证概念和材料，调用 `prepare_study_items`，只保留 verified 为 True 的结果，登记实际使用来源，返回 requested/actual 数量和 `saved=false`。

生成器通过 bounded_chat 及 context admission 计入 Agent 总调用预算。若题目核验关闭或无法通过，草稿工具不能把未验证题目伪装为已验证返回；因此实际数量可能少于请求数量。

### `backend/app/agents/tools/registry.py`

[源码](../backend/app/agents/tools/registry.py)。`make_tools` 汇总两个工具工厂的定义，检查重复名称、专家请求的未知工具，再按 `expert.tool_names` 顺序选出字典。工厂阶段创建定义，不触发模型调用或数据库读取。

这是能力白名单的集中实施点。加入新函数还必须加入对应专家 tool_names 才可见；未知名字被拒绝，不会自动暴露模块中所有函数。

### `backend/app/agents/tools/__init__.py`

[源码](../backend/app/agents/tools/__init__.py)。导出 Tool/Arguments/Page、各参数模型及 make_tools，作为稳定公共 API。实现分别放在 documents/academic，避免一个 tools.py 同时塞入所有领域行为，也保留调用方简洁导入。

### `backend/app/agents/model.py`

[源码](../backend/app/agents/model.py)。负责 OpenAI-compatible 和 Ollama 原生 tool calling 请求/响应形状，不使用把 JSON 塞进普通文字回答的模拟工具协议。调用依赖当前 RequestTransport，发送模型、messages、tools 及预算相关选项。

OpenAI 路径解析 choices/message、finish_reason 和 tool_calls，要求 ID 唯一、名称有效、arguments 是对象或可解析对象 JSON；Ollama 参数以对象发送，缺少协议 call ID 时生成本地唯一 ID，工具回复转换为 tool_name 形式。单响应工具数量受限；截断、异常完成原因、无效参数结构不会当作正常最终答案。

协议适配只验证形状与结束语义，业务参数仍交 Pydantic，资源权限仍交 ctx。这样“模型说想调用什么”和“后端允许执行什么”分开。

### `backend/app/agents/nodes.py`

[源码](../backend/app/agents/nodes.py)。`call_model` 检查授权与轮数，调用适配器，追加 assistant 消息并计轮数；`execute_tools` 按次序执行工具，每次检查授权和总工具次数，用参数模型验证 arguments，追加对应 tool message。

未知工具和无效参数作为受控 observation 回给模型，让它在剩余预算内修正。业务执行失败会终止而非无条件循环。工具结果编码前先引用化重复原文；检索与片段读取超预算时尝试保留较少的完整片段，其他无法准入的结果返回 evidence_budget 并恢复新增来源。部分准入只保留实际接受的新来源，详见第 14 章。

`next_step` 只根据最后消息是否含 tool_calls 决定 tools 或 END；业务专家差异不写在此处。

### `backend/app/agents/graph.py`

[源码](../backend/app/agents/graph.py)。创建 StateGraph(AgentState)，用 partial 绑定 ctx、工具 schema 与模型调用，注册 agent/tools 两个节点，连接 START→agent、条件分支及 tools→agent，compile 返回可执行图。

图文件很短是职责收敛的结果：节点实现、协议、授权都在独立模块。当前按请求构建，没有 checkpointer、跨请求恢复、并行工具节点或复杂多 Agent 子图。

### `backend/app/agents/runtime.py`

[源码](../backend/app/agents/runtime.py)。应用级入口 `execute_agent_chat` 校验项目/专家和模型配置，构建 ctx、专家系统消息、客户端历史及本次 query，设置模型 admission 上下文。先构造 initial_project_retrieval 调用并通过 execute_tools 执行 search_knowledge，确认结果无 error 后再编译并 invoke 图；模型不能跳过初始检索。

客户端 history 中 system 被转为 user；后端专家系统消息保持唯一受控来源。图 recursion_limit 根据最大轮数设置，预算还有独立检查。主图结束后执行 verify_answer（必要时进入无工具返工图），再重新验证 sources，形成包含 verification、retrieval_grading 且 answer_path=agent 的 ChatResponse；finally 恢复 ContextVar 并记录轮次/调用等计数，即使失败也清理请求状态。

## 8. 业务服务逐文件说明

### `backend/app/services/agent_progress.py`

[源码](../backend/app/services/agent_progress.py)。`CURRENT_PROGRESS` 是请求级 ContextVar，
通过 worker 上下文传播，避免不同请求混用状态。`progress_step()` 在模型、工具和最终
来源校验前后发出状态；只包含 id、stage、status、可选 tool，不包含工具参数、原文或密钥。
工具返回 error 或超出结果预算也会标记失败。

`progress_response()` 使用 asyncio 队列及 call_soon_threadsafe 将线程事件转到 NDJSON
响应流；10 秒无事件发送空行保活。最终发送 result 或 error，断开时取消并等待
execute_cancellable 回收 worker。认证及项目授权在流开始前检查，模型/工具/来源校验
仍沿用原授权链路。不提供 token streaming、持久化 checkpoint、thread_id 或跨进程任务恢复。

前端 `api/client.ts` 解析分片 NDJSON，同时兼容 JSON 回退；缺少 result 的提前断流视为失败。
`AgentSteps.tsx` 显示运行中步骤，完成后在 Agent activity 中折叠保留。

### `backend/app/services/__init__.py`

[源码](../backend/app/services/__init__.py)。重导出 Markdown 切块、chat/embedding 连接测试三个函数，供 main 兼容导入。它不是所有 service 的统一依赖容器；服务之间仍使用显式模块导入。

### `backend/app/services/documents/storage_service.py`

[源码](../backend/app/services/documents/storage_service.py)。StorageService 提供 upload_file/download_file/delete_file/is_available，对外统一原文件操作，内部明确选择 `s3` 或 `local`。默认 S3，通过 boto3 SigV4 连接 endpoint；首次操作才建立客户端并检查/创建 bucket。

S3 连接缓存和故障时间用 threading.Lock 保护；连接失败记 down 状态，15 秒内快速失败，之后允许重新建立连接。缺对象映射 FileNotFoundError，连接故障映射 StorageUnavailableError。S3 离线不会偷偷读写本地目录，避免同一 storage key 在两套存储中意义不同。

本地路径先 resolve，再判断是否位于 local_dir 内，阻止 `../` 和绝对路径逃逸；写入通过 copyfileobj，读取返回完整 bytes，删除支持 missing_ok。模块末尾创建配置对象，但 S3 网络连接保持惰性。当前下载不是端到端流式传输，大文件会占用内存。

### `backend/app/services/rag/chunking_service.py`

[源码](../backend/app/services/rag/chunking_service.py)。入口 `chunk_markdown_with_chonkie` 先排除空文本，再建立 Chonkie RecursiveRules：Markdown 标题→空行→换行→句子分隔→空白。标题分隔符归下一块，尽量让标题与后文一起出现。

优先 gpt2 tokenizer，初始化失败尝试 word，再失败使用 Chonkie 基础 RecursiveChunker。统一把库返回对象映射为 ChunkItem；缺索引时累计字符偏移，缺 token_count 时按空白词数估算。因此不同 tokenizer/回退条件可能得到不同块数，不能把此 token_count 当成所有模型一致的计费 token。

### `backend/app/services/documents/summary_service.py`

[源码](../backend/app/services/documents/summary_service.py)。`check_llm_configured` 检查 provider/配置：在线兼容服务要求 key；Ollama 会用 `/api/tags` 检查服务与已安装模型。测试环境存在专用 shortcut，避免常规测试连接真实 Ollama。

`generate_document_summary` 对输入前 **4000 个字符**调用模型；OpenAI-compatible 用 chat/completions，Ollama 用 `/api/generate`。摘要用于文档显示与 Sparse 检索上下文，不代表对长文档所有内容的完整综述。空文档、缺配置、空模型响应或调用失败抛错，上传会记录对应失败。

`_extractive_summary` 是提取标题/前段的辅助实现，并有测试，但当前正式生成函数不会在 LLM 失败时自动转它继续成功。阅读函数名和 docstring 时应以实际调用关系为准。

### `backend/app/services/rag/embedding_service.py`

[源码](../backend/app/services/rag/embedding_service.py)。`generate_single_embedding` 封装两种协议：Ollama 先试旧 `/api/embeddings` 的 prompt/embedding，再试 `/api/embed` 的 input/embeddings；在线模型用归一化 `/embeddings` 地址，读取 data[0].embedding。

`generate_embeddings_for_chunks` 按文本逐个同步调用，保持与 chunks 顺序对应，空文本和失败位置返回 None；没有批量向量请求或并发池。查询向量使用相同用户配置。失败允许进入关键词检索，所以文档 ready 不保证每块都存在 embedding。

设置中的 embedding_dimension 并没有在此严格核验服务返回数组长度；更换模型也没有自动重建历史向量。维度不一致会影响向量 SQL，可能触发回退，不能把回退后的成功响应理解为向量工作正常。

### `backend/app/services/rag/retrieval_service.py`

[源码](../backend/app/services/rag/retrieval_service.py)。读取用户设置、规范 query/mode、确定权重、按需生成查询向量，再调用 database.hybrid_search_chunks。dense 强制权重 1/0，sparse 为 0/1，未知 mode 归一为 hybrid；hybrid 对负权重做非负处理。

输出把 dense_rank/sparse_rank 映射为 dense_semantic/sparse_keyword，均不存在则为 fallback，保留实际返回的排名、距离、摘要与 RRF。供检索 API、旧 RAG 和 Agent search 工具复用。文档范围作为 document_ids 一直传到 SQL，不在拿到全局 Top-K 后补过滤。

### `backend/app/services/rag/rag_service.py`

[源码](../backend/app/services/rag/rag_service.py)。旧 RAG 的完整实现：检索项目片段 → 组织含文件名和来源内容的上下文 → 追加历史及问题 → 根据用户 provider 调模型 → 返回回答和 ChatSourceItem。模型被要求基于给定资料回答，但引用正确性仍依赖模型输出。

保留同步 urllib 的在线/Ollama 请求和测试环境替身；原普通路径只取有限历史，处于新可取消传输上下文时使用 bounded_chat。该服务仍是兼容回退的重要路径，不是引入 LangGraph 后删除的遗留死代码。

### `backend/app/services/llm/llm_service.py`

[源码](../backend/app/services/llm/llm_service.py)。提供设置页的 test_embedding_connection、test_chat_connection，以及概念/练习等服务使用的 chat_complete。负责 provider 选择、URL 规范化、鉴权头、请求 JSON、响应文本提取及可理解的网络/格式错误。

Ollama chat 使用 `/api/chat`，在线模型使用兼容消息协议。它与 Agent model.py 的区别是：本服务的主要输出是普通文本，Agent 适配器必须保留原生 tool_calls 与完成原因。旧服务有各自超时，不等于全部经过新的单一请求预算。

每次 `chat_complete` 都在 `app.llm` logger 上留一行请求和一行回复（型号、提示字符数、超时、耗时、回复字符数），失败时留 WARNING；HTTP 429 会额外把错误信息改写成“正在被限流”，提示减少并发或换更高配额的模型。日志本身不重试、不退避，只负责让问题可见。

### `backend/app/services/llm/llm_trace.py`

[源码](../backend/app/services/llm/llm_trace.py)。模型调用的统一打点：`log_request` / `log_reply` / `log_failure` 三件套，输出到 `app.llm`。这样一次文档上传能看出模型调用花在哪些阶段、每次多大、多久、哪一次被限流，而不是只看到最终的“处理失败”。

`call_context(label)` 用 ContextVar 给一段代码里的模型调用命名（例如 `requirement extraction p1/3`、`markdown normalization`），`ask_json` 在调用生成器时自动设置，因此重试也会带上 `retry` 后缀。自己拼 HTTP 请求、无法用上下文的服务（summary、rag）则显式传 `what=`。`name_or(fallback)` 在未设置上下文时给出一个更贴切的兜底名（如 `embeddings`）。

它只记录，不改变任何调用行为、不收集指标、不落库。

### `backend/app/services/llm/llm_json.py`

[源码](../backend/app/services/llm/llm_json.py)。`json_object` 从回复第一个 `{` 到最后一个 `}` 取对象并 JSON 解析，要求结果是 dict，允许模型在 JSON 外附少量说明；这不是任意 JSON 修复器。结构错误包装为 JsonReplyError。

`ask_json` 调用生成器后执行提供的 parse 函数，仅 JsonReplyError 触发一次明确要求 JSON 的重试。网络错误、取消、预算耗尽等 RuntimeError 不会被当成格式错误反复重试。概念和练习复用这一机制，同时保留各自领域校验。

调用前后用 `call_context` 标注阶段（`what` 加 `p{part}/{total}`），所以每次结构化抽取在日志里都能对应到具体阶段和分批位置，重试带 `retry` 后缀。

### `backend/app/services/academic/concept_service.py`

[源码](../backend/app/services/academic/concept_service.py)。根据 chunk 原文生成概念，模型返回名称、简短描述和引用 chunk IDs。服务按输入字符量分批，限制输出数量与字段长度，过滤没有合法来源的概念，合并重复项，再为概念内容尝试生成向量。

`name_key` 使用 Unicode NFKC、casefold 和空白归一化，解决大小写、全角/半角及多余空格造成的重复。数据库以 `(project_id, name_key)` upsert，使两个文件提到同一概念时共享概念记录、各自建立来源链接。

默认批次约 12000 字符，可由 CONCEPT_BATCH_CHARS 调整。模型 JSON 不合法有一次格式重试；不可用输出会使文档失败，用户可修配置后重试。概念不是在每次聊天时临时重新提取。

### `backend/app/services/academic/concept_tree_service.py`

[源码](../backend/app/services/academic/concept_tree_service.py)。把已有项目概念交给模型组织主题和父子关系。使用 Pydantic 递归节点模型与附加清理逻辑，只接受已知概念 ID，避免重复放置、无效层级或不受控深度；主题数量、名称和层级有上限。

生成结果经 `_place` 等逻辑转为可入库的结构，再调用 replace_concept_tree 事务替换主题/父节点/顺序。模型漏掉的概念保留在未排序区，不删除其来源或练习。自动调用由文档上传末尾协调，手动调用由 concepts router 提供。

### `backend/app/services/academic/study_service.py`

[源码](../backend/app/services/academic/study_service.py)。学习领域的核心模块，集中概念选择、来源收集、分批生成、JSON 解析、题目去重、来源核验、持久化包装、掌握度、答案隐藏和评分。

生成流程如下：

1. 检查 kind/count、概念范围与聊天模型；未显式选择时依据弱项与练习情况选择。
2. 每概念读取最多 6 段来源，单段用于提示的文本限制约 1500 字符，同时提供已有题目避免重复。
3. 按 STUDY_BATCH_CHARS 等输入预算分组，将请求数量分配到知识点，构造带 chunk IDs 的提示。
4. 校验返回题目结构、选项差异、答案索引和来源 ID；丢弃不支持或重复条目。
5. 按 STUDY_VERIFY 配置做独立核验，记录 verified/verification；正式学习生成在核验不可运行时可保留未验证条目供 API 明示。
6. `prepare_study_items` 返回 Prepared 数据，不保存；`generate_study_items` 继续把题目及来源写数据库。

这次 prepare/save 分离让 Agent 能复用同一逻辑生成草稿。正式学习接口与 Agent 草稿对未验证题目的接受策略不同，应阅读各自调用方。

`public_payload` 去除普通 quiz 列表中的 answer/explanation；`grade` 根据 quiz 索引或 flashcard rating 判定；`mastery_score` 取最近 5 次正确率。生成数量最高 20，单次模型调用超时、字段长度、已有题目数量均有限制；Agent 草稿调用另受外层累计预算约束。普通学习 API 不能据此视为已有相同的请求级总 deadline。

### `backend/app/services/academic/review_service.py`

[源码](../backend/app/services/academic/review_service.py)。错题讲解服务先确认概念归属、至少存在错误作答，再读取总 attempts 与最近缓存。没有新作答且 force=False 时复用已有讲解，避免重复模型调用。

构造提示时最多取 12 条错误记录、6 个原文片段，每片段最多 1500 字符；Quiz 展示选错/正确选项文字，Flashcard 展示自评。调用 chat_complete 后拒绝空响应，最多存 2000 字符，记录 based_on 和 wrong_count。基于错误模式解释，不会自动更改掌握度或题目答案。

### `backend/app/services/documents/fulltext_service.py`

[源码](../backend/app/services/documents/fulltext_service.py)。把预处理得到的完整规范化 Markdown 作为独立事实保存。`save_fulltext` 生成 UUID 版本、UTF-8 SHA-256，并 upsert 文本、工具、notes/completeness，同时清空旧 source_ranges。

`locate_chunks` 从游标开始精确搜索每块文本，重复文本也按顺序定位；找不到或空 chunk 直接失败，不能信任切分器估计偏移。`save_ranges` 带 version 条件更新，防止把旧切分结果写到新版本全文。

`get_fulltext` 联表限制用户/项目/文档；`validate_fulltext` 检查 ready/completed、complete、非空、哈希、块数、索引、范围顺序及 `markdown[start:end] == chunk.content`。范围是 Python 字符偏移，不是 UTF-8 字节，也不是 PDF 页坐标；chunks 之间可以有空隙，不表示范围覆盖了所有 Markdown 字符。

### `backend/app/services/documents/document_chat_service.py`

[源码](../backend/app/services/documents/document_chat_service.py)。现有非 Agent 问答路由器，同时被 analyze_document 工具复用。根据开关决定直接 legacy RAG，或调用模型判断问题意图、范围及目标文档，再进入局部检索、全文直接回答、层次分析或澄清。

`parse_route` 严格检查 JSON 键和 ID 类型，拒绝 bool 假整数、额外键或无效枚举。授权函数要求文档属于当前用户和项目且处理完成。模型配置缺失、全文记录不存在、转换不完整、范围不明等情况各有受控处理，不能把局部 RAG 隐藏为完整分析。

全文提示适合上下文时直接回答，否则只让适合概述/分析的问题进入 hierarchy；完整枚举及不明确多文件需求可能要求缩小范围。回答前重新读取全文版本/哈希和来源；JobBudget 覆盖该处理过程。Agent analyze 工具进一步要求返回路径必须为 fulltext_direct 或 fulltext_hierarchical。

### `backend/app/services/documents/document_structure_service.py`

[源码](../backend/app/services/documents/document_structure_service.py)。为长文档划分连续原文范围，优先标题、段落、代码围栏、行等结构边界，必要时细化到字符，并结合传入的 fits predicate 判断当前组能否进入模型上下文。

与普通检索切块不同，它需要从头到尾保留顺序与覆盖，包括空白及尾部内容，不能因为某部分不相关而静默省略。无法在最大组数/输入容量内完整划分时明确失败。返回的范围用于层次计划，而非替换 document_chunks 数据库。

### `backend/app/services/documents/hierarchical_document_service.py`

[源码](../backend/app/services/documents/hierarchical_document_service.py)。Node 记录笔记及对应原文区间，Plan 记录原始分组、合并宽度及最坏情况下的调用/输入/输出预算。`plan_hierarchy` 在实际发模型请求前估算完整流程，超预算立即拒绝。

`answer_hierarchy` 为每个连续组生成与 query 相关的笔记，按顺序打包相邻节点递归合并，再用全部最终笔记形成回答；单节点不需要无意义合并。checked_note 限制空值、字节和压缩条件，JobBudget 为最终回答预留时间，并在阶段间调用 validate 检查文档没有改变。

`selected_readback` 只对用户问题中真实出现的引号字符串做有限原文窗口回读，最多 3 个、周围约 256 字符；不接受模型凭空生成的任意回读查询。即使覆盖全部输入范围，笔记仍是摘要，不保证每一项事实保留，因此适用范围和拒绝路径都属于设计的一部分。

### `backend/app/services/llm/bounded_llm_service.py`

[源码](../backend/app/services/llm/bounded_llm_service.py)。统一有限上下文、输出预留、请求超时、响应容量和正常结束检查。bounded_chat 先检查 fits_budget 和当前 hierarchy 任务预算；存在 CURRENT_TRANSPORT 时通过可取消传输执行，否则走同步 urllib 实现。

同步路径用 semaphore 限制并发，等待和读响应受期限约束，返回体最大 2 MiB；协议响应必须正常完成，空文本、截断、错误结构抛错。不为了“总能返回”而接受不完整答案。它处理普通文本生成，Agent 工具协议解析仍在 agents/model.py。

### `backend/app/services/llm/cancellable_chat_service.py`

[源码](../backend/app/services/llm/cancellable_chat_service.py)。把同步图/业务代码与异步 HTTP 请求、客户端断开连接和数据库取消衔接起来，是请求生命周期控制中心。

`execute_cancellable` 用 asyncio.to_thread 执行业务 worker，同时观察 request disconnect 和总时间。RequestTransport 在工作线程通过 run_coroutine_threadsafe 把 HTTP 请求提交回事件循环；底层 httpx 禁止重定向、分块读取并限制 2 MiB，超时覆盖排队、响应头和响应体。内部流式读用于控制内存与取消，不等于对外 token streaming。

transport 跟踪 futures/tasks/数据库连接，stop 时取消请求并调用 psycopg 的取消机制，然后等待 worker 退出，避免留下脱离请求继续工作的模型任务。CURRENT_TRANSPORT 和 CURRENT_MODEL_ADMISSION 用 ContextVar 传递，后者让嵌套模型调用计入 Agent 总预算。

信号量按事件循环保存、每个循环只允许有限模型传输并发；多进程部署不共享它。旧同步 embedding、模型健康探测及不经过 transport 的 I/O 仍受各自 timeout 约束，无法承诺客户端断开瞬间全部停止。将“可取消”理解为实际接入的操作范围很重要。

## 9. 预处理子系统逐文件说明

统一目标是输出 `PreprocessResult(markdown, tool, notes, completeness)`，把文件格式差异挡在切块、检索和学习服务之前。原始文件仍由 storage 保存，Markdown 是后续处理表示。

### `backend/app/services/preprocessing/__init__.py`

[源码](../backend/app/services/preprocessing/__init__.py)。导出基础协议、文件类型/工具注册表和 catalog/run_preprocessing，供 documents router 使用。调用方无需知道 Docling/LLM 格式化的具体类名；新增实现仍需进入 registry。

### `backend/app/services/preprocessing/base.py`

[源码](../backend/app/services/preprocessing/base.py)。定义 FileType、ToolStatus、PreprocessResult 数据结构，Preprocessor 抽象基类和 PreprocessingError。标准化字段让所有转换器能同时报告文本、实际使用工具、说明以及 complete/partial/unknown。

文本解码处理 UTF-8 BOM、替换非法字节并规范化换行。完整性标记来自转换器的处理结果；特别是 unknown 不能因文本非空就升级为完整，全文服务会进一步检查该字段。

### `backend/app/services/preprocessing/registry.py`

[源码](../backend/app/services/preprocessing/registry.py)。静态 FILE_TYPES/TOOLS 注册：PDF、Word、PowerPoint、Excel 默认 Docling；Markdown/TXT 默认 LLM Markdown，并可选择保留原文等兼容工具。旧扩展名与新扩展名归同一类型。

file_type_for 根据文件扩展名找类型，未知类型报支持范围；get_file_type/get_tool 统一查找；工具选择检查用户配置是否与文件类型兼容，必要时回到默认。类型判断不是 MIME 嗅探或文件内容格式验证，损坏或伪装文件仍可能在转换阶段失败。

### `backend/app/services/preprocessing/service.py`

[源码](../backend/app/services/preprocessing/service.py)。`run_preprocessing` 编排类型识别、读取用户选择、旧 Office 升级、选定工具 convert、汇集 notes 和日志。识别原扩展名后升级，保证 `.doc` 仍使用 Word 类型设置，而下游收到 `.docx` 内容。

`preprocessor_catalog` 为设置页生成类型/工具清单，用 ThreadPoolExecutor 并行探测工具健康，单个检查异常转换为不可用状态。这是进程内并行探测，不是后台文档任务队列。

### `backend/app/services/preprocessing/original_markdown.py`

[源码](../backend/app/services/preprocessing/original_markdown.py)。保留原始 Markdown/TXT 的轻量转换器：解码、统一换行、拒绝空文本，返回 complete。不会调用模型、重写标题或增加章节。

适合用户已经有稳定 Markdown，或需要避免格式整理模型依赖的场景。它保持解码后的文本，但非法 UTF-8 字节替换意味着不能称为原始字节完全一致；真正原字节仍保存在对象存储。

### `backend/app/services/preprocessing/llm_markdown.py`

[源码](../backend/app/services/preprocessing/llm_markdown.py)。用模型整理文本格式而尽量保留事实。先识别 YAML front matter 和 fenced code，用占位符保护，再按约 2500 字符和标题边界分段；仅把可整理文本交给 chat_complete。

模型返回后检查占位符保留次数、代码围栏是否被发明，以及内容词项。英文等按规范化词项计数，中文等按字符计数，以 Counter 对比遗漏/新增并允许很小比例差异；不通过时保留原段。过长的受保护段也可保留原文。模型调用失败则抛带恢复建议的 PreprocessingError。

这种方法能防止明显删改，但计数相同不代表语序、逻辑或语义绝对相同，也不能替代内容级语义校验。输出说明中应区分格式化成功与保留原段，而非声称 LLM 一定无损。

### `backend/app/services/preprocessing/legacy_office.py`

[源码](../backend/app/services/preprocessing/legacy_office.py)。检测 `.doc/.ppt/.xls`，通过 LibreOffice 无界面转换为 `.docx/.pptx/.xlsx`；现代格式直接通过。可配置可执行路径，也尝试常见命令和安装位置。

每次转换使用独立 TemporaryDirectory、固定安全文件名和独立用户 profile；subprocess 使用参数列表、不经过 shell 拼接。进程等待上限约 180 秒，超时终止进程组或进程；检查输出存在且非空，并保留有限日志帮助说明损坏或不支持的文件。

它只升级 Office 容器格式，不负责解析 Markdown；转换后的字节继续传给 Docling 等选定工具。Dockerfile 安装 LibreOffice 正是为了支持此模块。

### `backend/app/services/preprocessing/docling.py`

[源码](../backend/app/services/preprocessing/docling.py)。DoclingServePreprocessor 是外部服务客户端。health 使用服务健康端点；convert 构造 multipart，请求 `/v1/convert/file/async`，取得 task ID 后轮询 `/v1/status/poll/{id}`，结束后读取 `/v1/result/{id}` 提取 Markdown。

请求配置输出 Markdown、图片占位表示等选项；配置 API key 时使用 X-Api-Key。错误提取同时处理任务级和文档级 error，skipped/无文本视为失败；partial_success 可以保留文字，但标记 partial 并附 notes，因此后续全文回答会拒绝把它当完整文档。

轮询有约 5 秒等待和默认 900 秒转换超时配置，HTTP 操作也有自己的超时；这些并非上传请求整体的严格统一 deadline。模块用标准 urllib/multipart 组装，不依赖本地导入 Docling Python 包。

## 10. 测试与验证文件逐文件说明

### 10.1 两类测试的区别

`tests/` 使用 pytest、FastAPI TestClient 和独立 PostgreSQL 测试数据库，验证 HTTP、SQL 与业务串联；模型多数由 fixture 或本地假服务替换。`unit_tests/` 使用 unittest、mock 和 httpx MockTransport，重点验证 Agent/全文/层次分析的协议与不变量，其中部分确实运行 LangGraph 图，但不调用真实线上模型。

下面描述的是测试源码覆盖目标，不是本次文档任务新执行的测试报告。尤其集成测试 fixture 会创建、删除和清空测试数据库，不能在生产数据库上直接运行。

### `backend/tests/conftest.py`

[源码](../backend/tests/conftest.py)。pytest 共享 fixture 中心。建立固定名称的独立测试库，设置 DATABASE_URL 和测试存储环境，按测试清空表；TestClient 上下文触发应用 lifespan。提供注册/登录、其他用户切换、mailbox 兼容辅助，以及摘要、概念、概念树、练习和讲解的模型替身。

这些替身根据提示内容产生可预测 JSON，既能断言传入来源，也避免依赖真实模型随机性。数据库/存储仍可能是真实服务，所以“mock 了模型”不等于整个套件完全离线。运行前应检查 `_database_url`、test_database、test_storage 的目标与环境。

### `backend/tests/test_agents.py`

[源码](../backend/tests/test_agents.py)。三个数据库集成场景：Basic 根据真实项目 chunk 返回来源；Academic 使用真实概念产生草稿但不增加持久化题目；回答过程中改变文档状态后拒绝返回旧答案。

它补充离线图测试不能覆盖的真实数据关联和读写边界，模型仍可控。与同名 unit_tests 文件职责不同，应同时理解。

### `backend/tests/test_auth.py`

[源码](../backend/tests/test_auth.py)。验证注册、立即登录、密码错误、强度要求、邮箱重复/大小写、读取用户、登出和当前无 code 的密码重置行为。测试名明确记录注册不发邮件、重置不要求 code，说明这不是文档推测。

断言关注 HTTP 状态、Cookie 和用户记录，不代表已实现安全的完整邮件验证流程。

### `backend/tests/test_profile.py`

[源码](../backend/tests/test_profile.py)。验证初始空资料、昵称去空白和必填/长度、电话格式、生日范围、可清空字段、昵称可重复及用户隔离。主要覆盖 auth schema 的 field_validator 与 PATCH /me 的数据库持久化。

### `backend/tests/test_projects.py`

[源码](../backend/tests/test_projects.py)。覆盖创建默认 expert、支持的模式、expert 创建后不可改变、标题清洗、pin/archive 切换、空 PATCH、所有权和删除。还检查删项目会清理原文件，避免只验证 SQL 级联而遗漏存储操作。

### `backend/tests/test_collections.py`

[源码](../backend/tests/test_collections.py)。覆盖集合 CRUD、项目多对多、重复加入幂等、未知/其他用户资源不可加入、删集合保留项目、删项目清理关系。它验证 collection 是分类关系而不是项目生命周期的唯一所有者。

### `backend/tests/test_documents.py`

[源码](../backend/tests/test_documents.py)。覆盖上传到下载/删除的生命周期、类型拒绝、用户隔离、模型缺配置、50 MiB 文件及51 MiB 请求体约束（含流式 receive）、Unicode/换行文件名安全、storage key 不采用上传目录。

还测试失败重试、只允许 failed 重试、原件丢失、启动时收尾中断任务和未知异常不残留 processing。TestClient 内后台任务的等待方式与真实客户端异步轮询时序可能不同，不能只凭测试响应时刻推断线上处理耗时。

### `backend/tests/test_chunking.py`

[源码](../backend/tests/test_chunking.py)。验证登录要求、拒绝非 Markdown、JSON 切块和文件上传切块。检查返回结构与内容，不是对所有自然语言/文档的最佳语义切分质量评估。

### `backend/tests/test_preprocessing.py`

[源码](../backend/tests/test_preprocessing.py)。预处理覆盖最广的套件之一：文件类型与默认工具、扩展名唯一映射、用户选项隔离、工具兼容性和 Docling 健康状态。

使用假 HTTP 服务验证异步 Docling 提交、轮询、结果、API key、partial/skipped/error/timeout；验证 LLM Markdown 的标题格式化、词项保留、中文字符、代码块占位符、front matter、长文分段和模型错误；还覆盖 LibreOffice 格式升级、缺命令、损坏输入和超时进程终止。最后通过真实上传路由串联各转换器，确保选择项实际生效。

### `backend/tests/test_concepts.py`

[源码](../backend/tests/test_concepts.py)。验证提取概念与 chunks 的关联、跨文件合并、NFKC 规范化、无合法来源时丢弃、分批与一次 JSON 重试；检查失败提取可重试、保持概念 ID、删文档只清除其独占概念以及用户隔离。

这些断言尤其用于保护题目/进度引用的概念身份，防止上传重试意外抹掉学习数据。

### `backend/tests/test_concept_tree.py`

[源码](../backend/tests/test_concept_tree.py)。验证上传后的主题自动组织、父子关系/顺序、重组替换主题、模型漏选保留未排序、删除文件后空主题清理，以及等待同批最后一个文件完成。

还验证最后一个文件失败仍能触发剩余概念组织、没有新概念不重组、未知/重复/异常 JSON 清理、模型错误反馈和提示是否携带概念描述。

### `backend/tests/test_study.py`

[源码](../backend/tests/test_study.py)。验证题目来源与保存、无依据题目丢弃、核验不可用时标记 unverified、quiz 答案隐藏、flashcard rating、非法作答、薄弱知识优先和显式数量分配。

覆盖 bigint 范围、生成无资料/模型故障、starred/mistake、用户隔离、题目与 attempts 删除、掌握度计算、删除文档后的题目清理、提示包含已有题目、选项去重、答案索引、分批和解析错误。测试同时保护 prepare 逻辑与正式保存路径。

### `backend/tests/test_review.py`

[源码](../backend/tests/test_review.py)。验证错题讲解包含原文和用户选错内容、无新作答复用缓存、有新作答重新生成、缺错误记录/模型时拒绝、用户隔离。着重检查 based_on 缓存失效条件，而不是仅检查讲解字符串非空。

### `backend/tests/test_chat.py`

[源码](../backend/tests/test_chat.py)。验证传统 RAG 聊天的鉴权、项目不存在、带 sources 的成功响应及未配置模型错误。fixture 显式关闭 Agent，确保默认启用 Agent 后仍能回归旧路径，而非让旧测试误走新实现。

### `backend/tests/test_retrieval.py`

[源码](../backend/tests/test_retrieval.py)。覆盖提取式摘要辅助函数、检索登录/项目检查和包含文档摘要的混合检索。更细的文件范围 SQL 顺序检查在 unit_tests 及 scope SQL 脚本中。

### `backend/tests/test_llm_endpoints.py`

[源码](../backend/tests/test_llm_endpoints.py)。使用本地假 HTTP 服务检查 chat/embedding 地址不会重复 `/v1`，摘要与设置测试走一致 URL，在线 embedding 确实被调用，以及 Ollama/OpenAI 消息形状。

测试缺 key、空回复、断开连接、非 JSON 和不可达地址时的错误，防止服务吞掉协议失败返回假成功。它不代表所有第三方 OpenAI-compatible 服务都经过兼容性认证。

### `backend/tests/test_settings.py`

[源码](../backend/tests/test_settings.py)。验证首次默认设置、完整更新、非法向量维度和模型连接测试。Ollama 测试成功由 mock 提供，拒绝连接场景验证错误响应。保存设置不会在测试中自动重嵌入旧文档。

### `backend/tests/test_storage.py`

[源码](../backend/tests/test_storage.py)。通过故障替身/测试存储检查离线时上传下载和处理报错、15 秒后重新尝试、服务恢复、离线删除业务记录和健康状态。还验证 local 模式路径边界、S3 不读本地磁盘、非法 backend 配置拒绝。

这些场景保护“显式后端选择”和“存储故障可恢复”的约定，避免吞错造成原文件位置不一致。

### `backend/tests/test_health.py`

[源码](../backend/tests/test_health.py)。检查健康响应中数据库状态及 API 基本可用。存储健康另由 test_storage 覆盖；此文件不是所有外部依赖的完整验收测试。

### `backend/unit_tests/agents_tests.py`

[源码](../backend/unit_tests/agents_tests.py)。当前定义 31 个 unittest 测试方法，实际运行 LangGraph 循环并替换模型/数据库。覆盖专家白名单精确解析、未知/重复注册、工具 observation、禁止注入 user/project ID、跨项目拒绝、工具/轮次/上下文/累计预算、过大工具结果不被截断后引用，以及强制检索顺序、评分保留、空来源、进度流顺序、流前授权、失败事件和断开后的任务回收。

2026-10-18 本轮执行结果：上述 31 项通过；前端 chat-progress、chat-sources、chat-unmount、chat-timeout、chat-markdown 共 19 项通过，构建通过。本轮数据库集成测试因后端容器缺少 pytest 未执行；历史全量测试结果不表示本轮重新验证。复现命令见 [Agent 测试方法](langgraph-agents.zh-CN.md#测试方法)。

还覆盖来源删除或文本改变、真实进度统计、草稿筛除未验证条目且不保存、旧生成包装仍保存、OpenAI/Ollama tool calls、重复 ID/截断/格式错误、客户端 system 历史降权、路由分发/回退和嵌套调用的记账与取消。

### `backend/unit_tests/test_document_chat.py`

[源码](../backend/unit_tests/test_document_chat.py)。当前定义 58 个测试方法，验证非 Agent 文档路由与全文回答：完整尾部进入提示、正确路径标记、关闭开关保持旧行为、缺 profile 的明确处理、单文件范围、澄清、多文件/伪造 ID/状态拒绝。

覆盖 partial/unknown、哈希和范围损坏、回答中版本/权限改变、过大输入不静默截断、多语言字节预算、正常完成原因、总 deadline、共享槽位、错误响应；还通过 SQL mock 检查范围在排序前、重试使全文失效、原对象存储不被 Markdown 覆盖、旧文档不隐式重新预处理。

### `backend/unit_tests/test_hierarchy.py`

[源码](../backend/unit_tests/test_hierarchy.py)。当前定义 18 个测试方法，验证结构划分覆盖全部字符与尾部、跨组例外信息传递、失败不生成最终成功响应、预算计划预拒绝、有限 literal readback、笔记合法性和压缩进展。

Async 测试通过 MockTransport 验证 disconnect/deadline 取消并等待 worker、响应体超时释放槽位、跨请求共享并发限制、协议正常完成原因及数据库连接注册/取消。三份 unittest 文件合计 97 个测试方法；这是静态定义数，不是本次重新运行结果。

### `backend/unit_tests/hierarchy_dry_run.py`

[源码](../backend/unit_tests/hierarchy_dry_run.py)。构造 40000/95000 字符的合成文档和不同输入上限，调用 plan_hierarchy，打印组数、合并宽度、包括 router 的调用数、最坏输入/输出及是否准入。

不请求模型、数据库或用户资料，适合理解配置对计划的影响。其 admitted 还预留了固定的 router 输入量，是脚本示例条件，不能直接当作所有真实问题的容量承诺。

### `backend/unit_tests/generate_scope_sql.py`

[源码](../backend/unit_tests/generate_scope_sql.py)。mock database.connect，调用真正 hybrid_search_chunks 捕获 SQL/参数，把固定测试参数展开为 `/tmp/scope_check.sql`，附上 fixtures 和断言。

这样 scope SQL 与当前生产查询实现关联，而不是另写一份看似相同的查询。参数字面量转换仅用于此固定测试，不应复制为生产 SQL 拼接方式。

### `backend/unit_tests/scope_check.sql`

[源码](../backend/unit_tests/scope_check.sql)。构造选中文档 7 与范围外文档 8，故意让范围外向量更接近查询；执行带 document scope 的 dense/sparse/RRF SQL，并断言 Top-1 仍为 7。

通过真实 PostgreSQL 语义验证文件范围在排序/候选限制前生效。它是可执行 fixture 脚本，含插入和建临时表，预期在隔离验证库运行。

### `backend/unit_tests/run_postgres_check.sh`

[源码](../backend/unit_tests/run_postgres_check.sh)。Linux shell 验证脚本，在 `/tmp/rui-pg` 初始化临时 PostgreSQL，仅监听本地 socket，并通过 trap 收尾关闭。使用 `/research/` 下挂载的 SQL 创建 schema，模拟旧文档后重复执行全文增量 DDL，验证无隐式回填、版本可更新、删除级联，再执行 scope_check。

脚本依赖 postgres 系统用户、initdb/pg_ctl/psql 和 pgvector 环境，不适合直接在 Windows PowerShell 中运行，也不是面向生产库的迁移命令。

## 11. 配置、部署、排错与实现边界

### 11.1 配置来源

后端主要用 `os.environ` 读取环境，没有统一 settings 对象或自动加载任意本地 `.env` 的代码。Docker Compose 可以注入根目录 `.env`；直接启动 Python 时应由调用环境设置变量。用户模型偏好保存于数据库，优先从当前用户设置读取；部分在线调用允许 OPENAI_API_KEY 环境回退，不能假设每条 embedding 路径都相同。

| 配置 | 用途 / 默认行为 | 关联实现 |
|---|---|---|
| DATABASE_URL / DB_PORT | PostgreSQL 连接及开发端口回退 | database.connect |
| AUTH_SECRET_KEY | JWT 签名；代码有开发默认值 | auth.py |
| AUTH_COOKIE_SECURE | 默认 false；控制 HTTPS-only Cookie | routers/auth.py |
| CORS_ORIGINS | 逗号分隔，默认前端 localhost:5173 | main.py |
| REDIS_URL / REDIS_PORT | 健康探测 | routers/health.py |
| STORAGE_BACKEND | s3 / local，缺省 s3 | storage_service |
| S3_ENDPOINT_URL / S3_BUCKET_NAME / S3_REGION | 对象存储地址、桶、区域 | storage_service |
| S3_ACCESS_KEY / S3_SECRET_KEY | S3 凭据；本文不复制任何实际值 | storage_service |
| LOCAL_UPLOAD_DIR | 显式本地存储目录 | storage_service |
| DOCLING_SERVE_URL / DOCLING_SERVE_API_KEY | 外部转换服务与访问凭据 | preprocessing/docling |
| DOCLING_TIMEOUT_SECONDS | 转换轮询时间上限，默认 900 | preprocessing/docling |
| LIBREOFFICE_PATH | 指定旧 Office 转换程序 | preprocessing/legacy_office |
| SSL_VERIFY / SSL_CERT_FILE / REQUESTS_CA_BUNDLE | 调用 get_ssl_context 的 HTTP 路径的 TLS 配置 | core/security |
| CONCEPT_BATCH_CHARS | 概念批次大小，默认 12000 | concept_service |
| STUDY_BATCH_CHARS / STUDY_VERIFY | 题目批次默认 12000，核验默认开启 | study_service |
| OPENAI_API_KEY | 部分在线聊天调用的 key 回退 | 模型服务 |

### 11.2 Agent 与全文配置必须区分

| 配置 | 默认值 | 含义 |
|---|---:|---|
| AGENTS_ENABLED | true | Basic/Academic 是否进入 LangGraph |
| AGENT_MAX_ROUNDS | 6 | 模型节点最大轮数，允许 1–12 |
| AGENT_MAX_TOOL_CALLS | 8 | 本请求工具总次数，允许 1–24 |
| AGENT_TIMEOUT_SECONDS | 180 | Agent 总时限，允许 10–180 |
| AGENT_CONTEXT_UNITS | 32768 | 单调用保守上下文预算，允许 4096–200000 |
| AGENT_OUTPUT_TOKENS | 2048 | 单调用输出预留，允许 256–8192 |
| DOCUMENT_FULLTEXT_ENABLED | false | 上传时保存完整规范化文本与范围 |
| DOCUMENT_CHAT_ROUTING_ENABLED | false | 启用非 Agent 文档意图/范围路由，analyze_document 也依赖它 |
| DOCUMENT_FULLTEXT_CHAT_ENABLED | false | 允许从已保存全文回答或读取全文工具 |
| DOCUMENT_HIERARCHY_ENABLED | false | 允许长全文层次处理 |
| DOCUMENT_CHAT_MODEL_LIMITS | `{}` | provider/model 对应的模型预算配置 |
| DOCUMENT_CHAT_ROUTER_OUTPUT_TOKENS | 256 | 文档路由模型输出预留 |
| DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS | 10 | 文档路由调用超时 |

`DOCUMENT_CHAT_MODEL_LIMITS` 示例只展示结构，不代表某个模型经验证一定支持相应容量：

```json
{
  "ollama/your-model": {
    "context_tokens": 32768,
    "max_output_tokens": 2048,
    "timeout_seconds": 45
  }
}
```

这里 provider/model 必须匹配用户数据库设置。Agent 自身有独立默认预算，不能认为开启 Agent 就自动开启全文、层次分析或给旧文件补建全文。

Hierarchy 环境变量均以 `DOCUMENT_HIERARCHY_` 开头：

| 后缀 | 默认 | 控制内容 |
|---|---:|---|
| MAX_GROUPS | 6 | 初始分组最多数量 |
| MAX_MERGE_LEVELS | 2 | 笔记合并最多层级 |
| MAX_CALLS | 12 | 任务累计模型调用 |
| NOTE_OUTPUT_TOKENS | 768 | 笔记调用输出预留 |
| NOTE_MAX_BYTES | 8192 | 笔记实际 UTF-8 大小 |
| MAX_TOTAL_INPUT_UNITS | 120000 | 累计保守输入单位 |
| MAX_TOTAL_OUTPUT_TOKENS | 12000 | 累计输出预留 |
| TOTAL_TIMEOUT_SECONDS | 180 | 整体任务期限 |
| FINAL_RESERVE_SECONDS | 45 | 为最终回答留下的时间 |
| MIN_REDUCTION_RATIO | 0.20 | 中间笔记压缩进展约束 |

### 11.3 运行与测试入口

以下命令假设当前目录为 backend、Python 环境和外部服务已经准备好。安装依赖会访问包仓库；这些是使用说明，本次文档生成没有执行安装或启动应用。

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

需要 PostgreSQL 支持 pgvector；S3 模式需要可达对象存储；PDF/Office 转换需要 Docling；老 Office 还需要 LibreOffice；实际生成需要用户配置能完成相应协议的模型。根目录 Compose 的具体服务/端口/挂载应以 [compose.yaml](../compose.yaml) 为准。

离线协议和图测试：

```powershell
python -m unittest discover -s unit_tests -p "test_*.py" -v
```

集成测试先阅读 conftest 并准备可丢弃的测试数据库/存储，然后：

```powershell
python -m pytest
```

规划演示可运行 `python -m unit_tests.hierarchy_dry_run`。PostgreSQL shell 验证脚本需在其指定 Linux 隔离环境运行。pytest 默认不收集 unit_tests，不能只运行一次 pytest 就宣称所有离线图/全文测试都覆盖。

### 11.4 常见问题定位

| 现象 | 先看哪里 | 解释与排查方向 |
|---|---|---|
| 上传 201 后文档 failed | documents.processing_stage/error_message | 201 表示接收；按预处理、摘要、概念等实际失败阶段找依赖 |
| PDF 转换失败 | preprocessing/docling.py、Docling 状态 | 服务 URL、任务状态、partial/error、无 Markdown |
| `.doc/.ppt/.xls` 失败 | legacy_office.py | 可执行程序、输出文件、格式损坏或超时 |
| 关闭格式化仍上传失败 | summary_service / concept_service | keep-original 只跳过格式整理模型，不取消摘要和概念生成需求 |
| 检索有结果但全是 fallback | embedding_service / database.hybrid_search_chunks | 检查向量服务、维度、SQL 回退；零分并非高相关 |
| 模型不调用工具/协议报错 | agents/model.py、提供方响应 | 实际模型必须支持原生 tool calling；URL 可达不等于支持工具 |
| 全文工具不能使用旧文件 | fulltext_service、三个全文相关开关 | 历史文件无自动回填；检查是否真的保存过完整文本 |
| 超限不返回回答 | AgentContext / JobBudget / bounded_llm_service | 明确预算拒绝；缩小问题/文件范围或合理调整预算 |
| 学习题目少于请求数量 | study_service / draft_practice | 解析、去重、来源核验可能丢弃；草稿只保留核验通过项 |
| Quiz 列表看不到答案 | public_payload | 设计行为；提交作答响应才揭示答案 |
| 删除文件后概念/题目减少 | `_prune_ungrounded_study_data` | 没有剩余来源的知识/题目被清理 |
| 健康接口 200 但系统不可用 | health JSON 各字段 | degraded 仍是 200，且未探测全部模型/转换依赖 |

### 11.5 当前边界和维护影响

这些是本次源码审阅发现的实现事实，不是本次文档任务顺便实施的改造：

1. **认证流程尚有缺口。** 无凭据验证的密码重置、未验证 code 的邮箱确认、开发签名默认值需要在开放真实用户前完成相应实现。
2. **API key 当前进入数据库设置和设置响应。** 尚未看到集中加密/脱敏层。用户自定义模型 URL 也只有基本格式校验。
3. **聊天没有持久化会话。** history 由客户端送入，没有 checkpoint、thread_id、长期记忆或多 Agent supervisor。已提供 Agent 进度 NDJSON 流，但它不是逐 token 输出或可恢复的状态存储。
4. **文档后台任务非持久队列。** 单进程崩溃会中断；多 worker 启动收尾与活跃任务之间没有跨进程租约协调。
5. **模型调用尚未完全统一。** 新 transport 控制 Agent/全文相关调用，旧 urllib、embedding、健康探测仍有独立超时，取消覆盖面有边界。
6. **向量与 FTS 需要按规模评估。** 无固定向量维度、无显式 ANN 索引、英文 FTS 对中文分词能力有限，换模型没有自动重嵌入；拼接摘要查询的索引效果需 EXPLAIN 验证。
7. **来源校验不等于事实核验。** Agent 校验文件状态和 chunk 身份；LLM 仍可能误读材料，草稿独立 verifier 也不是形式化证明。
8. **全文完整性有多层含义。** converter 标记、文本 hash 和 chunk 范围可以校验管线一致性，不能证明 OCR 完全还原原始 PDF，也不能保证层次摘要保留每个细节。
9. **数据库与对象存储不具备跨系统事务。** DB 成功后删对象失败可能遗留存储文件；目前靠日志发现，没有自动垃圾回收任务。
10. **迁移方式为启动时幂等 SQL/ALTER。** 新库 init.sql、应用初始化和全文 DDL 应共同维护，尚无独立版本化迁移体系。
11. **依赖与镜像偏开发使用。** 一部分版本未锁定，Uvicorn 使用 reload；测试通过不能替代实际模型、并发和部署环境验收。

### 11.6 后续维护从哪里改

| 要增加的能力 | 首要修改点 | 同时需要核对 |
|---|---|---|
| 新 Agent 专家 | experts/ 新定义与注册 | project schema、chat 分发、工具白名单、前端模式 |
| 新 Agent 工具 | tools/ 领域实现与参数模型 | registry、专家 tool_names、权限/预算/来源测试 |
| 新模型协议 | agents/model.py 或服务适配器 | request_parts、完成原因、取消、JSON/tool_calls 测试 |
| 新文档格式/转换器 | preprocessing 基类实现与 registry | Docker 依赖、状态显示、错误与完整性标记 |
| 调整检索算法 | retrieval_service + database SQL | 用户/项目/文件范围必须在排名前；fallback 和索引 |
| 新题型 | schemas/study + study_service | DB kind CHECK、payload、grade、答案隐藏、前端 |
| 新数据库字段 | init.sql + initialize_database | schema、返回映射、旧库增量及测试 fixture |
| 持久任务/会话 | 新任务服务或 checkpoint 设计 | 生命周期、租约/恢复、密钥不入 State、跨进程并发 |

## 12. 源码自动提取附录

以下索引从当前 Python AST、SQL DDL 和文件清单生成，不导入应用、不执行 startup、不读取实际 `.env`。它们用于逐项核对覆盖和快速定位。函数定义数、测试定义数是静态计数；pytest 参数化、fixture 与运行条件会影响实际测试用例数。

<!-- GENERATED_BACKEND_REFERENCE -->

### 12.1 全部文件清单与规模

行数用于定位模块体量，不代表复杂度或质量；空的包入口仍计入覆盖。

| 文件 | 行数 | 静态测试方法数 |
|---|---:|---:|
| [backend/.dockerignore](../backend/.dockerignore) | 4 | — |
| [backend/Dockerfile](../backend/Dockerfile) | 21 | — |
| [backend/app/__init__.py](../backend/app/__init__.py) | 10 | — |
| [backend/app/agents/__init__.py](../backend/app/agents/__init__.py) | 1 | — |
| [backend/app/agents/config.py](../backend/app/agents/config.py) | 45 | — |
| [backend/app/agents/context.py](../backend/app/agents/context.py) | 97 | — |
| [backend/app/agents/experts/__init__.py](../backend/app/agents/experts/__init__.py) | 8 | — |
| [backend/app/agents/experts/academic.py](../backend/app/agents/experts/academic.py) | 20 | — |
| [backend/app/agents/experts/base.py](../backend/app/agents/experts/base.py) | 50 | — |
| [backend/app/agents/experts/basic.py](../backend/app/agents/experts/basic.py) | 8 | — |
| [backend/app/agents/graph.py](../backend/app/agents/graph.py) | 21 | — |
| [backend/app/agents/model.py](../backend/app/agents/model.py) | 77 | — |
| [backend/app/agents/nodes.py](../backend/app/agents/nodes.py) | 61 | — |
| [backend/app/agents/runtime.py](../backend/app/agents/runtime.py) | 64 | — |
| [backend/app/agents/state.py](../backend/app/agents/state.py) | 7 | — |
| [backend/app/agents/tools/__init__.py](../backend/app/agents/tools/__init__.py) | 8 | — |
| [backend/app/agents/tools/academic.py](../backend/app/agents/tools/academic.py) | 72 | — |
| [backend/app/agents/tools/base.py](../backend/app/agents/tools/base.py) | 43 | — |
| [backend/app/agents/tools/documents.py](../backend/app/agents/tools/documents.py) | 98 | — |
| [backend/app/agents/tools/registry.py](../backend/app/agents/tools/registry.py) | 19 | — |
| [backend/app/auth.py](../backend/app/auth.py) | 39 | — |
| [backend/app/core/__init__.py](../backend/app/core/__init__.py) | 3 | — |
| [backend/app/core/document_chat.py](../backend/app/core/document_chat.py) | 47 | — |
| [backend/app/core/document_hierarchy.py](../backend/app/core/document_hierarchy.py) | 91 | — |
| [backend/app/core/endpoints.py](../backend/app/core/endpoints.py) | 10 | — |
| [backend/app/core/security.py](../backend/app/core/security.py) | 38 | — |
| [backend/app/core/upload_limit.py](../backend/app/core/upload_limit.py) | 37 | — |
| [backend/app/database.py](../backend/app/database.py) | 1486 | — |
| [backend/app/dependencies.py](../backend/app/dependencies.py) | 23 | — |
| [backend/app/fulltext_schema.sql](../backend/app/fulltext_schema.sql) | 12 | — |
| [backend/app/main.py](../backend/app/main.py) | 120 | — |
| [backend/app/routers/__init__.py](../backend/app/routers/__init__.py) | 28 | — |
| [backend/app/routers/auth.py](../backend/app/routers/auth.py) | 97 | — |
| [backend/app/routers/chat.py](../backend/app/routers/chat.py) | 84 | — |
| [backend/app/routers/chunking.py](../backend/app/routers/chunking.py) | 59 | — |
| [backend/app/routers/collections.py](../backend/app/routers/collections.py) | 62 | — |
| [backend/app/routers/concepts.py](../backend/app/routers/concepts.py) | 64 | — |
| [backend/app/routers/documents.py](../backend/app/routers/documents.py) | 493 | — |
| [backend/app/routers/health.py](../backend/app/routers/health.py) | 35 | — |
| [backend/app/routers/preprocessors.py](../backend/app/routers/preprocessors.py) | 36 | — |
| [backend/app/routers/projects.py](../backend/app/routers/projects.py) | 74 | — |
| [backend/app/routers/retrieval.py](../backend/app/routers/retrieval.py) | 44 | — |
| [backend/app/routers/settings.py](../backend/app/routers/settings.py) | 44 | 2 |
| [backend/app/routers/study.py](../backend/app/routers/study.py) | 226 | — |
| [backend/app/schemas/__init__.py](../backend/app/schemas/__init__.py) | 60 | — |
| [backend/app/schemas/auth.py](../backend/app/schemas/auth.py) | 83 | — |
| [backend/app/schemas/chat.py](../backend/app/schemas/chat.py) | 31 | — |
| [backend/app/schemas/chunking.py](../backend/app/schemas/chunking.py) | 23 | — |
| [backend/app/schemas/collection.py](../backend/app/schemas/collection.py) | 38 | — |
| [backend/app/schemas/concept.py](../backend/app/schemas/concept.py) | 39 | — |
| [backend/app/schemas/document.py](../backend/app/schemas/document.py) | 38 | — |
| [backend/app/schemas/preprocessing.py](../backend/app/schemas/preprocessing.py) | 31 | — |
| [backend/app/schemas/project.py](../backend/app/schemas/project.py) | 45 | — |
| [backend/app/schemas/retrieval.py](../backend/app/schemas/retrieval.py) | 36 | — |
| [backend/app/schemas/settings.py](../backend/app/schemas/settings.py) | 62 | — |
| [backend/app/schemas/study.py](../backend/app/schemas/study.py) | 94 | — |
| [backend/app/services/__init__.py](../backend/app/services/__init__.py) | 8 | — |
| [backend/app/services/agent_progress.py](../backend/app/services/agent_progress.py) | 77 | — |
| [backend/app/services/llm/bounded_llm_service.py](../backend/app/services/llm/bounded_llm_service.py) | 111 | — |
| [backend/app/services/llm/cancellable_chat_service.py](../backend/app/services/llm/cancellable_chat_service.py) | 191 | — |
| [backend/app/services/rag/chunking_service.py](../backend/app/services/rag/chunking_service.py) | 61 | — |
| [backend/app/services/academic/concept_service.py](../backend/app/services/academic/concept_service.py) | 141 | — |
| [backend/app/services/academic/concept_tree_service.py](../backend/app/services/academic/concept_tree_service.py) | 134 | — |
| [backend/app/services/documents/document_chat_service.py](../backend/app/services/documents/document_chat_service.py) | 184 | — |
| [backend/app/services/documents/document_structure_service.py](../backend/app/services/documents/document_structure_service.py) | 62 | — |
| [backend/app/services/rag/embedding_service.py](../backend/app/services/rag/embedding_service.py) | 132 | — |
| [backend/app/services/documents/fulltext_service.py](../backend/app/services/documents/fulltext_service.py) | 91 | — |
| [backend/app/services/documents/hierarchical_document_service.py](../backend/app/services/documents/hierarchical_document_service.py) | 172 | — |
| [backend/app/services/llm/llm_json.py](../backend/app/services/llm/llm_json.py) | 51 | — |
| [backend/app/services/llm/llm_service.py](../backend/app/services/llm/llm_service.py) | 370 | 2 |
| [backend/app/services/preprocessing/__init__.py](../backend/app/services/preprocessing/__init__.py) | 18 | — |
| [backend/app/services/preprocessing/base.py](../backend/app/services/preprocessing/base.py) | 47 | — |
| [backend/app/services/preprocessing/docling.py](../backend/app/services/preprocessing/docling.py) | 179 | — |
| [backend/app/services/preprocessing/legacy_office.py](../backend/app/services/preprocessing/legacy_office.py) | 105 | — |
| [backend/app/services/preprocessing/llm_markdown.py](../backend/app/services/preprocessing/llm_markdown.py) | 193 | — |
| [backend/app/services/preprocessing/original_markdown.py](../backend/app/services/preprocessing/original_markdown.py) | 14 | — |
| [backend/app/services/preprocessing/registry.py](../backend/app/services/preprocessing/registry.py) | 52 | — |
| [backend/app/services/preprocessing/service.py](../backend/app/services/preprocessing/service.py) | 57 | — |
| [backend/app/services/rag/rag_service.py](../backend/app/services/rag/rag_service.py) | 208 | — |
| [backend/app/services/rag/retrieval_service.py](../backend/app/services/rag/retrieval_service.py) | 100 | — |
| [backend/app/services/academic/review_service.py](../backend/app/services/academic/review_service.py) | 81 | — |
| [backend/app/services/documents/storage_service.py](../backend/app/services/documents/storage_service.py) | 167 | — |
| [backend/app/services/academic/study_service.py](../backend/app/services/academic/study_service.py) | 431 | — |
| [backend/app/services/documents/summary_service.py](../backend/app/services/documents/summary_service.py) | 199 | — |
| [backend/database/init.sql](../backend/database/init.sql) | 234 | — |
| [backend/pytest.ini](../backend/pytest.ini) | 4 | — |
| [backend/requirements-dev.txt](../backend/requirements-dev.txt) | 2 | — |
| [backend/requirements.txt](../backend/requirements.txt) | 13 | — |
| [backend/tests/conftest.py](../backend/tests/conftest.py) | 288 | 2 |
| [backend/tests/test_agents.py](../backend/tests/test_agents.py) | 73 | 3 |
| [backend/tests/test_auth.py](../backend/tests/test_auth.py) | 105 | 12 |
| [backend/tests/test_chat.py](../backend/tests/test_chat.py) | 80 | 4 |
| [backend/tests/test_chunking.py](../backend/tests/test_chunking.py) | 75 | 4 |
| [backend/tests/test_collections.py](../backend/tests/test_collections.py) | 116 | 14 |
| [backend/tests/test_concept_tree.py](../backend/tests/test_concept_tree.py) | 276 | 14 |
| [backend/tests/test_concepts.py](../backend/tests/test_concepts.py) | 265 | 14 |
| [backend/tests/test_documents.py](../backend/tests/test_documents.py) | 340 | 17 |
| [backend/tests/test_health.py](../backend/tests/test_health.py) | 6 | 1 |
| [backend/tests/test_llm_endpoints.py](../backend/tests/test_llm_endpoints.py) | 139 | 11 |
| [backend/tests/test_preprocessing.py](../backend/tests/test_preprocessing.py) | 630 | 54 |
| [backend/tests/test_profile.py](../backend/tests/test_profile.py) | 80 | 12 |
| [backend/tests/test_projects.py](../backend/tests/test_projects.py) | 148 | 18 |
| [backend/tests/test_retrieval.py](../backend/tests/test_retrieval.py) | 96 | 4 |
| [backend/tests/test_review.py](../backend/tests/test_review.py) | 140 | 5 |
| [backend/tests/test_settings.py](../backend/tests/test_settings.py) | 134 | 6 |
| [backend/tests/test_storage.py](../backend/tests/test_storage.py) | 167 | 12 |
| [backend/tests/test_study.py](../backend/tests/test_study.py) | 483 | 25 |
| [backend/unit_tests/generate_scope_sql.py](../backend/unit_tests/generate_scope_sql.py) | 40 | — |
| [backend/unit_tests/hierarchy_dry_run.py](../backend/unit_tests/hierarchy_dry_run.py) | 18 | — |
| [backend/unit_tests/run_postgres_check.sh](../backend/unit_tests/run_postgres_check.sh) | 35 | — |
| [backend/unit_tests/scope_check.sql](../backend/unit_tests/scope_check.sql) | 73 | — |
| [backend/unit_tests/agents_tests.py](../backend/unit_tests/agents_tests.py) | 429 | 31 |
| [backend/unit_tests/test_document_chat.py](../backend/unit_tests/test_document_chat.py) | 537 | 58 |
| [backend/unit_tests/test_hierarchy.py](../backend/unit_tests/test_hierarchy.py) | 290 | 18 |

### 12.2 全部 HTTP 业务接口

由 APIRouter 前缀与装饰器路径拼接；不包含 FastAPI 自动的 OpenAPI/Swagger/Redoc 路由。状态码栏未声明时表示沿用框架默认或由函数返回对象决定。除公开认证操作与 health 外，业务路由使用 current_user；具体权限仍见各函数。

| Method | 完整路径 | 处理函数 | response_model | 声明状态码 |
|---|---|---|---|---|
| POST | `/api/auth/login` | [auth.login](../backend/app/routers/auth.py#L28) | `UserResponse` | `默认` |
| POST | `/api/auth/register` | [auth.register](../backend/app/routers/auth.py#L47) | `未声明` | `status.HTTP_201_CREATED` |
| POST | `/api/auth/verify-email` | [auth.verify_email](../backend/app/routers/auth.py#L61) | `未声明` | `默认` |
| POST | `/api/auth/forgot-password` | [auth.forgot_password](../backend/app/routers/auth.py#L69) | `未声明` | `status.HTTP_202_ACCEPTED` |
| POST | `/api/auth/reset-password` | [auth.reset_password](../backend/app/routers/auth.py#L74) | `未声明` | `默认` |
| GET | `/api/auth/me` | [auth.me](../backend/app/routers/auth.py#L83) | `UserResponse` | `默认` |
| PATCH | `/api/auth/me` | [auth.patch_me](../backend/app/routers/auth.py#L88) | `UserResponse` | `默认` |
| POST | `/api/auth/logout` | [auth.logout](../backend/app/routers/auth.py#L96) | `未声明` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/chat` | [chat.project_chat_query](../backend/app/routers/chat.py#L30) | `ChatResponse` | `默认` |
| POST | `/api/chunking` | [chunking.chunk_document](../backend/app/routers/chunking.py#L12) | `ChunkResponse` | `默认` |
| POST | `/api/chunking/file` | [chunking.chunk_uploaded_file](../backend/app/routers/chunking.py#L34) | `ChunkResponse` | `默认` |
| GET | `/api/collections` | [collections.get_collections](../backend/app/routers/collections.py#L24) | `list[CollectionResponse]` | `默认` |
| POST | `/api/collections` | [collections.post_collection](../backend/app/routers/collections.py#L29) | `CollectionResponse` | `status.HTTP_201_CREATED` |
| PATCH | `/api/collections/{collection_id}` | [collections.patch_collection](../backend/app/routers/collections.py#L34) | `CollectionResponse` | `默认` |
| DELETE | `/api/collections/{collection_id}` | [collections.remove_collection](../backend/app/routers/collections.py#L42) | `未声明` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/collections/{collection_id}/projects` | [collections.post_collection_project](../backend/app/routers/collections.py#L48) | `CollectionResponse` | `默认` |
| DELETE | `/api/collections/{collection_id}/projects/{project_id}` | [collections.delete_collection_project](../backend/app/routers/collections.py#L57) | `CollectionResponse` | `默认` |
| GET | `/api/projects/{project_id}/concepts` | [concepts.get_concepts](../backend/app/routers/concepts.py#L30) | `list[ConceptResponse]` | `默认` |
| GET | `/api/projects/{project_id}/concepts/topics` | [concepts.get_topics](../backend/app/routers/concepts.py#L36) | `list[ConceptTopicResponse]` | `默认` |
| POST | `/api/projects/{project_id}/concepts/organise` | [concepts.organise](../backend/app/routers/concepts.py#L42) | `ConceptTreeResponse` | `默认` |
| GET | `/api/projects/{project_id}/concepts/{concept_id}/chunks` | [concepts.get_concept_sources](../backend/app/routers/concepts.py#L56) | `list[ConceptChunkResponse]` | `默认` |
| GET | `/api/projects/{project_id}/documents` | [documents.get_documents](../backend/app/routers/documents.py#L307) | `List[DocumentResponse]` | `默认` |
| POST | `/api/projects/{project_id}/documents` | [documents.upload_document](../backend/app/routers/documents.py#L317) | `DocumentUploadResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}/documents/{document_id}` | [documents.get_single_document](../backend/app/routers/documents.py#L378) | `DocumentResponse` | `默认` |
| POST | `/api/projects/{project_id}/documents/{document_id}/retry` | [documents.retry_document](../backend/app/routers/documents.py#L394) | `DocumentResponse` | `status.HTTP_202_ACCEPTED` |
| GET | `/api/projects/{project_id}/documents/{document_id}/chunks` | [documents.get_chunks_for_document](../backend/app/routers/documents.py#L427) | `List[DocumentChunkResponse]` | `默认` |
| GET | `/api/projects/{project_id}/documents/{document_id}/download` | [documents.download_document](../backend/app/routers/documents.py#L441) | `未声明` | `默认` |
| DELETE | `/api/projects/{project_id}/documents/{document_id}` | [documents.remove_document](../backend/app/routers/documents.py#L470) | `未声明` | `status.HTTP_204_NO_CONTENT` |
| GET | `/api/health` | [health.health](../backend/app/routers/health.py#L12) | `未声明` | `默认` |
| GET | `/api/settings/preprocessors` | [preprocessors.get_preprocessors](../backend/app/routers/preprocessors.py#L16) | `PreprocessorSettingsResponse` | `默认` |
| PATCH | `/api/settings/preprocessors/{file_type}` | [preprocessors.choose_preprocessor](../backend/app/routers/preprocessors.py#L21) | `PreprocessorChoiceResponse` | `默认` |
| GET | `/api/projects` | [projects.get_projects](../backend/app/routers/projects.py#L27) | `list[ProjectResponse]` | `默认` |
| POST | `/api/projects` | [projects.post_project](../backend/app/routers/projects.py#L32) | `ProjectResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}` | [projects.get_project](../backend/app/routers/projects.py#L37) | `ProjectResponse` | `默认` |
| PATCH | `/api/projects/{project_id}` | [projects.patch_project](../backend/app/routers/projects.py#L45) | `ProjectResponse` | `默认` |
| DELETE | `/api/projects/{project_id}` | [projects.remove_project](../backend/app/routers/projects.py#L66) | `未声明` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/retrieval` | [retrieval.execute_hybrid_retrieval](../backend/app/routers/retrieval.py#L25) | `RetrievalResponse` | `默认` |
| GET | `/api/settings` | [settings.get_settings](../backend/app/routers/settings.py#L17) | `SettingsResponse` | `默认` |
| PATCH | `/api/settings` | [settings.patch_settings](../backend/app/routers/settings.py#L22) | `SettingsResponse` | `默认` |
| POST | `/api/settings/test-embedding` | [settings.test_embedding](../backend/app/routers/settings.py#L38) | `未声明` | `默认` |
| POST | `/api/settings/test-chat` | [settings.test_chat](../backend/app/routers/settings.py#L43) | `未声明` | `默认` |
| POST | `/api/projects/{project_id}/study/generate` | [study.generate](../backend/app/routers/study.py#L89) | `StudyGenerateResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}/study/items` | [study.get_items](../backend/app/routers/study.py#L112) | `list[StudyItemResponse]` | `默认` |
| PATCH | `/api/projects/{project_id}/study/items/{item_id}` | [study.update_item](../backend/app/routers/study.py#L123) | `StudyItemResponse` | `默认` |
| DELETE | `/api/projects/{project_id}/study/items/{item_id}` | [study.remove_item](../backend/app/routers/study.py#L138) | `未声明` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/study/items/{item_id}/attempts` | [study.answer_item](../backend/app/routers/study.py#L146) | `StudyAttemptResponse` | `默认` |
| GET | `/api/projects/{project_id}/study/progress` | [study.get_progress](../backend/app/routers/study.py#L169) | `list[ConceptProgressResponse]` | `默认` |
| GET | `/api/projects/{project_id}/study/concepts/{concept_id}/review` | [study.get_review](../backend/app/routers/study.py#L201) | `ConceptReviewResponse` | `默认` |
| POST | `/api/projects/{project_id}/study/concepts/{concept_id}/review` | [study.create_review](../backend/app/routers/study.py#L212) | `ConceptReviewResponse` | `默认` |

本次共提取 **49 个业务路由声明**。路径参数及 query/body 的精确类型见源码函数签名或运行应用的 OpenAPI。

### 12.3 Schema 与工具参数字段

下面保留字段的类型、Field 约束和默认值，帮助核对请求必填项。仅列本类直接声明字段，继承的字段以父类为准；例如 Passages 继承 Document 的 document_id，工具参数继承 Arguments 的严格配置。Annotated 别名、Literal 枚举和验证器需要结合对应源码。

#### `backend/app/agents/tools/academic.py` 字段表

**[Concept](../backend/app/agents/tools/academic.py#L13)**，父类：`Arguments`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `concept_id` | `int` | `Field(ge=1)` |

**[Practice](../backend/app/agents/tools/academic.py#L17)**，父类：`Arguments`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `kind` | `Literal['flashcard', 'quiz']` | `无默认值` |
| `concept_ids` | `list[int]` | `Field(min_length=1, max_length=3)` |
| `count` | `int` | `Field(default=5, ge=1, le=10)` |

#### `backend/app/agents/tools/base.py` 字段表

**[Page](../backend/app/agents/tools/base.py#L14)**，父类：`Arguments`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `offset` | `int` | `Field(default=0, ge=0, le=100000)` |
| `limit` | `int` | `Field(default=10, ge=1, le=20)` |

**[Tool](../backend/app/agents/tools/base.py#L20)**

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `name` | `str` | `无默认值` |
| `description` | `str` | `无默认值` |
| `arguments` | `type[BaseModel]` | `无默认值` |
| `run` | `Callable` | `无默认值` |

#### `backend/app/agents/tools/documents.py` 字段表

**[Search](../backend/app/agents/tools/documents.py#L13)**，父类：`Arguments`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `query` | `str` | `Field(min_length=1, max_length=4000)` |
| `document_ids` | `list[int]` | `Field(default_factory=list, max_length=10)` |
| `top_k` | `int \| None` | `Field(default=None, ge=1, le=20)` |

**[Document](../backend/app/agents/tools/documents.py#L19)**，父类：`Arguments`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `document_id` | `int` | `Field(ge=1)` |

**[Passages](../backend/app/agents/tools/documents.py#L23)**，父类：`Document`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `start_chunk` | `int` | `Field(default=0, ge=0)` |
| `count` | `int` | `Field(default=3, ge=1, le=10)` |

**[Analyze](../backend/app/agents/tools/documents.py#L28)**，父类：`Document`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `question` | `str` | `Field(min_length=1, max_length=4000)` |

#### `backend/app/schemas/auth.py` 字段表

**[LoginRequest](../backend/app/schemas/auth.py#L8)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `email` | `EmailStr` | `无默认值` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |
| `remember` | `bool` | `False` |

**[UserResponse](../backend/app/schemas/auth.py#L14)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `username` | `str` | `无默认值` |
| `email` | `str` | `无默认值` |
| `phone` | `str \| None` | `无默认值` |
| `birthday` | `date \| None` | `无默认值` |

**[ProfileUpdateRequest](../backend/app/schemas/auth.py#L22)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `username` | `str` | `Field(min_length=1, max_length=60)` |
| `phone` | `str \| None` | `Field(default=None, max_length=30)` |
| `birthday` | `date \| None` | `None` |

字段校验方法：`username_must_not_be_blank`、`phone_must_look_like_a_number`、`birthday_must_be_a_past_date`。

**[RegisterRequest](../backend/app/schemas/auth.py#L56)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `email` | `EmailStr` | `无默认值` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |

字段校验方法：`password_must_be_strong`。

**[EmailRequest](../backend/app/schemas/auth.py#L66)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `email` | `EmailStr` | `无默认值` |

**[ResetPasswordRequest](../backend/app/schemas/auth.py#L70)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `email` | `EmailStr` | `无默认值` |
| `code` | `str \| None` | `Field(default=None)` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |

字段校验方法：`password_must_be_strong`。

**[VerifyEmailRequest](../backend/app/schemas/auth.py#L81)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `email` | `EmailStr` | `无默认值` |
| `code` | `str` | `Field(default='')` |

#### `backend/app/schemas/chat.py` 字段表

**[ChatMessageItem](../backend/app/schemas/chat.py#L5)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `role` | `Literal['user', 'assistant', 'system']` | `无默认值` |
| `content` | `str` | `无默认值` |

**[ChatRequest](../backend/app/schemas/chat.py#L10)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `query` | `str` | `Field(..., min_length=1, max_length=4000)` |
| `history` | `Optional[List[ChatMessageItem]]` | `[]` |
| `top_k` | `int` | `Field(default=4, ge=1, le=20)` |
| `mode` | `Literal['hybrid', 'dense', 'sparse']` | `'hybrid'` |

**[ChatSourceItem](../backend/app/schemas/chat.py#L17)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `document_id` | `int` | `无默认值` |
| `filename` | `str` | `无默认值` |
| `chunk_index` | `int` | `无默认值` |
| `content` | `str` | `无默认值` |
| `score` | `Optional[float]` | `None` |

**[ChatResponse](../backend/app/schemas/chat.py#L25)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `answer` | `str` | `无默认值` |
| `sources` | `List[ChatSourceItem]` | `无默认值` |
| `model` | `str` | `无默认值` |
| `provider` | `str` | `无默认值` |
| `answer_path` | `Optional[Literal['rag', 'fulltext_direct', 'fulltext_hierarchical', 'agent']]` | `None` |
| `expert` | `Optional[Literal['basic', 'academic']]` | `None` |

#### `backend/app/schemas/chunking.py` 字段表

**[ChunkItem](../backend/app/schemas/chunking.py#L4)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `index` | `int` | `无默认值` |
| `text` | `str` | `无默认值` |
| `token_count` | `int` | `无默认值` |
| `start_index` | `int` | `无默认值` |
| `end_index` | `int` | `无默认值` |

**[ChunkRequest](../backend/app/schemas/chunking.py#L12)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `filename` | `str` | `无默认值` |
| `content` | `str` | `无默认值` |
| `chunk_size` | `int` | `Field(default=512, ge=20, le=8192)` |

**[ChunkResponse](../backend/app/schemas/chunking.py#L18)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `success` | `bool` | `True` |
| `filename` | `str` | `无默认值` |
| `total_chunks` | `int` | `无默认值` |
| `total_characters` | `int` | `无默认值` |
| `chunks` | `list[ChunkItem]` | `无默认值` |

#### `backend/app/schemas/collection.py` 字段表

**[CollectionCreateRequest](../backend/app/schemas/collection.py#L5)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `title` | `str` | `Field(min_length=1, max_length=200)` |

字段校验方法：`title_must_not_be_blank`。

**[CollectionUpdateRequest](../backend/app/schemas/collection.py#L16)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `title` | `str \| None` | `Field(default=None, min_length=1, max_length=200)` |

字段校验方法：`title_must_not_be_blank`。

**[CollectionProjectRequest](../backend/app/schemas/collection.py#L29)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `project_id` | `int` | `无默认值` |

**[CollectionResponse](../backend/app/schemas/collection.py#L33)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `title` | `str` | `无默认值` |
| `project_ids` | `list[int]` | `无默认值` |
| `created_at` | `datetime` | `无默认值` |
| `updated_at` | `datetime` | `无默认值` |

#### `backend/app/schemas/concept.py` 字段表

**[ConceptResponse](../backend/app/schemas/concept.py#L6)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `name` | `str` | `无默认值` |
| `description` | `str` | `无默认值` |
| `chunk_count` | `int` | `无默认值` |
| `document_ids` | `list[int]` | `无默认值` |
| `topic_id` | `Optional[int]` | `None` |
| `parent_id` | `Optional[int]` | `None` |
| `position` | `int` | `0` |
| `created_at` | `datetime` | `无默认值` |
| `updated_at` | `datetime` | `无默认值` |

**[ConceptTopicResponse](../backend/app/schemas/concept.py#L20)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `name` | `str` | `无默认值` |
| `position` | `int` | `无默认值` |
| `created_at` | `datetime` | `无默认值` |

**[ConceptTreeResponse](../backend/app/schemas/concept.py#L28)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `topics` | `list[ConceptTopicResponse]` | `无默认值` |
| `concepts` | `list[ConceptResponse]` | `无默认值` |

**[ConceptChunkResponse](../backend/app/schemas/concept.py#L33)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `document_id` | `int` | `无默认值` |
| `filename` | `str` | `无默认值` |
| `chunk_index` | `int` | `无默认值` |
| `content` | `str` | `无默认值` |
| `token_count` | `int` | `无默认值` |

#### `backend/app/schemas/document.py` 字段表

**[DocumentResponse](../backend/app/schemas/document.py#L6)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `user_id` | `int` | `无默认值` |
| `filename` | `str` | `无默认值` |
| `file_size` | `int` | `无默认值` |
| `content_type` | `str` | `无默认值` |
| `storage_key` | `str` | `无默认值` |
| `total_chunks` | `int` | `无默认值` |
| `status` | `str` | `无默认值` |
| `processing_stage` | `Optional[str]` | `'completed'` |
| `error_message` | `Optional[str]` | `None` |
| `summary` | `Optional[str]` | `None` |
| `category` | `str` | `'requirements'` |
| `deleted_at` | `Optional[datetime]` | `None` |
| `created_at` | `datetime` | `无默认值` |
| `updated_at` | `datetime` | `无默认值` |

**[DocumentChunkResponse](../backend/app/schemas/document.py#L23)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `document_id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `chunk_index` | `int` | `无默认值` |
| `content` | `str` | `无默认值` |
| `token_count` | `int` | `无默认值` |
| `summary` | `Optional[str]` | `None` |
| `created_at` | `datetime` | `无默认值` |

**[DocumentUploadResponse](../backend/app/schemas/document.py#L34)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `success` | `bool` | `无默认值` |
| `document` | `DocumentResponse` | `无默认值` |
| `total_chunks` | `int` | `无默认值` |
| `total_characters` | `int` | `无默认值` |

#### `backend/app/schemas/preprocessing.py` 字段表

**[PreprocessorToolResponse](../backend/app/schemas/preprocessing.py#L4)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `str` | `无默认值` |
| `label` | `str` | `无默认值` |
| `description` | `str` | `无默认值` |
| `available` | `bool` | `无默认值` |
| `status_message` | `str` | `''` |

**[PreprocessorFileTypeResponse](../backend/app/schemas/preprocessing.py#L12)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `str` | `无默认值` |
| `label` | `str` | `无默认值` |
| `extensions` | `list[str]` | `无默认值` |
| `default_tool` | `str` | `无默认值` |
| `selected_tool` | `str` | `无默认值` |
| `tools` | `list[PreprocessorToolResponse]` | `无默认值` |

**[PreprocessorSettingsResponse](../backend/app/schemas/preprocessing.py#L21)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `file_types` | `list[PreprocessorFileTypeResponse]` | `无默认值` |

**[PreprocessorChoiceRequest](../backend/app/schemas/preprocessing.py#L25)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `tool` | `str` | `Field(min_length=1, max_length=50)` |

**[PreprocessorChoiceResponse](../backend/app/schemas/preprocessing.py#L29)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `file_type` | `str` | `无默认值` |
| `selected_tool` | `str` | `无默认值` |

#### `backend/app/schemas/project.py` 字段表

**[ProjectCreateRequest](../backend/app/schemas/project.py#L8)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `title` | `str` | `Field(min_length=1, max_length=200)` |
| `expert` | `Expert` | `'basic'` |

字段校验方法：`title_must_not_be_blank`。

**[ProjectUpdateRequest](../backend/app/schemas/project.py#L20)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `title` | `str \| None` | `Field(default=None, min_length=1, max_length=200)` |
| `expert` | `Expert \| None` | `None` |
| `is_pinned` | `bool \| None` | `None` |
| `is_archived` | `bool \| None` | `None` |

字段校验方法：`title_must_not_be_blank`。

**[ProjectResponse](../backend/app/schemas/project.py#L36)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `title` | `str` | `无默认值` |
| `expert` | `Expert` | `无默认值` |
| `is_pinned` | `bool` | `无默认值` |
| `is_archived` | `bool` | `无默认值` |
| `created_at` | `datetime` | `无默认值` |
| `updated_at` | `datetime` | `无默认值` |

#### `backend/app/schemas/retrieval.py` 字段表

**[RetrievalQueryRequest](../backend/app/schemas/retrieval.py#L5)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `query` | `str` | `Field(..., description='User query text')` |
| `top_k` | `int` | `Field(5, ge=1, le=50, description='Number of top chunks to retrieve')` |
| `rrf_k` | `int` | `Field(60, ge=1, le=200, description='RRF rank constant k (default 60)')` |
| `dense_weight` | `float` | `Field(1.0, ge=0.0, description='Weight factor for vector search')` |
| `sparse_weight` | `float` | `Field(1.0, ge=0.0, description='Weight factor for keyword FTS search')` |
| `mode` | `str` | `Field('hybrid', description='Retrieval mode: hybrid, dense, or sparse')` |

**[RetrievedChunk](../backend/app/schemas/retrieval.py#L14)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `document_id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `filename` | `str` | `无默认值` |
| `chunk_index` | `int` | `无默认值` |
| `content` | `str` | `无默认值` |
| `token_count` | `int` | `无默认值` |
| `document_summary` | `Optional[str]` | `None` |
| `dense_rank` | `Optional[int]` | `None` |
| `dense_distance` | `Optional[float]` | `None` |
| `sparse_rank` | `Optional[int]` | `None` |
| `sparse_score` | `Optional[float]` | `None` |
| `rrf_score` | `float` | `无默认值` |
| `match_sources` | `List[str]` | `Field(default_factory=list)` |

**[RetrievalResponse](../backend/app/schemas/retrieval.py#L31)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `success` | `bool` | `无默认值` |
| `query` | `str` | `无默认值` |
| `mode` | `str` | `无默认值` |
| `total_retrieved` | `int` | `无默认值` |
| `chunks` | `List[RetrievedChunk]` | `无默认值` |

#### `backend/app/schemas/settings.py` 字段表

**[SettingsResponse](../backend/app/schemas/settings.py#L5)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `user_id` | `int` | `无默认值` |
| `embedding_provider` | `str` | `无默认值` |
| `embedding_base_url` | `str` | `无默认值` |
| `embedding_model` | `str` | `无默认值` |
| `embedding_dimension` | `int` | `无默认值` |
| `embedding_api_key` | `str` | `''` |
| `chat_provider` | `str` | `'ollama'` |
| `chat_base_url` | `str` | `'http://localhost:11434'` |
| `chat_model` | `str` | `'llama3.2'` |
| `chat_api_key` | `str` | `''` |
| `created_at` | `datetime` | `无默认值` |
| `updated_at` | `datetime` | `无默认值` |

**[SettingsUpdateRequest](../backend/app/schemas/settings.py#L20)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `embedding_provider` | `str` | `Field(default='ollama', max_length=50)` |
| `embedding_base_url` | `str` | `Field(default='http://localhost:11434', max_length=500)` |
| `embedding_model` | `str` | `Field(min_length=1, max_length=100)` |
| `embedding_dimension` | `int` | `Field(ge=1, le=16384)` |
| `embedding_api_key` | `str` | `Field(default='', max_length=500)` |
| `chat_provider` | `str` | `Field(default='ollama', max_length=50)` |
| `chat_base_url` | `str` | `Field(default='http://localhost:11434', max_length=500)` |
| `chat_model` | `str` | `Field(default='llama3.2', max_length=100)` |
| `chat_api_key` | `str` | `Field(default='', max_length=500)` |

字段校验方法：`validate_url`、`validate_model_name`。

**[TestEmbeddingRequest](../backend/app/schemas/settings.py#L48)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `provider` | `str` | `Field(default='ollama')` |
| `base_url` | `str` | `Field(default='http://localhost:11434')` |
| `model` | `str` | `Field(min_length=1)` |
| `dimension` | `int` | `Field(default=768, ge=1)` |
| `api_key` | `str` | `Field(default='')` |
| `test_prompt` | `str \| None` | `Field(default='Knowledge Hub vector search test query')` |

**[TestChatRequest](../backend/app/schemas/settings.py#L57)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `provider` | `str` | `Field(default='ollama')` |
| `base_url` | `str` | `Field(default='http://localhost:11434')` |
| `model` | `str` | `Field(min_length=1)` |
| `prompt` | `str` | `Field(default='Respond with a short greeting and confirm Knowledge Hub LLM is connected.')` |
| `api_key` | `str` | `Field(default='')` |

#### `backend/app/schemas/study.py` 字段表

**[StudyGenerateRequest](../backend/app/schemas/study.py#L13)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `kind` | `StudyKind` | `无默认值` |
| `concept_ids` | `Optional[list[RowId]]` | `Field(default=None, max_length=MAX_CONCEPTS_PER_REQUEST)` |
| `count` | `int` | `Field(default=5, ge=1, le=20)` |

**[StudySource](../backend/app/schemas/study.py#L19)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `chunk_id` | `int` | `无默认值` |
| `document_id` | `int` | `无默认值` |
| `filename` | `str` | `无默认值` |
| `chunk_index` | `int` | `无默认值` |
| `content` | `str` | `无默认值` |

**[StudyItemStats](../backend/app/schemas/study.py#L27)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `attempts` | `int` | `无默认值` |
| `correct` | `int` | `无默认值` |
| `last_correct` | `Optional[bool]` | `None` |
| `last_attempt_at` | `Optional[datetime]` | `None` |

**[StudyItemResponse](../backend/app/schemas/study.py#L34)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `id` | `int` | `无默认值` |
| `project_id` | `int` | `无默认值` |
| `concept_id` | `int` | `无默认值` |
| `concept_name` | `str` | `无默认值` |
| `kind` | `StudyKind` | `无默认值` |
| `payload` | `dict` | `无默认值` |
| `sources` | `list[StudySource]` | `无默认值` |
| `stats` | `StudyItemStats` | `无默认值` |
| `starred` | `bool` | `False` |
| `mistake` | `bool` | `False` |
| `verified` | `bool` | `False` |
| `verification` | `str` | `''` |
| `created_at` | `datetime` | `无默认值` |

**[StudyGenerateResponse](../backend/app/schemas/study.py#L50)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `items` | `list[StudyItemResponse]` | `无默认值` |
| `dropped` | `int` | `0` |
| `checked` | `bool` | `True` |

**[ConceptReviewRequest](../backend/app/schemas/study.py#L56)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `force` | `bool` | `False` |

**[ConceptReviewResponse](../backend/app/schemas/study.py#L60)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `concept_id` | `int` | `无默认值` |
| `text` | `str` | `无默认值` |
| `based_on` | `int` | `无默认值` |
| `wrong_count` | `int` | `无默认值` |
| `created_at` | `datetime` | `无默认值` |

**[StudyItemUpdateRequest](../backend/app/schemas/study.py#L68)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `starred` | `Optional[bool]` | `None` |
| `mistake` | `Optional[bool]` | `None` |

**[StudyAttemptRequest](../backend/app/schemas/study.py#L73)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `selected` | `Optional[int]` | `None` |
| `rating` | `Optional[FlashcardRating]` | `None` |

**[StudyAttemptResponse](../backend/app/schemas/study.py#L78)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `correct` | `bool` | `无默认值` |
| `answer` | `Optional[int]` | `None` |
| `explanation` | `Optional[str]` | `None` |
| `item` | `StudyItemResponse` | `无默认值` |

**[ConceptProgressResponse](../backend/app/schemas/study.py#L85)**，父类：`BaseModel`

| 字段 | 类型 | 默认值 / 约束 |
|---|---|---|
| `concept_id` | `int` | `无默认值` |
| `name` | `str` | `无默认值` |
| `chunk_count` | `int` | `无默认值` |
| `flashcards` | `int` | `无默认值` |
| `quizzes` | `int` | `无默认值` |
| `attempts` | `int` | `无默认值` |
| `correct` | `int` | `无默认值` |
| `mastery` | `Optional[float]` | `None` |
| `last_attempt_at` | `Optional[datetime]` | `None` |

### 12.4 数据库完整建表字段

以下摘自 init.sql 的 CREATE TABLE 段，保留类型、默认值和外键/唯一约束。启动时的兼容 ALTER 和索引定义仍应查 database.py 与 init.sql；这份摘录不是另一份可独立维护的迁移文件。

<details>
<summary>users</summary>

```sql
CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL,
    email VARCHAR(320),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    phone VARCHAR(30),
    birthday DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>auth_tokens</summary>

```sql
CREATE TABLE IF NOT EXISTS auth_tokens (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    purpose VARCHAR(30) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>projects</summary>

```sql
CREATE TABLE IF NOT EXISTS projects (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    expert VARCHAR(20) NOT NULL DEFAULT 'basic',
    is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>collections</summary>

```sql
CREATE TABLE IF NOT EXISTS collections (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>collection_projects</summary>

```sql
CREATE TABLE IF NOT EXISTS collection_projects (
    collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (collection_id, project_id)
);
```

</details>

<details>
<summary>user_settings</summary>

```sql
CREATE TABLE IF NOT EXISTS user_settings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    embedding_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
    embedding_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
    embedding_model VARCHAR(100) NOT NULL DEFAULT 'nomic-embed-text',
    embedding_dimension INT NOT NULL DEFAULT 768,
    embedding_api_key TEXT NOT NULL DEFAULT '',
    chat_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
    chat_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
    chat_model VARCHAR(100) NOT NULL DEFAULT 'llama3.2',
    chat_api_key TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>user_preprocessor_settings</summary>

```sql
CREATE TABLE IF NOT EXISTS user_preprocessor_settings (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_type VARCHAR(30) NOT NULL,
    tool VARCHAR(50) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, file_type)
);
```

</details>

<details>
<summary>project_documents</summary>

```sql
CREATE TABLE IF NOT EXISTS project_documents (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    file_size BIGINT NOT NULL DEFAULT 0,
    content_type VARCHAR(100) NOT NULL DEFAULT 'text/markdown',
    storage_key TEXT NOT NULL,
    total_chunks INT NOT NULL DEFAULT 0,
    status VARCHAR(50) NOT NULL DEFAULT 'ready',
    processing_stage VARCHAR(50) NOT NULL DEFAULT 'completed',
    error_message TEXT,
    summary TEXT,
    category VARCHAR(20) NOT NULL DEFAULT 'requirements' CHECK (category IN ('requirements', 'supporting')),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>document_chunks</summary>

```sql
CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    token_count INT NOT NULL DEFAULT 0,
    embedding vector,
    summary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>concept_topics</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_topics (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>concepts</summary>

```sql
CREATE TABLE IF NOT EXISTS concepts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    name_key VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    embedding vector,
    topic_id BIGINT REFERENCES concept_topics(id) ON DELETE SET NULL,
    parent_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (project_id, name_key)
);
```

</details>

<details>
<summary>concept_chunks</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_chunks (
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    PRIMARY KEY (concept_id, chunk_id)
);
```

</details>

<details>
<summary>study_items</summary>

```sql
CREATE TABLE IF NOT EXISTS study_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('flashcard', 'quiz')),
    payload JSONB NOT NULL,
    starred BOOLEAN NOT NULL DEFAULT FALSE,
    mistake BOOLEAN NOT NULL DEFAULT FALSE,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    verification TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>study_item_sources</summary>

```sql
CREATE TABLE IF NOT EXISTS study_item_sources (
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, chunk_id)
);
```

</details>

<details>
<summary>study_attempts</summary>

```sql
CREATE TABLE IF NOT EXISTS study_attempts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    correct BOOLEAN NOT NULL,
    response JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>concept_reviews</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_reviews (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    based_on INT NOT NULL DEFAULT 0,
    wrong_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>document_fulltexts</summary>

```sql
CREATE TABLE IF NOT EXISTS document_fulltexts (
    document_id BIGINT PRIMARY KEY REFERENCES project_documents(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    markdown TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    completeness TEXT NOT NULL CHECK (completeness IN ('complete', 'partial', 'unknown')),
    tool TEXT NOT NULL,
    notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_ranges JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

### 12.5 应用函数与类索引

列出应用模块顶层函数、类与类方法，签名保留参数和返回类型，链接指向定义行。内部闭包不重复列出，工具实际行为已在正文解释。下划线前缀表示内部辅助，不建议作为跨模块稳定 API。

<details>
<summary>backend/app/agents/config.py</summary>

- [enabled](../backend/app/agents/config.py#L8)：`enabled() -> bool`
- 类 [AgentConfig](../backend/app/agents/config.py#L16)，父类：`object`。
- [AgentConfig.load](../backend/app/agents/config.py#L27)：`AgentConfig.load(cls)`

</details>

<details>
<summary>backend/app/agents/context.py</summary>

- 类 [AgentContext](../backend/app/agents/context.py#L14)，父类：`object`。
- [AgentContext.check](../backend/app/agents/context.py#L30)：`AgentContext.check(self)`
- [AgentContext.authorize](../backend/app/agents/context.py#L39)：`AgentContext.authorize(self)`
- [AgentContext.document](../backend/app/agents/context.py#L45)：`AgentContext.document(self, document_id)`
- [AgentContext.remember](../backend/app/agents/context.py#L58)：`AgentContext.remember(self, sources)`
- [AgentContext.validate_sources](../backend/app/agents/context.py#L63)：`AgentContext.validate_sources(self)`
- [AgentContext.charge](../backend/app/agents/context.py#L72)：`AgentContext.charge(self, messages, limits, tools=None)`
- [AgentContext.source](../backend/app/agents/context.py#L89)：`AgentContext.source(self, row, filename=None)`

</details>

<details>
<summary>backend/app/agents/experts/base.py</summary>

- 类 [Expert](../backend/app/agents/experts/base.py#L6)，父类：`object`。

</details>

<details>
<summary>backend/app/agents/graph.py</summary>

- [build_agent](../backend/app/agents/graph.py#L13)：`build_agent(ctx: AgentContext, tools: dict[str, Tool], model=None)`

</details>

<details>
<summary>backend/app/agents/model.py</summary>

- [parse_completion](../backend/app/agents/model.py#L8)：`parse_completion(payload, provider)`
- [wire_messages](../backend/app/agents/model.py#L52)：`wire_messages(messages, provider)`
- [invoke_model](../backend/app/agents/model.py#L70)：`invoke_model(ctx, messages, tools)`

</details>

<details>
<summary>backend/app/agents/nodes.py</summary>

- [call_model](../backend/app/agents/nodes.py#L15)：`call_model(state: AgentState, *, ctx: AgentContext, schemas: list[dict], model) -> dict`
- [execute_tools](../backend/app/agents/nodes.py#L23)：`execute_tools(state: AgentState, *, ctx: AgentContext, tools: dict[str, Tool]) -> dict`
- [next_step](../backend/app/agents/nodes.py#L53)：`next_step(state: AgentState) -> str`

</details>

<details>
<summary>backend/app/agents/runtime.py</summary>

- [execute_agent_chat](../backend/app/agents/runtime.py#L17)：`execute_agent_chat(project_id, user_id, query, history=None, top_k=4, mode='hybrid')`

</details>

<details>
<summary>backend/app/agents/state.py</summary>

- 类 [AgentState](../backend/app/agents/state.py#L5)，父类：`TypedDict`。

</details>

<details>
<summary>backend/app/agents/tools/academic.py</summary>

- 类 [Concept](../backend/app/agents/tools/academic.py#L13)，父类：`Arguments`。
- 类 [Practice](../backend/app/agents/tools/academic.py#L17)，父类：`Arguments`。
- [academic_tools](../backend/app/agents/tools/academic.py#L23)：`academic_tools(ctx: AgentContext) -> list[Tool]`

</details>

<details>
<summary>backend/app/agents/tools/base.py</summary>

- 类 [Arguments](../backend/app/agents/tools/base.py#L10)，父类：`BaseModel`。
- 类 [Page](../backend/app/agents/tools/base.py#L14)，父类：`Arguments`。
- 类 [Tool](../backend/app/agents/tools/base.py#L20)，父类：`object`。
- [Tool.schema](../backend/app/agents/tools/base.py#L26)：`Tool.schema(self)`
- [page](../backend/app/agents/tools/base.py#L31)：`page(rows: list[dict], args: Page) -> dict`
- [sources_result](../backend/app/agents/tools/base.py#L37)：`sources_result(ctx: AgentContext, rows: list[dict]) -> list[dict]`

</details>

<details>
<summary>backend/app/agents/tools/documents.py</summary>

- 类 [Search](../backend/app/agents/tools/documents.py#L13)，父类：`Arguments`。
- 类 [Document](../backend/app/agents/tools/documents.py#L19)，父类：`Arguments`。
- 类 [Passages](../backend/app/agents/tools/documents.py#L23)，父类：`Document`。
- 类 [Analyze](../backend/app/agents/tools/documents.py#L28)，父类：`Document`。
- [document_tools](../backend/app/agents/tools/documents.py#L32)：`document_tools(ctx: AgentContext) -> list[Tool]`

</details>

<details>
<summary>backend/app/agents/tools/registry.py</summary>

- [make_tools](../backend/app/agents/tools/registry.py#L9)：`make_tools(ctx: AgentContext, expert: Expert) -> dict[str, Tool]`

</details>

<details>
<summary>backend/app/auth.py</summary>

- [hash_password](../backend/app/auth.py#L13)：`hash_password(password: str) -> str`
- [verify_password](../backend/app/auth.py#L17)：`verify_password(password: str, encoded_hash: str) -> bool`
- [create_access_token](../backend/app/auth.py#L21)：`create_access_token(user_id: int, remember: bool) -> tuple[str, int]`
- [decode_access_token](../backend/app/auth.py#L33)：`decode_access_token(token: str) -> int \| None`

</details>

<details>
<summary>backend/app/core/document_chat.py</summary>

- [feature_enabled](../backend/app/core/document_chat.py#L7)：`feature_enabled(name: str) -> bool`
- 类 [ModelLimits](../backend/app/core/document_chat.py#L15)，父类：`object`。
- [model_limits](../backend/app/core/document_chat.py#L22)：`model_limits(settings: dict) -> ModelLimits`
- [input_units](../backend/app/core/document_chat.py#L40)：`input_units(messages: list[dict]) -> int`
- [fits_budget](../backend/app/core/document_chat.py#L46)：`fits_budget(messages: list[dict], limits: ModelLimits) -> bool`

</details>

<details>
<summary>backend/app/core/document_hierarchy.py</summary>

- [number](../backend/app/core/document_hierarchy.py#L10)：`number(name, default, low, high, kind=int)`
- 类 [HierarchyConfig](../backend/app/core/document_hierarchy.py#L21)，父类：`object`。
- [HierarchyConfig.load](../backend/app/core/document_hierarchy.py#L34)：`HierarchyConfig.load(cls)`
- 类 [JobBudget](../backend/app/core/document_hierarchy.py#L50)，父类：`object`。
- [JobBudget.__init__](../backend/app/core/document_hierarchy.py#L51)：`JobBudget.__init__(self, config, active=True)`
- [JobBudget.remaining](../backend/app/core/document_hierarchy.py#L59)：`JobBudget.remaining(self)`
- [JobBudget.check_plan](../backend/app/core/document_hierarchy.py#L65)：`JobBudget.check_plan(self, calls, inputs, outputs)`
- [JobBudget.charge](../backend/app/core/document_hierarchy.py#L72)：`JobBudget.charge(self, messages, limits)`
- [JobBudget.check_capacity](../backend/app/core/document_hierarchy.py#L85)：`JobBudget.check_capacity(self, calls, inputs, outputs)`

</details>

<details>
<summary>backend/app/core/endpoints.py</summary>

- [openai_compatible_url](../backend/app/core/endpoints.py#L4)：`openai_compatible_url(base_url: str, resource: str) -> str`

</details>

<details>
<summary>backend/app/core/security.py</summary>

- [get_ssl_context](../backend/app/core/security.py#L5)：`get_ssl_context() -> ssl.SSLContext`
- [validate_password_strength](../backend/app/core/security.py#L31)：`validate_password_strength(value: str) -> str`

</details>

<details>
<summary>backend/app/core/upload_limit.py</summary>

- 类 [RequestSizeLimit](../backend/app/core/upload_limit.py#L11)，父类：`object`。
- [RequestSizeLimit.__init__](../backend/app/core/upload_limit.py#L12)：`RequestSizeLimit.__init__(self, app: ASGIApp, max_bytes: int=MAX_REQUEST_BYTES, detail: str=TOO_LARGE_DETAIL) -> None`
- [RequestSizeLimit.__call__](../backend/app/core/upload_limit.py#L17)：`RequestSizeLimit.__call__(self, scope: Scope, receive: Receive, send: Send) -> None`（async）

</details>

<details>
<summary>backend/app/database.py</summary>

- [connect](../backend/app/database.py#L10)：`connect() -> psycopg.Connection`
- [initialize_database](../backend/app/database.py#L38)：`initialize_database() -> None`
- [find_user_by_id](../backend/app/database.py#L332)：`find_user_by_id(user_id: int) -> dict \| None`
- [find_user_by_email](../backend/app/database.py#L341)：`find_user_by_email(email: str) -> dict \| None`
- [create_user](../backend/app/database.py#L350)：`create_user(username: str, email: str, password_hash: str) -> dict`
- [update_profile](../backend/app/database.py#L360)：`update_profile(user_id: int, username: str, phone: str \| None, birthday) -> dict \| None`
- [verify_user](../backend/app/database.py#L371)：`verify_user(user_id: int) -> None`
- [update_password](../backend/app/database.py#L376)：`update_password(user_id: int, password_hash: str) -> None`
- [list_projects](../backend/app/database.py#L387)：`list_projects(user_id: int) -> list[dict]`
- [find_project_by_id](../backend/app/database.py#L398)：`find_project_by_id(project_id: int, user_id: int) -> dict \| None`
- [create_project](../backend/app/database.py#L408)：`create_project(user_id: int, title: str, expert: str='basic') -> dict`
- [update_project](../backend/app/database.py#L418)：`update_project(project_id: int, user_id: int, title: str \| None, is_pinned: bool \| None, is_archived: bool \| None, expert: str \| None=None) -> dict \| None`
- [delete_project](../backend/app/database.py#L440)：`delete_project(project_id: int, user_id: int) -> bool`
- [list_collections](../backend/app/database.py#L454)：`list_collections(user_id: int) -> list[dict]`
- [find_collection_by_id](../backend/app/database.py#L467)：`find_collection_by_id(collection_id: int, user_id: int) -> dict \| None`
- [create_collection](../backend/app/database.py#L479)：`create_collection(user_id: int, title: str) -> dict`
- [update_collection](../backend/app/database.py#L490)：`update_collection(collection_id: int, user_id: int, title: str \| None) -> dict \| None`
- [delete_collection](../backend/app/database.py#L502)：`delete_collection(collection_id: int, user_id: int) -> bool`
- [add_project_to_collection](../backend/app/database.py#L511)：`add_project_to_collection(collection_id: int, project_id: int, user_id: int) -> bool`
- [remove_project_from_collection](../backend/app/database.py#L533)：`remove_project_from_collection(collection_id: int, project_id: int, user_id: int) -> bool`
- [get_user_settings](../backend/app/database.py#L552)：`get_user_settings(user_id: int) -> dict`
- [update_user_settings](../backend/app/database.py#L574)：`update_user_settings(user_id: int, embedding_provider: str, embedding_base_url: str, embedding_model: str, embedding_dimension: int, embedding_api_key: str='', chat_provider: str='ollama', chat_base_url: str='http://localhost:11434', chat_model: str='llama3.2', chat_api_key: str='') -> dict`
- [get_preprocessor_choices](../backend/app/database.py#L622)：`get_preprocessor_choices(user_id: int) -> dict[str, str]`
- [set_preprocessor_choice](../backend/app/database.py#L631)：`set_preprocessor_choice(user_id: int, file_type: str, tool: str) -> None`
- [create_project_document](../backend/app/database.py#L643)：`create_project_document(project_id: int, user_id: int, filename: str, file_size: int, content_type: str, storage_key: str, total_chunks: int=0, status: str='ready', processing_stage: str='completed', error_message: str \| None=None, summary: str \| None=None) -> dict`
- [list_project_documents](../backend/app/database.py#L681)：`list_project_documents(project_id: int, user_id: int) -> list[dict]`
- [get_project_document](../backend/app/database.py#L695)：`get_project_document(document_id: int, user_id: int) -> dict \| None`
- [update_project_document_status](../backend/app/database.py#L708)：`update_project_document_status(document_id: int, total_chunks: int, status: str, processing_stage: str \| None=None, error_message: str \| None=None, summary: str \| None=None) -> dict \| None`
- [fail_unfinished_documents](../backend/app/database.py#L742)：`fail_unfinished_documents(error_message: str, document_id: int \| None=None) -> list[int]`
- [restart_failed_document](../backend/app/database.py#L755)：`restart_failed_document(document_id: int) -> dict \| None`
- [delete_project_document](../backend/app/database.py#L774)：`delete_project_document(document_id: int, user_id: int) -> dict \| None`
- [save_document_chunks](../backend/app/database.py#L794)：`save_document_chunks(document_id: int, project_id: int, chunks: list[dict]) -> list[int]`
- [_vector_literal](../backend/app/database.py#L826)：`_vector_literal(embedding) -> str \| None`
- [_lock_project](../backend/app/database.py#L832)：`_lock_project(connection, project_id: int) -> None`
- [_prune_ungrounded_study_data](../backend/app/database.py#L836)：`_prune_ungrounded_study_data(connection, project_id: int) -> None`
- [save_document_concepts](../backend/app/database.py#L857)：`save_document_concepts(project_id: int, document_id: int, concepts: list[dict]) -> None`
- [list_project_concepts](../backend/app/database.py#L888)：`list_project_concepts(project_id: int, user_id: int) -> list[dict]`
- [list_concept_topics](../backend/app/database.py#L907)：`list_concept_topics(project_id: int, user_id: int) -> list[dict]`
- [count_processing_documents](../backend/app/database.py#L919)：`count_processing_documents(project_id: int) -> int`
- [count_unsorted_concepts](../backend/app/database.py#L927)：`count_unsorted_concepts(project_id: int) -> int`
- [replace_concept_tree](../backend/app/database.py#L938)：`replace_concept_tree(project_id: int, topics: list[dict]) -> None`
- [find_concept](../backend/app/database.py#L956)：`find_concept(concept_id: int, project_id: int, user_id: int) -> dict \| None`
- [get_concept_chunks](../backend/app/database.py#L967)：`get_concept_chunks(concept_id: int, project_id: int, user_id: int) -> list[dict]`
- [select_study_concepts](../backend/app/database.py#L982)：`select_study_concepts(project_id: int, user_id: int, concept_ids: list[int]) -> list[dict]`
- [get_concept_passages](../backend/app/database.py#L994)：`get_concept_passages(project_id: int, concept_ids: list[int], limit_per_concept: int) -> dict[int, list[dict]]`
- [list_study_texts](../backend/app/database.py#L1013)：`list_study_texts(project_id: int, concept_ids: list[int], kind: str, limit_per_concept: int) -> dict[int, list[str]]`
- [create_study_items](../backend/app/database.py#L1031)：`create_study_items(project_id: int, kind: str, items: list[dict]) -> list[int]`
- [list_study_items](../backend/app/database.py#L1057)：`list_study_items(project_id: int, user_id: int, kind: str \| None=None, concept_id: int \| None=None, item_ids: list[int] \| None=None) -> list[dict]`
- [get_study_item](../backend/app/database.py#L1101)：`get_study_item(item_id: int, project_id: int, user_id: int) -> dict \| None`
- [update_study_item_flags](../backend/app/database.py#L1106)：`update_study_item_flags(item_id: int, project_id: int, user_id: int, starred: bool \| None, mistake: bool \| None) -> bool`
- [delete_study_item](../backend/app/database.py#L1121)：`delete_study_item(item_id: int, project_id: int, user_id: int) -> bool`
- [record_study_attempt](../backend/app/database.py#L1133)：`record_study_attempt(item_id: int, user_id: int, correct: bool, response: dict) -> dict`
- [list_wrong_attempts](../backend/app/database.py#L1143)：`list_wrong_attempts(concept_id: int, project_id: int, user_id: int, limit: int) -> list[dict]`
- [count_concept_attempts](../backend/app/database.py#L1156)：`count_concept_attempts(concept_id: int, user_id: int) -> int`
- [get_concept_review](../backend/app/database.py#L1167)：`get_concept_review(concept_id: int, user_id: int) -> dict \| None`
- [save_concept_review](../backend/app/database.py#L1179)：`save_concept_review(concept_id: int, user_id: int, text: str, based_on: int, wrong_count: int) -> dict`
- [study_progress](../backend/app/database.py#L1189)：`study_progress(project_id: int, user_id: int) -> list[dict]`
- [get_document_chunks](../backend/app/database.py#L1215)：`get_document_chunks(document_id: int, user_id: int) -> list[dict]`
- [search_project_chunks](../backend/app/database.py#L1229)：`search_project_chunks(project_id: int, user_id: int, query_vector: list[float], limit: int=5) -> list[dict]`
- [hybrid_search_chunks](../backend/app/database.py#L1254)：`hybrid_search_chunks(project_id: int, user_id: int, query_text: str, query_vector: list[float] \| None=None, limit: int=5, rrf_k: int=60, dense_weight: float=1.0, sparse_weight: float=1.0, document_ids: list[int] \| None=None) -> list[dict]`

</details>

<details>
<summary>backend/app/dependencies.py</summary>

- [public_user](../backend/app/dependencies.py#L8)：`public_user(user: dict) -> UserResponse`
- [current_user](../backend/app/dependencies.py#L18)：`current_user(session: str \| None=Cookie(default=None, alias=COOKIE_NAME)) -> dict`

</details>

<details>
<summary>backend/app/main.py</summary>

- [lifespan](../backend/app/main.py#L57)：`lifespan(_: FastAPI)`（async）

</details>

<details>
<summary>backend/app/routers/auth.py</summary>

- [login](../backend/app/routers/auth.py#L28)：`login(payload: LoginRequest, response: Response) -> UserResponse`
- [register](../backend/app/routers/auth.py#L47)：`register(payload: RegisterRequest) -> dict[str, str]`
- [verify_email](../backend/app/routers/auth.py#L61)：`verify_email(payload: VerifyEmailRequest) -> dict[str, str]`
- [forgot_password](../backend/app/routers/auth.py#L69)：`forgot_password(payload: EmailRequest) -> dict[str, str]`
- [reset_password](../backend/app/routers/auth.py#L74)：`reset_password(payload: ResetPasswordRequest) -> dict[str, str]`
- [me](../backend/app/routers/auth.py#L83)：`me(user: dict=Depends(current_user)) -> UserResponse`
- [patch_me](../backend/app/routers/auth.py#L88)：`patch_me(payload: ProfileUpdateRequest, user: dict=Depends(current_user)) -> UserResponse`
- [logout](../backend/app/routers/auth.py#L96)：`logout(response: Response) -> None`

</details>

<details>
<summary>backend/app/routers/chat.py</summary>

- [_verify_project_access](../backend/app/routers/chat.py#L19)：`_verify_project_access(project_id: int, user_id: int)`
- [project_chat_query](../backend/app/routers/chat.py#L30)：`project_chat_query(project_id: int, request: Request, payload: ChatRequest, user: dict=Depends(current_user)) -> ChatResponse`（async）

</details>

<details>
<summary>backend/app/routers/chunking.py</summary>

- [chunk_document](../backend/app/routers/chunking.py#L12)：`chunk_document(request: ChunkRequest, user: dict=Depends(current_user)) -> ChunkResponse`
- [chunk_uploaded_file](../backend/app/routers/chunking.py#L34)：`chunk_uploaded_file(file: UploadFile=File(...), chunk_size: int=512, user: dict=Depends(current_user)) -> ChunkResponse`（async）

</details>

<details>
<summary>backend/app/routers/collections.py</summary>

- [get_collections](../backend/app/routers/collections.py#L24)：`get_collections(user: dict=Depends(current_user)) -> list[dict]`
- [post_collection](../backend/app/routers/collections.py#L29)：`post_collection(payload: CollectionCreateRequest, user: dict=Depends(current_user)) -> dict`
- [patch_collection](../backend/app/routers/collections.py#L34)：`patch_collection(collection_id: int, payload: CollectionUpdateRequest, user: dict=Depends(current_user)) -> dict`
- [remove_collection](../backend/app/routers/collections.py#L42)：`remove_collection(collection_id: int, user: dict=Depends(current_user)) -> None`
- [post_collection_project](../backend/app/routers/collections.py#L48)：`post_collection_project(collection_id: int, payload: CollectionProjectRequest, user: dict=Depends(current_user)) -> dict`
- [delete_collection_project](../backend/app/routers/collections.py#L57)：`delete_collection_project(collection_id: int, project_id: int, user: dict=Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/concepts.py</summary>

- [_verify_project_access](../backend/app/routers/concepts.py#L22)：`_verify_project_access(project_id: int, user_id: int)`
- [get_concepts](../backend/app/routers/concepts.py#L30)：`get_concepts(project_id: int, user: dict=Depends(current_user)) -> list[ConceptResponse]`
- [get_topics](../backend/app/routers/concepts.py#L36)：`get_topics(project_id: int, user: dict=Depends(current_user)) -> list[ConceptTopicResponse]`
- [organise](../backend/app/routers/concepts.py#L42)：`organise(project_id: int, user: dict=Depends(current_user)) -> ConceptTreeResponse`
- [get_concept_sources](../backend/app/routers/concepts.py#L56)：`get_concept_sources(project_id: int, concept_id: int, user: dict=Depends(current_user)) -> list[ConceptChunkResponse]`

</details>

<details>
<summary>backend/app/routers/documents.py</summary>

- [fail_interrupted_documents](../backend/app/routers/documents.py#L50)：`fail_interrupted_documents() -> None`
- [_storage_name](../backend/app/routers/documents.py#L56)：`_storage_name(filename: str) -> str`
- [_storage_unreachable](../backend/app/routers/documents.py#L60)：`_storage_unreachable(consequence: str) -> HTTPException`
- [_content_disposition](../backend/app/routers/documents.py#L67)：`_content_disposition(filename: str) -> str`
- [_verify_project_access](../backend/app/routers/documents.py#L74)：`_verify_project_access(project_id: int, user_id: int)`
- [_process_document_in_background](../backend/app/routers/documents.py#L84)：`_process_document_in_background(document_id: int, project_id: int, user_id: int, storage_key: str, filename: str, chunk_size: int=512)`
- [_organise_when_idle](../backend/app/routers/documents.py#L102)：`_organise_when_idle(project_id: int, user_id: int) -> None`
- [_process_document](../backend/app/routers/documents.py#L111)：`_process_document(document_id: int, project_id: int, user_id: int, storage_key: str, filename: str, chunk_size: int)`
- [get_documents](../backend/app/routers/documents.py#L307)：`get_documents(project_id: int, user: dict=Depends(current_user)) -> List[DocumentResponse]`
- [upload_document](../backend/app/routers/documents.py#L317)：`upload_document(project_id: int, background_tasks: BackgroundTasks, file: UploadFile=File(...), chunk_size: int=512, user: dict=Depends(current_user)) -> DocumentUploadResponse`
- [get_single_document](../backend/app/routers/documents.py#L378)：`get_single_document(project_id: int, document_id: int, user: dict=Depends(current_user)) -> DocumentResponse`
- [retry_document](../backend/app/routers/documents.py#L394)：`retry_document(project_id: int, document_id: int, background_tasks: BackgroundTasks, chunk_size: int=512, user: dict=Depends(current_user)) -> DocumentResponse`
- [get_chunks_for_document](../backend/app/routers/documents.py#L427)：`get_chunks_for_document(project_id: int, document_id: int, user: dict=Depends(current_user)) -> List[DocumentChunkResponse]`
- [download_document](../backend/app/routers/documents.py#L441)：`download_document(project_id: int, document_id: int, user: dict=Depends(current_user))`
- [remove_document](../backend/app/routers/documents.py#L470)：`remove_document(project_id: int, document_id: int, user: dict=Depends(current_user))`

</details>

<details>
<summary>backend/app/routers/health.py</summary>

- [health](../backend/app/routers/health.py#L12)：`health() -> dict[str, object]`

</details>

<details>
<summary>backend/app/routers/preprocessors.py</summary>

- [get_preprocessors](../backend/app/routers/preprocessors.py#L16)：`get_preprocessors(user: dict=Depends(current_user)) -> dict`
- [choose_preprocessor](../backend/app/routers/preprocessors.py#L21)：`choose_preprocessor(file_type: str, payload: PreprocessorChoiceRequest, user: dict=Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/projects.py</summary>

- [get_projects](../backend/app/routers/projects.py#L27)：`get_projects(user: dict=Depends(current_user)) -> list[dict]`
- [post_project](../backend/app/routers/projects.py#L32)：`post_project(payload: ProjectCreateRequest, user: dict=Depends(current_user)) -> dict`
- [get_project](../backend/app/routers/projects.py#L37)：`get_project(project_id: int, user: dict=Depends(current_user)) -> dict`
- [patch_project](../backend/app/routers/projects.py#L45)：`patch_project(project_id: int, payload: ProjectUpdateRequest, user: dict=Depends(current_user)) -> dict`
- [remove_project](../backend/app/routers/projects.py#L66)：`remove_project(project_id: int, user: dict=Depends(current_user)) -> None`

</details>

<details>
<summary>backend/app/routers/retrieval.py</summary>

- [_verify_project_access](../backend/app/routers/retrieval.py#L14)：`_verify_project_access(project_id: int, user_id: int)`
- [execute_hybrid_retrieval](../backend/app/routers/retrieval.py#L25)：`execute_hybrid_retrieval(project_id: int, payload: RetrievalQueryRequest, user: dict=Depends(current_user)) -> RetrievalResponse`

</details>

<details>
<summary>backend/app/routers/settings.py</summary>

- [get_settings](../backend/app/routers/settings.py#L17)：`get_settings(user: dict=Depends(current_user)) -> dict`
- [patch_settings](../backend/app/routers/settings.py#L22)：`patch_settings(payload: SettingsUpdateRequest, user: dict=Depends(current_user)) -> dict`
- [test_embedding](../backend/app/routers/settings.py#L38)：`test_embedding(payload: TestEmbeddingRequest, user: dict=Depends(current_user)) -> dict`
- [test_chat](../backend/app/routers/settings.py#L43)：`test_chat(payload: TestChatRequest, user: dict=Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/study.py</summary>

- [_verify_project_access](../backend/app/routers/study.py#L50)：`_verify_project_access(project_id: int, user_id: int)`
- [_item_response](../backend/app/routers/study.py#L57)：`_item_response(row: dict, reveal: bool=False) -> StudyItemResponse`
- [_require_item](../backend/app/routers/study.py#L81)：`_require_item(item_id: int, project_id: int, user_id: int) -> dict`
- [generate](../backend/app/routers/study.py#L89)：`generate(project_id: int, payload: StudyGenerateRequest, user: dict=Depends(current_user)) -> StudyGenerateResponse`
- [get_items](../backend/app/routers/study.py#L112)：`get_items(project_id: int, kind: Optional[StudyKind]=None, concept_id: Optional[int]=None, user: dict=Depends(current_user)) -> list[StudyItemResponse]`
- [update_item](../backend/app/routers/study.py#L123)：`update_item(project_id: int, item_id: ItemId, payload: StudyItemUpdateRequest, user: dict=Depends(current_user)) -> StudyItemResponse`
- [remove_item](../backend/app/routers/study.py#L138)：`remove_item(project_id: int, item_id: ItemId, user: dict=Depends(current_user))`
- [answer_item](../backend/app/routers/study.py#L146)：`answer_item(project_id: int, item_id: ItemId, payload: StudyAttemptRequest, user: dict=Depends(current_user)) -> StudyAttemptResponse`
- [get_progress](../backend/app/routers/study.py#L169)：`get_progress(project_id: int, user: dict=Depends(current_user)) -> list[ConceptProgressResponse]`
- [_review_response](../backend/app/routers/study.py#L190)：`_review_response(row: dict) -> ConceptReviewResponse`
- [get_review](../backend/app/routers/study.py#L201)：`get_review(project_id: int, concept_id: int, user: dict=Depends(current_user)) -> ConceptReviewResponse`
- [create_review](../backend/app/routers/study.py#L212)：`create_review(project_id: int, concept_id: int, payload: ConceptReviewRequest \| None=None, user: dict=Depends(current_user)) -> ConceptReviewResponse`

</details>

<details>
<summary>backend/app/schemas/auth.py</summary>

- 类 [LoginRequest](../backend/app/schemas/auth.py#L8)，父类：`BaseModel`。
- 类 [UserResponse](../backend/app/schemas/auth.py#L14)，父类：`BaseModel`。
- 类 [ProfileUpdateRequest](../backend/app/schemas/auth.py#L22)，父类：`BaseModel`。
- [ProfileUpdateRequest.username_must_not_be_blank](../backend/app/schemas/auth.py#L29)：`ProfileUpdateRequest.username_must_not_be_blank(cls, value: str) -> str`
- [ProfileUpdateRequest.phone_must_look_like_a_number](../backend/app/schemas/auth.py#L36)：`ProfileUpdateRequest.phone_must_look_like_a_number(cls, value: str \| None) -> str \| None`
- [ProfileUpdateRequest.birthday_must_be_a_past_date](../backend/app/schemas/auth.py#L46)：`ProfileUpdateRequest.birthday_must_be_a_past_date(cls, value: date \| None) -> date \| None`
- 类 [RegisterRequest](../backend/app/schemas/auth.py#L56)，父类：`BaseModel`。
- [RegisterRequest.password_must_be_strong](../backend/app/schemas/auth.py#L62)：`RegisterRequest.password_must_be_strong(cls, value: str) -> str`
- 类 [EmailRequest](../backend/app/schemas/auth.py#L66)，父类：`BaseModel`。
- 类 [ResetPasswordRequest](../backend/app/schemas/auth.py#L70)，父类：`BaseModel`。
- [ResetPasswordRequest.password_must_be_strong](../backend/app/schemas/auth.py#L77)：`ResetPasswordRequest.password_must_be_strong(cls, value: str) -> str`
- 类 [VerifyEmailRequest](../backend/app/schemas/auth.py#L81)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/chat.py</summary>

- 类 [ChatMessageItem](../backend/app/schemas/chat.py#L5)，父类：`BaseModel`。
- 类 [ChatRequest](../backend/app/schemas/chat.py#L10)，父类：`BaseModel`。
- 类 [ChatSourceItem](../backend/app/schemas/chat.py#L17)，父类：`BaseModel`。
- 类 [ChatResponse](../backend/app/schemas/chat.py#L25)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/chunking.py</summary>

- 类 [ChunkItem](../backend/app/schemas/chunking.py#L4)，父类：`BaseModel`。
- 类 [ChunkRequest](../backend/app/schemas/chunking.py#L12)，父类：`BaseModel`。
- 类 [ChunkResponse](../backend/app/schemas/chunking.py#L18)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/collection.py</summary>

- 类 [CollectionCreateRequest](../backend/app/schemas/collection.py#L5)，父类：`BaseModel`。
- [CollectionCreateRequest.title_must_not_be_blank](../backend/app/schemas/collection.py#L10)：`CollectionCreateRequest.title_must_not_be_blank(cls, value: str) -> str`
- 类 [CollectionUpdateRequest](../backend/app/schemas/collection.py#L16)，父类：`BaseModel`。
- [CollectionUpdateRequest.title_must_not_be_blank](../backend/app/schemas/collection.py#L21)：`CollectionUpdateRequest.title_must_not_be_blank(cls, value: str \| None) -> str \| None`
- 类 [CollectionProjectRequest](../backend/app/schemas/collection.py#L29)，父类：`BaseModel`。
- 类 [CollectionResponse](../backend/app/schemas/collection.py#L33)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/concept.py</summary>

- 类 [ConceptResponse](../backend/app/schemas/concept.py#L6)，父类：`BaseModel`。
- 类 [ConceptTopicResponse](../backend/app/schemas/concept.py#L20)，父类：`BaseModel`。
- 类 [ConceptTreeResponse](../backend/app/schemas/concept.py#L28)，父类：`BaseModel`。
- 类 [ConceptChunkResponse](../backend/app/schemas/concept.py#L33)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/document.py</summary>

- 类 [DocumentResponse](../backend/app/schemas/document.py#L6)，父类：`BaseModel`。
- 类 [DocumentChunkResponse](../backend/app/schemas/document.py#L23)，父类：`BaseModel`。
- 类 [DocumentUploadResponse](../backend/app/schemas/document.py#L34)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/preprocessing.py</summary>

- 类 [PreprocessorToolResponse](../backend/app/schemas/preprocessing.py#L4)，父类：`BaseModel`。
- 类 [PreprocessorFileTypeResponse](../backend/app/schemas/preprocessing.py#L12)，父类：`BaseModel`。
- 类 [PreprocessorSettingsResponse](../backend/app/schemas/preprocessing.py#L21)，父类：`BaseModel`。
- 类 [PreprocessorChoiceRequest](../backend/app/schemas/preprocessing.py#L25)，父类：`BaseModel`。
- 类 [PreprocessorChoiceResponse](../backend/app/schemas/preprocessing.py#L29)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/project.py</summary>

- 类 [ProjectCreateRequest](../backend/app/schemas/project.py#L8)，父类：`BaseModel`。
- [ProjectCreateRequest.title_must_not_be_blank](../backend/app/schemas/project.py#L14)：`ProjectCreateRequest.title_must_not_be_blank(cls, value: str) -> str`
- 类 [ProjectUpdateRequest](../backend/app/schemas/project.py#L20)，父类：`BaseModel`。
- [ProjectUpdateRequest.title_must_not_be_blank](../backend/app/schemas/project.py#L28)：`ProjectUpdateRequest.title_must_not_be_blank(cls, value: str \| None) -> str \| None`
- 类 [ProjectResponse](../backend/app/schemas/project.py#L36)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/retrieval.py</summary>

- 类 [RetrievalQueryRequest](../backend/app/schemas/retrieval.py#L5)，父类：`BaseModel`。
- 类 [RetrievedChunk](../backend/app/schemas/retrieval.py#L14)，父类：`BaseModel`。
- 类 [RetrievalResponse](../backend/app/schemas/retrieval.py#L31)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/settings.py</summary>

- 类 [SettingsResponse](../backend/app/schemas/settings.py#L5)，父类：`BaseModel`。
- 类 [SettingsUpdateRequest](../backend/app/schemas/settings.py#L20)，父类：`BaseModel`。
- [SettingsUpdateRequest.validate_url](../backend/app/schemas/settings.py#L33)：`SettingsUpdateRequest.validate_url(cls, v: str) -> str`
- [SettingsUpdateRequest.validate_model_name](../backend/app/schemas/settings.py#L41)：`SettingsUpdateRequest.validate_model_name(cls, v: str) -> str`
- 类 [TestEmbeddingRequest](../backend/app/schemas/settings.py#L48)，父类：`BaseModel`。
- 类 [TestChatRequest](../backend/app/schemas/settings.py#L57)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/schemas/study.py</summary>

- 类 [StudyGenerateRequest](../backend/app/schemas/study.py#L13)，父类：`BaseModel`。
- 类 [StudySource](../backend/app/schemas/study.py#L19)，父类：`BaseModel`。
- 类 [StudyItemStats](../backend/app/schemas/study.py#L27)，父类：`BaseModel`。
- 类 [StudyItemResponse](../backend/app/schemas/study.py#L34)，父类：`BaseModel`。
- 类 [StudyGenerateResponse](../backend/app/schemas/study.py#L50)，父类：`BaseModel`。
- 类 [ConceptReviewRequest](../backend/app/schemas/study.py#L56)，父类：`BaseModel`。
- 类 [ConceptReviewResponse](../backend/app/schemas/study.py#L60)，父类：`BaseModel`。
- 类 [StudyItemUpdateRequest](../backend/app/schemas/study.py#L68)，父类：`BaseModel`。
- 类 [StudyAttemptRequest](../backend/app/schemas/study.py#L73)，父类：`BaseModel`。
- 类 [StudyAttemptResponse](../backend/app/schemas/study.py#L78)，父类：`BaseModel`。
- 类 [ConceptProgressResponse](../backend/app/schemas/study.py#L85)，父类：`BaseModel`。

</details>

<details>
<summary>backend/app/services/llm/bounded_llm_service.py</summary>

- [_sync_bounded_chat](../backend/app/services/llm/bounded_llm_service.py#L20)：`_sync_bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str`
- [bounded_chat](../backend/app/services/llm/bounded_llm_service.py#L102)：`bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str`

</details>

<details>
<summary>backend/app/services/llm/cancellable_chat_service.py</summary>

- [request_parts](../backend/app/services/llm/cancellable_chat_service.py#L22)：`request_parts(messages, settings, limits)`
- [completion](../backend/app/services/llm/cancellable_chat_service.py#L44)：`completion(payload, provider)`
- [async_bounded_chat](../backend/app/services/llm/cancellable_chat_service.py#L59)：`async_bounded_chat(messages, settings, limits, tools=None)`（async）
- 类 [RequestTransport](../backend/app/services/llm/cancellable_chat_service.py#L100)，父类：`object`。
- [RequestTransport.__init__](../backend/app/services/llm/cancellable_chat_service.py#L101)：`RequestTransport.__init__(self, loop)`
- [RequestTransport.run](../backend/app/services/llm/cancellable_chat_service.py#L109)：`RequestTransport.run(self, messages, settings, limits, tools=None)`（async）
- [RequestTransport.call](../backend/app/services/llm/cancellable_chat_service.py#L121)：`RequestTransport.call(self, messages, settings, limits, tools=None)`
- [RequestTransport.register_connection](../backend/app/services/llm/cancellable_chat_service.py#L138)：`RequestTransport.register_connection(self, connection)`
- [RequestTransport.stop](../backend/app/services/llm/cancellable_chat_service.py#L145)：`RequestTransport.stop(self)`（async）
- [execute_cancellable](../backend/app/services/llm/cancellable_chat_service.py#L165)：`execute_cancellable(operation, disconnected, timeout=180)`（async）

</details>

<details>
<summary>backend/app/services/rag/chunking_service.py</summary>

- [chunk_markdown_with_chonkie](../backend/app/services/rag/chunking_service.py#L7)：`chunk_markdown_with_chonkie(content: str, chunk_size: int=512) -> list[ChunkItem]`

</details>

<details>
<summary>backend/app/services/academic/concept_service.py</summary>

- 类 [ConceptExtractionError](../backend/app/services/academic/concept_service.py#L33)，父类：`JsonReplyError`。
- 类 [ConceptItem](../backend/app/services/academic/concept_service.py#L37)，父类：`BaseModel`。
- 类 [ConceptReply](../backend/app/services/academic/concept_service.py#L43)，父类：`BaseModel`。
- 类 [ExtractedConcept](../backend/app/services/academic/concept_service.py#L48)，父类：`object`。
- [ExtractedConcept.key](../backend/app/services/academic/concept_service.py#L54)：`ExtractedConcept.key(self) -> str`
- [name_key](../backend/app/services/academic/concept_service.py#L58)：`name_key(name: str) -> str`
- [batch_chunks](../backend/app/services/academic/concept_service.py#L62)：`batch_chunks(texts: list[str], budget: int \| None=None) -> list[list[int]]`
- [build_prompt](../backend/app/services/academic/concept_service.py#L78)：`build_prompt(texts: list[str], indices: list[int]) -> str`
- [parse_reply](../backend/app/services/academic/concept_service.py#L83)：`parse_reply(reply: str, allowed: set[int]) -> list[ExtractedConcept]`
- [extract_concepts](../backend/app/services/academic/concept_service.py#L108)：`extract_concepts(texts: list[str], user_settings: dict \| None, complete=None) -> list[ExtractedConcept]`
- [embed_concepts](../backend/app/services/academic/concept_service.py#L139)：`embed_concepts(concepts: list[ExtractedConcept], user_settings: dict \| None) -> list[list[float] \| None]`

</details>

<details>
<summary>backend/app/services/academic/concept_tree_service.py</summary>

- 类 [ConceptTreeError](../backend/app/services/academic/concept_tree_service.py#L25)，父类：`JsonReplyError`。
- 类 [TreeNodeItem](../backend/app/services/academic/concept_tree_service.py#L29)，父类：`BaseModel`。
- 类 [TopicItem](../backend/app/services/academic/concept_tree_service.py#L34)，父类：`BaseModel`。
- 类 [TreeReply](../backend/app/services/academic/concept_tree_service.py#L39)，父类：`BaseModel`。
- 类 [TopicPlan](../backend/app/services/academic/concept_tree_service.py#L44)，父类：`object`。
- [build_prompt](../backend/app/services/academic/concept_tree_service.py#L49)：`build_prompt(concepts: list[dict]) -> str`
- [parse_reply](../backend/app/services/academic/concept_tree_service.py#L59)：`parse_reply(reply: str, known: set[int]) -> list[TopicPlan]`
- [_place](../backend/app/services/academic/concept_tree_service.py#L82)：`_place(node: TreeNodeItem, parent_id: int \| None, depth: int, known: set[int], placed: set[int], plan: TopicPlan) -> None`
- [_number](../backend/app/services/academic/concept_tree_service.py#L94)：`_number(placements: list[dict]) -> None`
- [organise_concepts](../backend/app/services/academic/concept_tree_service.py#L101)：`organise_concepts(project_id: int, user_id: int, user_settings: dict \| None, complete=None) -> dict`

</details>

<details>
<summary>backend/app/services/documents/document_chat_service.py</summary>

- [_response](../backend/app/services/documents/document_chat_service.py#L27)：`_response(answer: str, settings: dict, sources=None, answer_path=None) -> ChatResponse`
- [parse_route](../backend/app/services/documents/document_chat_service.py#L33)：`parse_route(text: str) -> dict`
- [_authorized_documents](../backend/app/services/documents/document_chat_service.py#L53)：`_authorized_documents(ids: list[int], project_id: int, user_id: int) -> None`
- [_execute_project_chat](../backend/app/services/documents/document_chat_service.py#L62)：`_execute_project_chat(project_id: int, user_id: int, query: str, history=None, top_k: int=4, mode: str='hybrid') -> ChatResponse`
- [execute_project_chat](../backend/app/services/documents/document_chat_service.py#L162)：`execute_project_chat(project_id: int, user_id: int, query: str, history=None, top_k: int=4, mode: str='hybrid') -> ChatResponse`

</details>

<details>
<summary>backend/app/services/documents/document_structure_service.py</summary>

- 类 [SourceRange](../backend/app/services/documents/document_structure_service.py#L7)，父类：`object`。
- [structure_boundaries](../backend/app/services/documents/document_structure_service.py#L12)：`structure_boundaries(markdown)`
- [group_markdown](../backend/app/services/documents/document_structure_service.py#L32)：`group_markdown(markdown, fits, max_groups)`

</details>

<details>
<summary>backend/app/services/rag/embedding_service.py</summary>

- [generate_single_embedding](../backend/app/services/rag/embedding_service.py#L13)：`generate_single_embedding(text: str, provider: str, base_url: str, model: str, api_key: str='') -> Optional[List[float]]`
- [generate_embeddings_for_chunks](../backend/app/services/rag/embedding_service.py#L71)：`generate_embeddings_for_chunks(texts: List[str], user_settings: Optional[dict]=None) -> List[Optional[List[float]]]`
- [generate_query_embedding](../backend/app/services/rag/embedding_service.py#L107)：`generate_query_embedding(query: str, user_settings: Optional[dict]=None) -> Optional[List[float]]`

</details>

<details>
<summary>backend/app/services/documents/fulltext_service.py</summary>

- [content_hash](../backend/app/services/documents/fulltext_service.py#L12)：`content_hash(markdown: str) -> str`
- [save_fulltext](../backend/app/services/documents/fulltext_service.py#L16)：`save_fulltext(document_id: int, result) -> str`
- [locate_chunks](../backend/app/services/documents/fulltext_service.py#L34)：`locate_chunks(markdown: str, chunks) -> list[dict]`
- [save_ranges](../backend/app/services/documents/fulltext_service.py#L48)：`save_ranges(document_id: int, version: str, ranges: list[dict]) -> None`
- [get_fulltext](../backend/app/services/documents/fulltext_service.py#L59)：`get_fulltext(document_id: int, project_id: int, user_id: int) -> dict \| None`
- [validate_fulltext](../backend/app/services/documents/fulltext_service.py#L71)：`validate_fulltext(record: dict, chunks: list[dict]) -> None`

</details>

<details>
<summary>backend/app/services/documents/hierarchical_document_service.py</summary>

- 类 [Node](../backend/app/services/documents/hierarchical_document_service.py#L13)，父类：`object`。
- 类 [Plan](../backend/app/services/documents/hierarchical_document_service.py#L21)，父类：`object`。
- [messages](../backend/app/services/documents/hierarchical_document_service.py#L29)：`messages(stage, query, history, filename, content)`
- [pack_nodes](../backend/app/services/documents/hierarchical_document_service.py#L46)：`pack_nodes(nodes, build, limits)`
- [plan_hierarchy](../backend/app/services/documents/hierarchical_document_service.py#L64)：`plan_hierarchy(markdown, query, history, filename, limits, config)`
- [selected_readback](../backend/app/services/documents/hierarchical_document_service.py#L91)：`selected_readback(markdown, query)`
- [checked_note](../backend/app/services/documents/hierarchical_document_service.py#L104)：`checked_note(content, config)`
- [answer_hierarchy](../backend/app/services/documents/hierarchical_document_service.py#L112)：`answer_hierarchy(record, query, history, settings, limits, validate)`

</details>

<details>
<summary>backend/app/services/llm/llm_json.py</summary>

- 类 [JsonReplyError](../backend/app/services/llm/llm_json.py#L12)，父类：`RuntimeError`。
- [json_object](../backend/app/services/llm/llm_json.py#L16)：`json_object(reply: str) -> dict`
- [ask_json](../backend/app/services/llm/llm_json.py#L29)：`ask_json(system: str, prompt: str, user_settings: dict \| None, parse: Callable[[str], T], *, complete: Callable, timeout: float, part: int, total: int, what: str) -> T`

</details>

<details>
<summary>backend/app/services/llm/llm_service.py</summary>

- [test_embedding_connection](../backend/app/services/llm/llm_service.py#L12)：`test_embedding_connection(payload: TestEmbeddingRequest) -> dict`
- [test_chat_connection](../backend/app/services/llm/llm_service.py#L223)：`test_chat_connection(payload: TestChatRequest) -> dict`
- [chat_complete](../backend/app/services/llm/llm_service.py#L324)：`chat_complete(system: str, user: str, user_settings: dict \| None, timeout: float=180) -> str`

</details>

<details>
<summary>backend/app/services/preprocessing/base.py</summary>

- 类 [PreprocessingError](../backend/app/services/preprocessing/base.py#L5)，父类：`Exception`。
- 类 [FileType](../backend/app/services/preprocessing/base.py#L10)，父类：`object`。
- 类 [ToolStatus](../backend/app/services/preprocessing/base.py#L18)，父类：`object`。
- 类 [PreprocessResult](../backend/app/services/preprocessing/base.py#L24)，父类：`object`。
- 类 [Preprocessor](../backend/app/services/preprocessing/base.py#L31)，父类：`ABC`。
- [Preprocessor.status](../backend/app/services/preprocessing/base.py#L37)：`Preprocessor.status(self, user_settings: dict \| None) -> ToolStatus`
- [Preprocessor.convert](../backend/app/services/preprocessing/base.py#L41)：`Preprocessor.convert(self, filename: str, data: bytes, user_settings: dict \| None) -> PreprocessResult`
- [decode_text](../backend/app/services/preprocessing/base.py#L45)：`decode_text(data: bytes) -> str`

</details>

<details>
<summary>backend/app/services/preprocessing/docling.py</summary>

- [service_url](../backend/app/services/preprocessing/docling.py#L26)：`service_url() -> str`
- [timeout_seconds](../backend/app/services/preprocessing/docling.py#L30)：`timeout_seconds() -> float`
- [_headers](../backend/app/services/preprocessing/docling.py#L37)：`_headers(content_type: str \| None=None) -> dict`
- [_multipart](../backend/app/services/preprocessing/docling.py#L47)：`_multipart(fields: list[tuple[str, str]], filename: str, data: bytes, content_type: str) -> tuple[bytes, str]`
- [_state](../backend/app/services/preprocessing/docling.py#L65)：`_state(payload: dict, key: str) -> str`
- [_error_detail](../backend/app/services/preprocessing/docling.py#L69)：`_error_detail(payload: dict) -> str`
- 类 [DoclingServePreprocessor](../backend/app/services/preprocessing/docling.py#L79)，父类：`Preprocessor`。
- [DoclingServePreprocessor.status](../backend/app/services/preprocessing/docling.py#L88)：`DoclingServePreprocessor.status(self, user_settings: dict \| None) -> ToolStatus`
- [DoclingServePreprocessor.convert](../backend/app/services/preprocessing/docling.py#L98)：`DoclingServePreprocessor.convert(self, filename: str, data: bytes, user_settings: dict \| None) -> PreprocessResult`
- [DoclingServePreprocessor._wait_for](../backend/app/services/preprocessing/docling.py#L120)：`DoclingServePreprocessor._wait_for(self, task_id: str) -> dict`
- [DoclingServePreprocessor._to_result](../backend/app/services/preprocessing/docling.py#L134)：`DoclingServePreprocessor._to_result(self, status: dict, payload: dict) -> PreprocessResult`
- [DoclingServePreprocessor._request](../backend/app/services/preprocessing/docling.py#L149)：`DoclingServePreprocessor._request(self, method: str, path: str, body: bytes \| None=None, content_type: str \| None=None, timeout: float=30) -> dict`

</details>

<details>
<summary>backend/app/services/preprocessing/legacy_office.py</summary>

- [soffice_path](../backend/app/services/preprocessing/legacy_office.py#L23)：`soffice_path() -> str \| None`
- [upgrade_legacy_office](../backend/app/services/preprocessing/legacy_office.py#L34)：`upgrade_legacy_office(filename: str, data: bytes) -> tuple[str, bytes]`
- [_stop](../backend/app/services/preprocessing/legacy_office.py#L97)：`_stop(process: subprocess.Popen) -> None`

</details>

<details>
<summary>backend/app/services/preprocessing/llm_markdown.py</summary>

- 类 [Block](../backend/app/services/preprocessing/llm_markdown.py#L36)，父类：`object`。
- [Block.is_heading](../backend/app/services/preprocessing/llm_markdown.py#L41)：`Block.is_heading(self) -> bool`
- [split_blocks](../backend/app/services/preprocessing/llm_markdown.py#L45)：`split_blocks(text: str) -> list[Block]`
- [group_sections](../backend/app/services/preprocessing/llm_markdown.py#L85)：`group_sections(blocks: list[Block], max_chars: int=SECTION_CHARS) -> list[list[Block]]`
- [content_tokens](../backend/app/services/preprocessing/llm_markdown.py#L103)：`content_tokens(text: str) -> Counter`
- [preserves_content](../backend/app/services/preprocessing/llm_markdown.py#L113)：`preserves_content(original: str, rewritten: str) -> bool`
- [unwrap_reply](../backend/app/services/preprocessing/llm_markdown.py#L122)：`unwrap_reply(reply: str) -> str`
- 类 [LlmMarkdownPreprocessor](../backend/app/services/preprocessing/llm_markdown.py#L127)，父类：`Preprocessor`。
- [LlmMarkdownPreprocessor.status](../backend/app/services/preprocessing/llm_markdown.py#L136)：`LlmMarkdownPreprocessor.status(self, user_settings: dict \| None) -> ToolStatus`
- [LlmMarkdownPreprocessor.convert](../backend/app/services/preprocessing/llm_markdown.py#L140)：`LlmMarkdownPreprocessor.convert(self, filename: str, data: bytes, user_settings: dict \| None) -> PreprocessResult`
- [LlmMarkdownPreprocessor._normalize_section](../backend/app/services/preprocessing/llm_markdown.py#L161)：`LlmMarkdownPreprocessor._normalize_section(self, section: list[Block], user_settings: dict \| None) -> str \| None`

</details>

<details>
<summary>backend/app/services/preprocessing/original_markdown.py</summary>

- 类 [OriginalMarkdownPreprocessor](../backend/app/services/preprocessing/original_markdown.py#L4)，父类：`Preprocessor`。
- [OriginalMarkdownPreprocessor.convert](../backend/app/services/preprocessing/original_markdown.py#L10)：`OriginalMarkdownPreprocessor.convert(self, filename: str, data: bytes, user_settings: dict \| None) -> PreprocessResult`

</details>

<details>
<summary>backend/app/services/preprocessing/registry.py</summary>

- [get_file_type](../backend/app/services/preprocessing/registry.py#L23)：`get_file_type(file_type_id: str) -> FileType \| None`
- [file_type_for](../backend/app/services/preprocessing/registry.py#L27)：`file_type_for(filename: str) -> FileType \| None`
- [get_tool](../backend/app/services/preprocessing/registry.py#L32)：`get_tool(tool_id: str) -> Preprocessor \| None`
- [tools_for](../backend/app/services/preprocessing/registry.py#L36)：`tools_for(file_type: FileType) -> list[Preprocessor]`
- [resolve_tool](../backend/app/services/preprocessing/registry.py#L41)：`resolve_tool(file_type: FileType, choices: dict[str, str]) -> Preprocessor`
- [unsupported_message](../backend/app/services/preprocessing/registry.py#L48)：`unsupported_message(filename: str) -> str`

</details>

<details>
<summary>backend/app/services/preprocessing/service.py</summary>

- [run_preprocessing](../backend/app/services/preprocessing/service.py#L12)：`run_preprocessing(filename: str, data: bytes, user_id: int, user_settings: dict \| None) -> PreprocessResult`
- [_check](../backend/app/services/preprocessing/service.py#L24)：`_check(tool: Preprocessor, user_settings: dict \| None) -> ToolStatus`
- [preprocessor_catalog](../backend/app/services/preprocessing/service.py#L32)：`preprocessor_catalog(user_id: int, user_settings: dict \| None) -> list[dict]`

</details>

<details>
<summary>backend/app/services/rag/rag_service.py</summary>

- [execute_rag_chat](../backend/app/services/rag/rag_service.py#L20)：`execute_rag_chat(project_id: int, user_id: int, query: str, history: Optional[List[ChatMessageItem]]=None, top_k: int=4, mode: str='hybrid', document_ids: list[int] \| None=None, limits: ModelLimits \| None=None) -> ChatResponse`

</details>

<details>
<summary>backend/app/services/rag/retrieval_service.py</summary>

- [retrieve_project_chunks](../backend/app/services/rag/retrieval_service.py#L11)：`retrieve_project_chunks(project_id: int, user_id: int, query: str, top_k: int=5, rrf_k: int=60, dense_weight: float=1.0, sparse_weight: float=1.0, mode: str='hybrid', document_ids: list[int] \| None=None) -> RetrievalResponse`

</details>

<details>
<summary>backend/app/services/academic/review_service.py</summary>

- 类 [ReviewError](../backend/app/services/academic/review_service.py#L25)，父类：`RuntimeError`。
- [build_prompt](../backend/app/services/academic/review_service.py#L29)：`build_prompt(concept: dict, passages: list[dict], wrong: list[dict]) -> str`
- [explain_mistakes](../backend/app/services/academic/review_service.py#L54)：`explain_mistakes(project_id: int, user_id: int, concept_id: int, user_settings: dict \| None, force: bool=False, complete=None) -> dict`

</details>

<details>
<summary>backend/app/services/documents/storage_service.py</summary>

- 类 [StorageUnavailableError](../backend/app/services/documents/storage_service.py#L26)，父类：`Exception`。
- [_get_default_upload_dir](../backend/app/services/documents/storage_service.py#L30)：`_get_default_upload_dir() -> Path`
- [_error_code](../backend/app/services/documents/storage_service.py#L41)：`_error_code(error: ClientError) -> str`
- 类 [StorageService](../backend/app/services/documents/storage_service.py#L45)，父类：`object`。
- [StorageService.__init__](../backend/app/services/documents/storage_service.py#L46)：`StorageService.__init__(self, backend: str=STORAGE_BACKEND, endpoint_url: str=S3_ENDPOINT_URL, bucket: str=S3_BUCKET_NAME, local_dir: Path \| None=None)`
- [StorageService.upload_file](../backend/app/services/documents/storage_service.py#L63)：`StorageService.upload_file(self, fileobj: BinaryIO, key: str, content_type: str='application/octet-stream') -> str`
- [StorageService.download_file](../backend/app/services/documents/storage_service.py#L75)：`StorageService.download_file(self, key: str) -> bytes`
- [StorageService.delete_file](../backend/app/services/documents/storage_service.py#L88)：`StorageService.delete_file(self, key: str) -> None`
- [StorageService.is_available](../backend/app/services/documents/storage_service.py#L96)：`StorageService.is_available(self) -> bool`
- [StorageService._local_path](../backend/app/services/documents/storage_service.py#L105)：`StorageService._local_path(self, key: str) -> Path \| None`
- [StorageService._call](../backend/app/services/documents/storage_service.py#L110)：`StorageService._call(self, operation: str, **params)`
- [StorageService._connect](../backend/app/services/documents/storage_service.py#L120)：`StorageService._connect(self)`
- [StorageService._ensure_bucket](../backend/app/services/documents/storage_service.py#L145)：`StorageService._ensure_bucket(self, client) -> None`
- [StorageService._mark_down](../backend/app/services/documents/storage_service.py#L153)：`StorageService._mark_down(self, error: Exception) -> None`
- [StorageService._unreachable_message](../backend/app/services/documents/storage_service.py#L163)：`StorageService._unreachable_message(self) -> str`

</details>

<details>
<summary>backend/app/services/academic/study_service.py</summary>

- 类 [StudyGenerationError](../backend/app/services/academic/study_service.py#L64)，父类：`RuntimeError`。
- 类 [UnknownConceptError](../backend/app/services/academic/study_service.py#L68)，父类：`LookupError`。
- 类 [FlashcardItem](../backend/app/services/academic/study_service.py#L72)，父类：`BaseModel`。
- 类 [QuizItem](../backend/app/services/academic/study_service.py#L79)，父类：`BaseModel`。
- 类 [FlashcardReply](../backend/app/services/academic/study_service.py#L88)，父类：`BaseModel`。
- 类 [QuizReply](../backend/app/services/academic/study_service.py#L92)，父类：`BaseModel`。
- 类 [VerdictItem](../backend/app/services/academic/study_service.py#L96)，父类：`BaseModel`。
- 类 [VerifyReply](../backend/app/services/academic/study_service.py#L102)，父类：`BaseModel`。
- 类 [ConceptBrief](../backend/app/services/academic/study_service.py#L107)，父类：`object`。
- [ConceptBrief.size](../backend/app/services/academic/study_service.py#L115)：`ConceptBrief.size(self) -> int`
- 类 [Generated](../backend/app/services/academic/study_service.py#L120)，父类：`object`。
- 类 [Prepared](../backend/app/services/academic/study_service.py#L127)，父类：`object`。
- [verification_enabled](../backend/app/services/academic/study_service.py#L135)：`verification_enabled() -> bool`
- [mastery_score](../backend/app/services/academic/study_service.py#L139)：`mastery_score(results: list[bool]) -> float \| None`
- [study_rank](../backend/app/services/academic/study_service.py#L144)：`study_rank(row: dict, kind: str) -> tuple`
- [choose_concepts](../backend/app/services/academic/study_service.py#L158)：`choose_concepts(project_id: int, user_id: int, kind: str, count: int) -> list[int]`
- [text_key](../backend/app/services/academic/study_service.py#L163)：`text_key(text: str) -> str`
- [clean](../backend/app/services/academic/study_service.py#L167)：`clean(text: str, limit: int) -> str`
- [noun](../backend/app/services/academic/study_service.py#L171)：`noun(kind: str, count: int) -> str`
- [batch_briefs](../backend/app/services/academic/study_service.py#L176)：`batch_briefs(briefs: list[ConceptBrief], budget: int \| None=None) -> list[list[ConceptBrief]]`
- [build_prompt](../backend/app/services/academic/study_service.py#L192)：`build_prompt(kind: str, per_concept: int, briefs: list[ConceptBrief]) -> str`
- [parse_reply](../backend/app/services/academic/study_service.py#L210)：`parse_reply(kind: str, reply: str, briefs: dict[int, ConceptBrief], taken: dict[int, set[str]]) -> list[dict]`
- [_payload](../backend/app/services/academic/study_service.py#L235)：`_payload(kind: str, item) -> dict \| None`
- [build_verify_prompt](../backend/app/services/academic/study_service.py#L259)：`build_verify_prompt(kind: str, items: list[dict], briefs: dict[int, ConceptBrief]) -> str`
- [parse_verdicts](../backend/app/services/academic/study_service.py#L283)：`parse_verdicts(reply: str, count: int) -> dict[int, tuple[bool, str]]`
- [verify_items](../backend/app/services/academic/study_service.py#L295)：`verify_items(kind: str, items: list[dict], briefs: dict[int, ConceptBrief], user_settings: dict \| None, complete, part: int, total: int) -> tuple[list[dict], int, bool]`
- [prepare_study_items](../backend/app/services/academic/study_service.py#L328)：`prepare_study_items(project_id: int, user_id: int, kind: str, concept_ids: list[int] \| None, count: int, user_settings: dict \| None, complete=None) -> Prepared`
- [generate_study_items](../backend/app/services/academic/study_service.py#L410)：`generate_study_items(project_id, user_id, kind, concept_ids, count, user_settings, complete=None) -> Generated`
- [public_payload](../backend/app/services/academic/study_service.py#L416)：`public_payload(kind: str, payload: dict) -> dict`
- [grade](../backend/app/services/academic/study_service.py#L422)：`grade(kind: str, payload: dict, selected: int \| None, rating: str \| None) -> tuple[bool, dict]`

</details>

<details>
<summary>backend/app/services/documents/summary_service.py</summary>

- [_extractive_summary](../backend/app/services/documents/summary_service.py#L15)：`_extractive_summary(content: str, filename: str='') -> str`
- [check_llm_configured](../backend/app/services/documents/summary_service.py#L46)：`check_llm_configured(user_settings: Optional[dict]) -> tuple[bool, str]`
- [generate_document_summary](../backend/app/services/documents/summary_service.py#L89)：`generate_document_summary(content: str, filename: str='', user_settings: Optional[dict]=None) -> str`

</details>

### 12.6 测试案例名称索引

测试名与正文覆盖说明对应，方便按行为查找回归用例。这里只读取 AST，没有执行任何 fixture、外部模型或数据库操作。

<details>
<summary>backend/tests/conftest.py：2 个测试函数/方法</summary>

- [test_database](../backend/tests/conftest.py#L37)
- [test_storage](../backend/tests/conftest.py#L55)

</details>

<details>
<summary>backend/tests/test_agents.py：3 个测试函数/方法</summary>

- [test_basic_agent_reads_real_project_sources](../backend/tests/test_agents.py#L22)
- [test_academic_draft_uses_real_concepts_without_saving](../backend/tests/test_agents.py#L37)
- [test_agent_discards_answer_after_document_status_changes](../backend/tests/test_agents.py#L62)

</details>

<details>
<summary>backend/tests/test_auth.py：12 个测试函数/方法</summary>

- [test_register_creates_account_without_sending_email](../backend/tests/test_auth.py#L6)
- [test_registered_user_can_sign_in_immediately](../backend/tests/test_auth.py#L15)
- [test_verified_user_can_sign_in_and_starts_without_a_nickname](../backend/tests/test_auth.py#L25)
- [test_wrong_password_is_rejected](../backend/tests/test_auth.py#L37)
- [test_weak_passwords_are_rejected](../backend/tests/test_auth.py#L44)
- [test_registration_does_not_ask_for_a_username](../backend/tests/test_auth.py#L52)
- [test_email_cannot_be_registered_twice](../backend/tests/test_auth.py#L62)
- [test_email_lookup_ignores_case](../backend/tests/test_auth.py#L71)
- [test_password_can_be_reset_without_code](../backend/tests/test_auth.py#L77)
- [test_reset_password_unknown_email_rejected](../backend/tests/test_auth.py#L88)
- [test_me_requires_a_session](../backend/tests/test_auth.py#L96)
- [test_logout_clears_the_session](../backend/tests/test_auth.py#L100)

</details>

<details>
<summary>backend/tests/test_chat.py：4 个测试函数/方法</summary>

- [test_rag_chat_requires_auth](../backend/tests/test_chat.py#L11)
- [test_rag_chat_nonexistent_project](../backend/tests/test_chat.py#L16)
- [test_rag_chat_success_with_sources](../backend/tests/test_chat.py#L21)
- [test_rag_chat_fails_when_llm_unconfigured](../backend/tests/test_chat.py#L58)

</details>

<details>
<summary>backend/tests/test_chunking.py：4 个测试函数/方法</summary>

- [test_chunking_requires_authentication](../backend/tests/test_chunking.py#L5)
- [test_chunking_rejects_non_md_files](../backend/tests/test_chunking.py#L10)
- [test_chunking_markdown_success](../backend/tests/test_chunking.py#L26)
- [test_chunking_file_upload](../backend/tests/test_chunking.py#L57)

</details>

<details>
<summary>backend/tests/test_collections.py：14 个测试函数/方法</summary>

- [test_new_collection_starts_empty](../backend/tests/test_collections.py#L11)
- [test_collections_are_listed_for_their_owner](../backend/tests/test_collections.py#L17)
- [test_blank_title_is_rejected](../backend/tests/test_collections.py#L23)
- [test_project_can_be_added_and_removed](../backend/tests/test_collections.py#L27)
- [test_adding_the_same_project_twice_is_idempotent](../backend/tests/test_collections.py#L39)
- [test_a_project_can_belong_to_several_collections](../backend/tests/test_collections.py#L49)
- [test_collection_can_be_renamed](../backend/tests/test_collections.py#L59)
- [test_deleting_a_collection_keeps_the_projects](../backend/tests/test_collections.py#L66)
- [test_deleting_a_project_removes_it_from_collections](../backend/tests/test_collections.py#L75)
- [test_missing_collection_returns_404](../backend/tests/test_collections.py#L83)
- [test_unknown_project_cannot_be_added](../backend/tests/test_collections.py#L88)
- [test_collections_require_a_session](../backend/tests/test_collections.py#L94)
- [test_another_user_cannot_reach_a_collection](../backend/tests/test_collections.py#L99)
- [test_a_project_from_another_user_cannot_be_collected](../backend/tests/test_collections.py#L109)

</details>

<details>
<summary>backend/tests/test_concept_tree.py：14 个测试函数/方法</summary>

- [test_uploads_organise_the_concepts_into_topics](../backend/tests/test_concept_tree.py#L51)
- [test_organising_nests_concepts_and_keeps_order](../backend/tests/test_concept_tree.py#L65)
- [test_reorganising_replaces_the_previous_topics](../backend/tests/test_concept_tree.py#L95)
- [test_concepts_left_out_by_the_model_stay_unsorted](../backend/tests/test_concept_tree.py#L109)
- [test_deleting_a_file_detaches_its_concepts_from_the_tree](../backend/tests/test_concept_tree.py#L123)
- [test_organising_waits_for_the_last_file_of_a_batch](../backend/tests/test_concept_tree.py#L151)
- [test_a_failed_file_still_organises_the_concepts_waiting_on_it](../backend/tests/test_concept_tree.py#L170)
- [test_files_without_new_concepts_leave_the_tree_alone](../backend/tests/test_concept_tree.py#L185)
- [test_deleting_the_last_file_of_a_topic_removes_the_topic](../backend/tests/test_concept_tree.py#L196)
- [test_organising_reports_model_problems](../backend/tests/test_concept_tree.py#L212)
- [test_organising_needs_concepts_and_an_owner](../backend/tests/test_concept_tree.py#L231)
- [test_replies_are_cleaned_before_they_reach_the_database](../backend/tests/test_concept_tree.py#L243)
- [test_replies_that_are_not_tree_json_are_rejected](../backend/tests/test_concept_tree.py#L265)
- [test_prompts_list_every_concept_with_its_description](../backend/tests/test_concept_tree.py#L270)

</details>

<details>
<summary>backend/tests/test_concepts.py：14 个测试函数/方法</summary>

- [test_upload_extracts_concepts_linked_to_their_chunks](../backend/tests/test_concepts.py#L56)
- [test_the_same_concept_in_two_files_is_stored_once](../backend/tests/test_concepts.py#L75)
- [test_concepts_are_ranked_by_how_often_they_appear](../backend/tests/test_concepts.py#L88)
- [test_deleting_a_file_removes_only_the_concepts_it_alone_mentioned](../backend/tests/test_concepts.py#L104)
- [test_a_failed_extraction_marks_the_file_and_can_be_retried](../backend/tests/test_concepts.py#L124)
- [test_unusable_replies_fail_the_file_with_advice](../backend/tests/test_concepts.py#L142)
- [test_retrying_a_file_keeps_its_concept_ids](../backend/tests/test_concepts.py#L156)
- [test_concepts_are_private_to_their_owner](../backend/tests/test_concepts.py#L169)
- [test_deleting_a_project_removes_its_concepts](../backend/tests/test_concepts.py#L186)
- [test_name_key_ignores_case_width_and_spacing](../backend/tests/test_concepts.py#L197)
- [test_concepts_without_a_listed_chunk_are_dropped](../backend/tests/test_concepts.py#L203)
- [test_replies_that_are_not_concept_json_are_rejected](../backend/tests/test_concepts.py#L224)
- [test_long_documents_are_sent_in_batches](../backend/tests/test_concepts.py#L229)
- [test_an_unusable_reply_is_asked_for_again_once](../backend/tests/test_concepts.py#L250)

</details>

<details>
<summary>backend/tests/test_documents.py：17 个测试函数/方法</summary>

- [test_documents_requires_auth](../backend/tests/test_documents.py#L13)
- [test_upload_document_success_and_lifecycle](../backend/tests/test_documents.py#L18)
- [test_upload_rejects_unsupported_file](../backend/tests/test_documents.py#L73)
- [test_download_keeps_non_ascii_filenames](../backend/tests/test_documents.py#L92)
- [test_download_header_cannot_be_broken_by_the_filename](../backend/tests/test_documents.py#L107)
- [test_documents_user_isolation](../backend/tests/test_documents.py#L115)
- [test_upload_fails_when_llm_not_configured](../backend/tests/test_documents.py#L136)
- [test_files_over_the_limit_are_rejected](../backend/tests/test_documents.py#L184)
- [test_oversized_requests_are_refused_before_the_body_is_read](../backend/tests/test_documents.py#L200)
- [test_request_size_limit_also_counts_streamed_bodies](../backend/tests/test_documents.py#L216)
- [test_storage_keys_ignore_folders_in_the_filename](../backend/tests/test_documents.py#L236)
- [test_a_failed_file_can_be_retried](../backend/tests/test_documents.py#L248)
- [test_only_failed_files_can_be_retried](../backend/tests/test_documents.py#L267)
- [test_retry_is_limited_to_the_owner](../backend/tests/test_documents.py#L277)
- [test_processing_cut_off_by_a_shutdown_fails_on_the_next_start](../backend/tests/test_documents.py#L287)
- [test_retry_explains_when_the_original_file_is_gone](../backend/tests/test_documents.py#L312)
- [test_unexpected_errors_never_leave_a_file_processing](../backend/tests/test_documents.py#L329)

</details>

<details>
<summary>backend/tests/test_health.py：1 个测试函数/方法</summary>

- [test_health_reports_the_database](../backend/tests/test_health.py#L1)

</details>

<details>
<summary>backend/tests/test_llm_endpoints.py：11 个测试函数/方法</summary>

- [test_chat_endpoint_never_doubles_the_version](../backend/tests/test_llm_endpoints.py#L71)
- [test_embeddings_endpoint_never_doubles_the_version](../backend/tests/test_llm_endpoints.py#L75)
- [test_summary_calls_the_same_url_as_the_settings_test](../backend/tests/test_llm_endpoints.py#L79)
- [test_online_embedding_provider_is_actually_used](../backend/tests/test_llm_endpoints.py#L85)
- [test_chat_complete_uses_the_ollama_chat_api](../backend/tests/test_llm_endpoints.py#L92)
- [test_chat_complete_uses_the_openai_shape_for_online_models](../backend/tests/test_llm_endpoints.py#L105)
- [test_chat_complete_explains_a_missing_api_key](../backend/tests/test_llm_endpoints.py#L112)
- [test_chat_complete_rejects_an_empty_reply](../backend/tests/test_llm_endpoints.py#L119)
- [test_chat_complete_explains_a_dropped_connection](../backend/tests/test_llm_endpoints.py#L125)
- [test_chat_complete_explains_a_reply_that_is_not_json](../backend/tests/test_llm_endpoints.py#L131)
- [test_chat_complete_names_an_unreachable_address](../backend/tests/test_llm_endpoints.py#L137)

</details>

<details>
<summary>backend/tests/test_preprocessing.py：54 个测试函数/方法</summary>

- [test_supported_file_types_and_defaults_match_the_issue](../backend/tests/test_preprocessing.py#L233)
- [test_every_default_tool_can_process_its_file_type](../backend/tests/test_preprocessing.py#L244)
- [test_every_tool_only_claims_known_file_types](../backend/tests/test_preprocessing.py#L250)
- [test_each_extension_maps_to_exactly_one_file_type](../backend/tests/test_preprocessing.py#L256)
- [test_file_type_is_detected_from_the_extension](../backend/tests/test_preprocessing.py#L267)
- [test_older_formats_share_a_card_with_their_newer_format](../backend/tests/test_preprocessing.py#L272)
- [test_unknown_formats_list_what_is_supported](../backend/tests/test_preprocessing.py#L276)
- [test_preprocessor_settings_require_a_session](../backend/tests/test_preprocessing.py#L286)
- [test_new_users_get_the_default_tools](../backend/tests/test_preprocessing.py#L291)
- [test_choice_is_saved_for_one_file_type_only](../backend/tests/test_preprocessing.py#L303)
- [test_choice_can_be_changed_again](../backend/tests/test_preprocessing.py#L313)
- [test_a_tool_that_cannot_read_the_type_is_rejected](../backend/tests/test_preprocessing.py#L320)
- [test_unknown_file_type_is_a_404](../backend/tests/test_preprocessing.py#L328)
- [test_choices_are_private_to_each_user](../backend/tests/test_preprocessing.py#L332)
- [test_status_shows_when_docling_is_unreachable](../backend/tests/test_preprocessing.py#L339)
- [test_status_shows_when_docling_is_running](../backend/tests/test_preprocessing.py#L346)
- [test_formatting_changes_are_kept](../backend/tests/test_preprocessing.py#L354)
- [test_renumbering_a_list_counts_as_formatting](../backend/tests/test_preprocessing.py#L361)
- [test_reworded_sections_are_kept_as_written](../backend/tests/test_preprocessing.py#L367)
- [test_sections_that_lose_words_are_kept_as_written](../backend/tests/test_preprocessing.py#L375)
- [test_chinese_text_is_compared_character_by_character](../backend/tests/test_preprocessing.py#L381)
- [test_code_blocks_never_reach_the_model_and_come_back_unchanged](../backend/tests/test_preprocessing.py#L387)
- [test_a_reply_that_drops_a_code_block_is_rejected](../backend/tests/test_preprocessing.py#L394)
- [test_a_reply_that_invents_a_code_fence_is_rejected](../backend/tests/test_preprocessing.py#L400)
- [test_a_reply_wrapped_in_a_fence_is_unwrapped](../backend/tests/test_preprocessing.py#L407)
- [test_front_matter_is_left_alone](../backend/tests/test_preprocessing.py#L413)
- [test_long_documents_are_sent_in_sections](../backend/tests/test_preprocessing.py#L419)
- [test_fences_inside_code_blocks_do_not_end_them](../backend/tests/test_preprocessing.py#L427)
- [test_model_errors_explain_how_to_recover](../backend/tests/test_preprocessing.py#L433)
- [test_empty_markdown_is_rejected](../backend/tests/test_preprocessing.py#L439)
- [test_docling_converts_through_the_async_api](../backend/tests/test_preprocessing.py#L447)
- [test_docling_reports_its_own_error_message](../backend/tests/test_preprocessing.py#L455)
- [test_docling_failure_is_reported_even_without_a_result](../backend/tests/test_preprocessing.py#L462)
- [test_document_level_failure_uses_the_error_list](../backend/tests/test_preprocessing.py#L470)
- [test_skipped_files_are_failures](../backend/tests/test_preprocessing.py#L477)
- [test_partial_success_task_stops_polling](../backend/tests/test_preprocessing.py#L483)
- [test_docling_output_without_text_is_an_error](../backend/tests/test_preprocessing.py#L492)
- [test_docling_partial_success_is_kept_with_a_note](../backend/tests/test_preprocessing.py#L498)
- [test_docling_gives_up_after_the_timeout](../backend/tests/test_preprocessing.py#L505)
- [test_docling_api_key_is_sent_when_configured](../backend/tests/test_preprocessing.py#L512)
- [test_docling_unreachable_names_the_address](../backend/tests/test_preprocessing.py#L518)
- [test_older_office_files_are_upgraded_with_libreoffice](../backend/tests/test_preprocessing.py#L532)
- [test_newer_formats_skip_libreoffice](../backend/tests/test_preprocessing.py#L540)
- [test_missing_libreoffice_explains_what_to_do](../backend/tests/test_preprocessing.py#L546)
- [test_files_libreoffice_cannot_open_fail_with_a_hint](../backend/tests/test_preprocessing.py#L552)
- [test_libreoffice_is_stopped_when_it_hangs](../backend/tests/test_preprocessing.py#L558)
- [test_markdown_uploads_are_normalized_by_default](../backend/tests/test_preprocessing.py#L570)
- [test_keep_original_skips_the_model](../backend/tests/test_preprocessing.py#L578)
- [test_pdf_uploads_go_through_docling](../backend/tests/test_preprocessing.py#L586)
- [test_markdown_can_be_routed_to_docling](../backend/tests/test_preprocessing.py#L593)
- [test_unreachable_docling_fails_the_upload_at_preprocessing](../backend/tests/test_preprocessing.py#L601)
- [test_old_word_uploads_reach_the_tool_as_docx](../backend/tests/test_preprocessing.py#L608)
- [test_old_files_fail_clearly_without_libreoffice](../backend/tests/test_preprocessing.py#L617)
- [test_model_failure_fails_the_upload_with_guidance](../backend/tests/test_preprocessing.py#L625)

</details>

<details>
<summary>backend/tests/test_profile.py：12 个测试函数/方法</summary>

- [test_profile_starts_empty](../backend/tests/test_profile.py#L4)
- [test_nickname_phone_and_birthday_can_be_saved](../backend/tests/test_profile.py#L11)
- [test_optional_fields_can_be_cleared](../backend/tests/test_profile.py#L26)
- [test_nickname_is_trimmed](../backend/tests/test_profile.py#L34)
- [test_blank_nickname_is_rejected](../backend/tests/test_profile.py#L38)
- [test_nickname_length_is_capped](../backend/tests/test_profile.py#L43)
- [test_nickname_is_required](../backend/tests/test_profile.py#L47)
- [test_phone_only_accepts_number_characters](../backend/tests/test_profile.py#L51)
- [test_birthday_must_be_a_realistic_past_date](../backend/tests/test_profile.py#L57)
- [test_profile_requires_a_session](../backend/tests/test_profile.py#L63)
- [test_nicknames_do_not_have_to_be_unique](../backend/tests/test_profile.py#L67)
- [test_one_user_cannot_change_another_profile](../backend/tests/test_profile.py#L73)

</details>

<details>
<summary>backend/tests/test_projects.py：18 个测试函数/方法</summary>

- [test_new_project_starts_unpinned_and_unarchived](../backend/tests/test_projects.py#L7)
- [test_new_projects_use_the_default_mode_and_accept_supported_modes](../backend/tests/test_projects.py#L14)
- [test_expert_cannot_be_changed_after_creation](../backend/tests/test_projects.py#L27)
- [test_projects_are_listed_for_their_owner](../backend/tests/test_projects.py#L40)
- [test_project_can_be_fetched_by_id](../backend/tests/test_projects.py#L47)
- [test_title_can_be_renamed](../backend/tests/test_projects.py#L54)
- [test_title_is_trimmed_and_cannot_be_blank](../backend/tests/test_projects.py#L61)
- [test_title_length_is_capped](../backend/tests/test_projects.py#L67)
- [test_pin_can_be_toggled](../backend/tests/test_projects.py#L71)
- [test_archive_can_be_toggled](../backend/tests/test_projects.py#L77)
- [test_archiving_can_clear_the_pin_in_one_request](../backend/tests/test_projects.py#L83)
- [test_untouched_flags_survive_a_rename](../backend/tests/test_projects.py#L93)
- [test_empty_patch_is_rejected](../backend/tests/test_projects.py#L100)
- [test_project_can_be_deleted](../backend/tests/test_projects.py#L105)
- [test_deleting_a_project_removes_its_files_from_storage](../backend/tests/test_projects.py#L111)
- [test_deleting_a_missing_project_is_a_404](../backend/tests/test_projects.py#L133)
- [test_projects_require_a_session](../backend/tests/test_projects.py#L137)
- [test_another_user_cannot_see_or_change_a_project](../backend/tests/test_projects.py#L142)

</details>

<details>
<summary>backend/tests/test_retrieval.py：4 个测试函数/方法</summary>

- [test_extractive_summary](../backend/tests/test_retrieval.py#L7)
- [test_retrieval_requires_auth](../backend/tests/test_retrieval.py#L19)
- [test_retrieval_nonexistent_project](../backend/tests/test_retrieval.py#L24)
- [test_hybrid_retrieval_with_document_summary](../backend/tests/test_retrieval.py#L29)

</details>

<details>
<summary>backend/tests/test_review.py：5 个测试函数/方法</summary>

- [test_wrong_answers_are_explained_from_the_passages](../backend/tests/test_review.py#L37)
- [test_explanations_are_reused_until_there_are_new_answers](../backend/tests/test_review.py#L64)
- [test_explanations_need_wrong_answers_and_a_working_model](../backend/tests/test_review.py#L85)
- [test_explanations_are_private_to_the_owner](../backend/tests/test_review.py#L105)
- [test_prompts_describe_each_wrong_answer](../backend/tests/test_review.py#L122)

</details>

<details>
<summary>backend/tests/test_settings.py：6 个测试函数/方法</summary>

- [test_settings_starts_with_defaults](../backend/tests/test_settings.py#L6)
- [test_update_settings](../backend/tests/test_settings.py#L18)
- [test_update_settings_invalid_dimension](../backend/tests/test_settings.py#L46)
- [test_test_embedding_ollama_mocked_success](../backend/tests/test_settings.py#L59)
- [test_test_embedding_connection_refused](../backend/tests/test_settings.py#L93)
- [test_test_chat_ollama_mocked](../backend/tests/test_settings.py#L110)

</details>

<details>
<summary>backend/tests/test_storage.py：12 个测试函数/方法</summary>

- [test_uploads_fail_clearly_while_storage_is_down](../backend/tests/test_storage.py#L49)
- [test_storage_is_tried_again_after_the_wait](../backend/tests/test_storage.py#L63)
- [test_uploads_work_again_once_storage_is_back](../backend/tests/test_storage.py#L73)
- [test_downloads_report_a_storage_outage](../backend/tests/test_storage.py#L86)
- [test_processing_explains_a_storage_outage](../backend/tests/test_storage.py#L97)
- [test_files_can_be_removed_while_storage_is_down](../backend/tests/test_storage.py#L113)
- [test_health_includes_storage](../backend/tests/test_storage.py#L122)
- [test_health_shows_a_storage_outage](../backend/tests/test_storage.py#L126)
- [test_local_storage_keeps_files_in_its_folder](../backend/tests/test_storage.py#L133)
- [test_local_storage_refuses_keys_outside_its_folder](../backend/tests/test_storage.py#L146)
- [test_s3_storage_does_not_read_from_local_disk](../backend/tests/test_storage.py#L155)
- [test_unknown_storage_backends_are_rejected](../backend/tests/test_storage.py#L165)

</details>

<details>
<summary>backend/tests/test_study.py：25 个测试函数/方法</summary>

- [test_generated_flashcards_cite_their_passages](../backend/tests/test_study.py#L61)
- [test_unsupported_items_are_dropped_and_reported](../backend/tests/test_study.py#L85)
- [test_items_stay_unverified_when_the_check_cannot_run](../backend/tests/test_study.py#L106)
- [test_quiz_answers_stay_hidden_until_checked](../backend/tests/test_study.py#L125)
- [test_flashcard_ratings_count_good_and_easy_as_correct](../backend/tests/test_study.py#L148)
- [test_attempts_are_validated_for_their_kind](../backend/tests/test_study.py#L160)
- [test_generation_covers_the_least_practised_concepts_first](../backend/tests/test_study.py#L174)
- [test_generation_turns_to_weak_concepts_first](../backend/tests/test_study.py#L193)
- [test_explicit_concepts_split_the_requested_count](../backend/tests/test_study.py#L209)
- [test_ids_beyond_the_database_range_are_rejected](../backend/tests/test_study.py#L221)
- [test_generation_needs_a_configured_chat_model](../backend/tests/test_study.py#L234)
- [test_generation_explains_when_there_is_nothing_to_study](../backend/tests/test_study.py#L255)
- [test_model_problems_are_reported_not_hidden](../backend/tests/test_study.py#L264)
- [test_items_can_be_starred_and_kept_as_mistakes](../backend/tests/test_study.py#L286)
- [test_study_data_is_private_to_the_owner](../backend/tests/test_study.py#L308)
- [test_items_can_be_removed_with_their_attempts](../backend/tests/test_study.py#L323)
- [test_progress_tracks_mastery_per_concept](../backend/tests/test_study.py#L336)
- [test_deleting_a_file_removes_items_built_only_on_it](../backend/tests/test_study.py#L359)
- [test_prompts_carry_passages_and_existing_items](../backend/tests/test_study.py#L399)
- [test_flashcard_replies_are_filtered_and_deduplicated](../backend/tests/test_study.py#L409)
- [test_quiz_replies_need_distinct_options_and_a_valid_answer](../backend/tests/test_study.py#L430)
- [test_replies_without_study_json_are_rejected](../backend/tests/test_study.py#L451)
- [test_concepts_are_batched_by_passage_size](../backend/tests/test_study.py#L456)
- [test_public_payloads_hide_quiz_answers_only](../backend/tests/test_study.py#L466)
- [test_grading_follows_the_item_kind](../backend/tests/test_study.py#L472)

</details>

<details>
<summary>backend/unit_tests/agents_tests.py：31 个测试函数/方法</summary>

- [test_search_then_read_preserves_retrieval_score](../backend/unit_tests/agents_tests.py#L58)
- [test_read_without_search_does_not_invent_score](../backend/unit_tests/agents_tests.py#L74)
- [test_expert_allowlists_resolve_to_exact_tool_sets](../backend/unit_tests/agents_tests.py#L80)
- [test_invalid_expert_tool_registration_fails_before_execution](../backend/unit_tests/agents_tests.py#L89)
- [test_real_graph_calls_tool_and_uses_observation](../backend/unit_tests/agents_tests.py#L98)
- [test_basic_cannot_call_academic_tool](../backend/unit_tests/agents_tests.py#L109)
- [test_model_cannot_inject_user_or_project_id](../backend/unit_tests/agents_tests.py#L117)
- [test_round_and_tool_caps](../backend/unit_tests/agents_tests.py#L124)
- [test_oversized_result_is_not_silently_truncated_or_cited](../backend/unit_tests/agents_tests.py#L132)
- [test_context_and_cumulative_budgets](../backend/unit_tests/agents_tests.py#L142)
- [test_cross_project_document_is_rejected_before_read](../backend/unit_tests/agents_tests.py#L151)
- [test_deleted_or_changed_sources_reject_answer](../backend/unit_tests/agents_tests.py#L159)
- [test_changed_passage_rejects_answer](../backend/unit_tests/agents_tests.py#L169)
- [test_progress_uses_actual_recent_attempts](../backend/unit_tests/agents_tests.py#L176)
- [test_draft_filters_unverified_and_does_not_save](../backend/unit_tests/agents_tests.py#L186)
- [test_study_existing_write_wrapper_still_saves](../backend/unit_tests/agents_tests.py#L203)
- [test_online_and_ollama_tool_calls](../backend/unit_tests/agents_tests.py#L213)
- [test_malformed_truncated_and_duplicate_calls](../backend/unit_tests/agents_tests.py#L223)
- [test_retrieval_precedes_first_model_answer_for_both_experts](../backend/unit_tests/agents_tests.py#L252)
- [test_required_retrieval_failure_prevents_generation](../backend/unit_tests/agents_tests.py#L271)
- [test_oversized_required_evidence_prevents_generation](../backend/unit_tests/agents_tests.py#L278)
- [test_empty_retrieval_is_passed_to_model_without_fabricated_sources](../backend/unit_tests/agents_tests.py#L285)
- [test_streamed_progress_includes_rag_tools_validation_and_answer](../backend/unit_tests/agents_tests.py#L296)
- [test_streamed_retrieval_failure_has_no_successful_answer](../backend/unit_tests/agents_tests.py#L314)
- [test_stream_requires_project_access_before_starting](../backend/unit_tests/agents_tests.py#L325)
- [test_real_http_agent_loop_and_client_system_demotion](../backend/unit_tests/agents_tests.py#L332)
- [test_academic_dispatch_and_sources](../backend/unit_tests/agents_tests.py#L352)
- [test_explicit_rollback_and_other_experts](../backend/unit_tests/agents_tests.py#L365)
- [test_agent_errors_are_not_success_or_silent_fallback](../backend/unit_tests/agents_tests.py#L374)
- [test_progress_arrives_before_completion_and_disconnect_joins_worker](../backend/unit_tests/agents_tests.py#L383)
- [test_nested_calls_are_charged_and_cancelled](../backend/unit_tests/agents_tests.py#L402)

</details>

<details>
<summary>backend/unit_tests/test_document_chat.py：58 个测试函数/方法</summary>

- [test_fulltext_entire_tail_one_answer_call_real_sources](../backend/unit_tests/test_document_chat.py#L68)
- [test_direct_generation_failure_has_no_success_response](../backend/unit_tests/test_document_chat.py#L80)
- [test_legacy_response_without_path_is_valid](../backend/unit_tests/test_document_chat.py#L85)
- [test_analysis_uses_same_single_fulltext_call](../backend/unit_tests/test_document_chat.py#L91)
- [test_disabled_no_new_config_or_model](../backend/unit_tests/test_document_chat.py#L96)
- [test_missing_profile_local_rag_remains_available_with_explicit_error](../backend/unit_tests/test_document_chat.py#L102)
- [test_local_scoped_filter_passed_before_retrieval](../backend/unit_tests/test_document_chat.py#L110)
- [test_local_project_compatible_top_k_and_mode](../backend/unit_tests/test_document_chat.py#L116)
- [test_clarification_normal_chat_response](../backend/unit_tests/test_document_chat.py#L122)
- [test_multiple_files_clarify](../backend/unit_tests/test_document_chat.py#L131)
- [test_explicit_name_cannot_be_dropped](../backend/unit_tests/test_document_chat.py#L137)
- [test_forged_file_id_denied](../backend/unit_tests/test_document_chat.py#L142)
- [test_project_permission_denied_before_routing](../backend/unit_tests/test_document_chat.py#L149)
- [test_changed_file_permission_denied_before_fulltext](../backend/unit_tests/test_document_chat.py#L155)
- [test_wrong_project_denied](../backend/unit_tests/test_document_chat.py#L161)
- [test_processing_and_failed_states_denied](../backend/unit_tests/test_document_chat.py#L166)
- [test_old_file_no_implicit_preprocessing](../backend/unit_tests/test_document_chat.py#L174)
- [test_fulltext_flag_off_does_not_break_local_rag](../backend/unit_tests/test_document_chat.py#L179)
- [test_partial_unknown_conversion_rejected](../backend/unit_tests/test_document_chat.py#L184)
- [test_hash_corruption_rejected](../backend/unit_tests/test_document_chat.py#L193)
- [test_invalid_source_ranges_rejected](../backend/unit_tests/test_document_chat.py#L199)
- [test_version_change_during_answer_discards_answer](../backend/unit_tests/test_document_chat.py#L204)
- [test_removed_permission_after_answer_discards_answer](../backend/unit_tests/test_document_chat.py#L209)
- [test_oversized_fulltext_no_answer_call_or_truncation](../backend/unit_tests/test_document_chat.py#L214)
- [test_oversized_catalog_no_model](../backend/unit_tests/test_document_chat.py#L225)
- [test_history_is_data_and_not_silently_truncated](../backend/unit_tests/test_document_chat.py#L230)
- [test_budget_boundary_and_multilingual_bytes](../backend/unit_tests/test_document_chat.py#L251)
- [test_budget_blocks_before_http](../backend/unit_tests/test_document_chat.py#L258)
- [test_ollama_output_context_and_timeout_independent](../backend/unit_tests/test_document_chat.py#L262)
- [test_ollama_length_or_missing_reason_rejected](../backend/unit_tests/test_document_chat.py#L271)
- [test_openai_stop_and_length](../backend/unit_tests/test_document_chat.py#L277)
- [test_missing_api_key_error](../backend/unit_tests/test_document_chat.py#L288)
- [test_network_timeout_is_explicit](../backend/unit_tests/test_document_chat.py#L293)
- [test_empty_and_invalid_provider_reply_rejected](../backend/unit_tests/test_document_chat.py#L298)
- [test_total_deadline_discards_late_response](../backend/unit_tests/test_document_chat.py#L304)
- [test_generation_slot_busy_is_bounded](../backend/unit_tests/test_document_chat.py#L310)
- [test_invalid_config_rejected](../backend/unit_tests/test_document_chat.py#L318)
- [test_route_contract_rejects_fences_extra_keys_bool_ids](../backend/unit_tests/test_document_chat.py#L324)
- [test_hash_exact_utf8](../backend/unit_tests/test_document_chat.py#L332)
- [test_ranges_repeated_text_and_tail](../backend/unit_tests/test_document_chat.py#L336)
- [test_save_exact_text_metadata_version_and_ranges](../backend/unit_tests/test_document_chat.py#L343)
- [test_fulltext_sql_authorization](../backend/unit_tests/test_document_chat.py#L356)
- [test_docling_partial_persisted_as_partial](../backend/unit_tests/test_document_chat.py#L365)
- [test_original_storage_roundtrip_and_traversal_guard](../backend/unit_tests/test_document_chat.py#L370)
- [test_upload_pipeline_persists_before_summary_without_extra_generation](../backend/unit_tests/test_document_chat.py#L383)
- [test_fulltext_storage_failure_marks_upload_failed](../backend/unit_tests/test_document_chat.py#L407)
- [test_scoped_native_sql_filters_before_order_limit](../backend/unit_tests/test_document_chat.py#L418)
- [test_scoped_fallback_never_uses_out_of_scope_chunks](../backend/unit_tests/test_document_chat.py#L430)
- [test_retry_invalidates_fulltext_without_reprocessing_in_chat](../backend/unit_tests/test_document_chat.py#L442)
- [test_retry_works_before_new_table_exists](../backend/unit_tests/test_document_chat.py#L452)
- [test_original_s3_backend_does_not_receive_normalized_text](../backend/unit_tests/test_document_chat.py#L460)
- [test_local_rag_keeps_retrieval_and_uses_bounded_transport](../backend/unit_tests/test_document_chat.py#L468)
- [test_empty_scope_does_not_query](../backend/unit_tests/test_document_chat.py#L481)
- [test_chat_request_unchanged_and_score_nullable](../backend/unit_tests/test_document_chat.py#L486)
- [test_chat_still_requires_cookie_auth](../backend/unit_tests/test_document_chat.py#L506)
- [test_original_request_and_response_with_nullable_fulltext_score](../backend/unit_tests/test_document_chat.py#L510)
- [test_api_rejects_other_project](../backend/unit_tests/test_document_chat.py#L520)
- [test_stopping_error_stays_http_error_not_successful_answer](../backend/unit_tests/test_document_chat.py#L527)

</details>

<details>
<summary>backend/unit_tests/test_hierarchy.py：18 个测试函数/方法</summary>

- [test_lossless_generic_structures_and_tail](../backend/unit_tests/test_hierarchy.py#L15)
- [test_limits_do_not_drop_tail](../backend/unit_tests/test_hierarchy.py#L32)
- [test_tail_and_cross_group_exception_and_final](../backend/unit_tests/test_hierarchy.py#L55)
- [test_partial_failure_no_final](../backend/unit_tests/test_hierarchy.py#L69)
- [test_permission_or_version_failure_before_model](../backend/unit_tests/test_hierarchy.py#L75)
- [test_plan_cap_rejects_before_calls](../backend/unit_tests/test_hierarchy.py#L82)
- [test_readback_requires_literal_basis](../backend/unit_tests/test_hierarchy.py#L89)
- [test_budget_caps_and_time_reserve](../backend/unit_tests/test_hierarchy.py#L95)
- [test_invalid_notes_fail_closed](../backend/unit_tests/test_hierarchy.py#L105)
- [test_merge_progress_and_final_fit_exemption](../backend/unit_tests/test_hierarchy.py#L111)
- [test_disconnect_cancels_and_joins_model](../backend/unit_tests/test_hierarchy.py#L132)
- [test_deadline_cancels_and_joins_model](../backend/unit_tests/test_hierarchy.py#L150)
- [test_stop_reasons](../backend/unit_tests/test_hierarchy.py#L162)
- [test_http_payload_and_finish_reason](../backend/unit_tests/test_hierarchy.py#L170)
- [test_stream_timeout_closes_response_and_releases_slot](../backend/unit_tests/test_hierarchy.py#L185)
- [test_concurrency_slot_is_shared_across_requests](../backend/unit_tests/test_hierarchy.py#L201)
- [test_hierarchy_entry_and_legacy_paths](../backend/unit_tests/test_hierarchy.py#L222)
- [test_connection_registration_and_cancel](../backend/unit_tests/test_hierarchy.py#L273)

</details>

### 12.7 原文档生成时的验证范围

- 全部 113 个纳入范围的 backend 文件均有独立正文说明及源文件链接。
- 从 AST 提取 49 个业务路由；从初始化 SQL 提取 17 张业务表。
- schema 字段、应用函数/类和测试名称从同一工作区提取，未导入应用。
- 本次仅新增文档，未修改 backend 业务代码；源码哈希与生成前清单核对。
- 本次未重跑应用测试、连接真实模型或部署服务；测试章节描述现有测试实现，不作为本次执行结果。

## 13. LangGraph 与完整请求流程

本章依据 2026-10-27 工作区源码。流程步骤与真正注册的 LangGraph 节点分别展示；图中一个方框不代表一个独立 Agent。

### 13.1 从 HTTP 到响应

入口为 [routers/chat.py](../backend/app/routers/chat.py)，编排为 [runtime.py](../backend/app/agents/runtime.py)。数据库 projects.expert 决定专家指令和工具白名单，不能由用户消息自行扩权。

```mermaid
flowchart TD
    A["POST project chat"] --> B{"Agent 开关开启且专家受支持？"}
    B -->|否| L["原有 document chat 路径"]
    B -->|是| C["授权、配置、AgentContext、工具白名单"]
    C --> D["可选 Query Expansion"]
    D --> E["强制 search_knowledge：top_k = 5"]
    E --> F{"初始结果含 error？"}
    F -->|是| X["请求失败，不进入主图回答"]
    F -->|否，包括空来源| G["LangGraph 主图"]
    G --> H["verify_answer：核验与有限返工"]
    H --> I["validate_sources：权限、版本、原文检查"]
    I --> J["ChatResponse：答案、来源、核验、检索评分"]
```

runtime 先建立受控的专家 system message，再追加 history 和当前 query。客户端历史仅 assistant 保留该角色，其他角色转为 user，因此客户端 system 不会变为受信任系统指令。CURRENT_MODEL_ADMISSION / CURRENT_MODEL_SETTLEMENT 将嵌套模型调用纳入请求预算，finally 恢复这些 ContextVar。

初始检索在图外通过 execute_tools 执行，固定请求 5 条，计入工具预算；不能把接口传入的 top_k 直接当作初始实际请求数量。返回数量还可能因命中不足或准入缩减而少于 5。模型不能跳过初始检索；空来源不等于工具失败。

### 13.2 实际注册的 LangGraph 拓扑

源码：[graph.py](../backend/app/agents/graph.py)、[nodes.py](../backend/app/agents/nodes.py)。

```mermaid
flowchart LR
    S([START]) --> A["agent / call_model"]
    A --> R{"next_step：末条消息有 tool_calls？"}
    R -->|是| T["tools / execute_tools"]
    T --> A
    R -->|否| E([END])
```

仅注册 agent、tools 两个节点。Grader 是 agent 节点内部调用；首轮检索、最终核验由 runtime 编排，不是这个图中的独立节点。execute_tools 顺序执行批次，不是并行 ToolNode。

| 对象 | 实际职责 |
| --- | --- |
| AgentState.messages | 当前消息列表；节点返回完整更新列表，没有 add_messages reducer |
| AgentState.rounds | agent 节点轮数，不是模型调用数或工具次数 |
| AgentState.phase | 可选阶段；revision 前缀启用返工行为 |
| AgentContext | 请求级受控身份、设置、预算、来源、版本、缓存和 Grader 状态 |
| next_step | 仅根据最后消息有无 tool_calls 返回 tools 或 END |
| recursion_limit | max_rounds * 2 + 2，另有业务预算保护 |

每请求构建图，没有 checkpointer、跨请求恢复或持久化图状态。一次 agent 节点可能只注入工具调用，也可能先调用决策模型再调用回答模型，不能将默认 6 轮解释为 6 次 LLM 调用。

### 13.3 agent 节点的执行顺序与终止

```mermaid
flowchart TD
    A["授权、轮数检查；移除旧评分反馈"] --> B{"revision 阶段？"}
    B -->|否| C["Grader；预算允许时追加最新评分反馈"]
    B -->|是| D["跳过 Grader"]
    C --> E["计算 finishing"]
    D --> E
    E --> F{"满足一次自动补检索条件？"}
    F -->|是| G["后端注入 search_knowledge tool_call"]
    F -->|否| H{"finishing？"}
    H -->|是| I["清空工具，调用 answer 或 revision 模型"]
    H -->|否| J["decision：选择工具或准备回答"]
    J --> K{"ready_to_answer？"}
    K -->|是| L["无工具调用 answer 模型"]
    K -->|否| M["保留模型 tool_calls"]
    G --> N["返回状态；next_step 路由"]
    I --> N
    L --> N
    M --> N
```

finishing 在以下任一情况成立：stalled_steps >= 2；到达最后允许轮次；工具次数达到上限；没有工具 schema；decision 的预算准入失败。超过 max_rounds 则直接抛 AgentBudgetExceeded。finishing 关闭工具并要求基于已有证据回答、说明缺口；模型仍请求工具会被拒绝。

[model.py](../backend/app/agents/model.py) 在 decision 阶段要求只调用工具或回复 READY，但代码实际按“无 tool_calls”转换为 ready_to_answer，并非严格逐字核对 READY。call_model 随后在 answer 阶段单独生成答案，避免长答案占用默认 1024 的决策输出额度。

模型输出影响常规探索；后端能强制补检索或关闭工具；Conditional Edge 执行最终路由。END 仅表示当前图退出，不保证证据充分或回答正确，主图退出后还有核验。

### 13.4 Query Expansion、Evidence Grader 与补检索

源码：[query_expansion_service.py](../backend/app/services/rag/query_expansion_service.py)、[retrieval_grader_service.py](../backend/app/services/rag/retrieval_grader_service.py)、[retrieval_grading.py](../backend/app/schemas/retrieval_grading.py)。详见 [检索专题](agentic-retrieval.md)。

| 阶段 | 输入 | 结果与约束 |
| --- | --- | --- |
| 初始 Expansion | 原问题、授权概念关联提示 | 一次可选模型调用，最多 5 个英文相关词；最多 20 条关联及 4000 UTF-8 bytes 概念提示 |
| Grader | 原问题、ctx.sources 原文 | LLM 返回 coverage、passages、missing_aspects、suggested_query |
| 后端评分校验 | JSON 与实际证据 ID 集合 | Pydantic 结构检查、ID 精确匹配、无遗漏重复及部分一致性规则 |
| 自动补检索 | 原问题和建议检索重点 | 后端最多注入一次调用，固定 top_k=5 |
| 评分反馈 | 覆盖状态、缺失方面、无关片段 ID 等 | 作为可出错元数据提示主模型，不替换原文或检索分数 |

Grader 使用所选 chat model 的独立调用，不是规则分类器；结构检查不能证明语义判定正确。coverage 包括 sufficient、partial、insufficient，技术失败或限额无法评分时用 unavailable，不视为通过。

问题和证据集合的 SHA256 指纹相同时复用评分；每请求最多两次 Grader 模型调用。无来源时直接返回 insufficient，不调用模型。单次最多评估 20 个完整片段及 24000 UTF-8 bytes 序列化证据；有遗漏时将子集的 sufficient 降为 partial，不能假称全部证据已评估。

自动补检索同时要求 coverage 为 partial/insufficient、suggested_query 非空、retrieval_retry_used 为 false、尚未 finishing、工具可用，以及新 query 长度 <=4000 且规范化后未查询过。拼接规则：

```python
query = ctx.question + "\nAdditional retrieval focus: " + report["suggested_query"].strip()
# 服务端注入，而非再次要求主 LLM 决定是否执行
arguments = {"query": query, "document_ids": scope, "top_k": 5}
```

scope 是最近一次合法 search_knowledge 的 document_ids。保留原问题、沿用文档范围并追加焦点，既不是原样重试，也不是自动递增 Top-K。补检索不重复执行初始 Expansion。Grader 提示词要求不得改变实体、否定或 must/may 约束；这些语义约束主要靠提示词，不能说代码完全保证无查询偏移。

自动补检索最多一次不等于 Agent 后续只允许一次搜索。主模型仍可在剩余预算中自主检索；Search 允许 top_k 为 1–20。没有建议 Query 时也可能依据缺口反馈自行选择工具。

### 13.5 回答核验及返工

源码：[verification.py](../backend/app/agents/verification.py)。Grader 检查回答前的证据覆盖；Verifier 检查生成后的回答是否受来源支持。

```mermaid
flowchart TD
    A["主图候选答案"] --> B["classify_answer：问题、答案、完整来源"]
    B --> C{"核验结果"}
    C -->|supported| Z["保留答案和报告"]
    C -->|技术失败| U["status = unavailable"]
    C -->|insufficient| V["停止：证据不足或已达返工上限"]
    C -->|partially_supported / contradicted| D{"反馈、次数及预算允许？"}
    D -->|否| Z
    D -->|是| E["build_agent(ctx, {})：无工具返工"]
    E --> F{"answer、changes 合法且答案已改变？"}
    F -->|否| Z
    F -->|是| G["携带原反馈与 changes 再核验"]
    G --> B
    U --> Z
    V --> Z
```

默认最多一次返工，可配置 0–3。while 循环由 verification_revisions 与实际分支控制；不能因配置存在 verification_rounds/verification_tools 字段，就宣称当前 Verifier 会循环调用工具。核验 tools=[]；返工复用同一图构建器但传空工具字典，以 revision 阶段跳过 Grader。

返工必须返回 JSON answer 和非空 changes。仅重复原答案会标记 revision_not_applied；下一次核验还要求 feedback_resolved=true 才允许 supported。changes 是待核对陈述，不是修复证明。无法核验时保留未验证状态；技术失败、证据不足、预算用尽和取消有不同语义。

## 14. Context compaction 与预算管理

### 14.1 当前能力与未实现能力

**当前 Agent 没有调用 LLM 自动总结旧对话，再用摘要替换历史的机制。**这里的 compaction 主要是 [observations.py](../backend/app/agents/observations.py) 的确定性工具结果压缩，加上缓存和预算准入。

| 能力 | 当前状态 |
| --- | --- |
| 重复来源正文仅完整出现一次，后续使用引用 | 已实现 |
| 同参数工具结果复用请求内缓存 | 已实现 |
| 超预算时保留较少的完整检索片段 | 已实现 |
| 清除旧 retrieval_assessment 并尝试附加最新反馈 | 已实现 |
| LLM 总结旧 user/assistant 对话历史 | 未实现 |
| 滑动窗口删除旧轮次或逐消息截断 | 当前 Agent 路径未实现 |
| checkpointer、跨请求摘要记忆和恢复 | 未实现 |
| 文档摘要与层级读文档 | 属于其他业务流程，不等于对话 compaction |

### 14.2 消息视图与完整证据视图

AgentState.messages 是发送给模型的消息列表；AgentContext.sources 按 (document_id, chunk_index) 保存完整原文。known_sources 从历史 tool 消息中读取 sources，按 (document_id, chunk_index, content) 三元组判断原文重复；相同 ID 但内容不同不能直接折叠。

compact_result 在新 observation 编码时保留首次原文；重复条目移除 content，写入 content_reference。同一批结果内部也去重，保留其他来源字段，不生成摘要、不改写原文。简化示例：

```json
{
  "sources": [{
    "document_id": 7,
    "filename": "lesson.md",
    "chunk_index": 0,
    "content_reference": "Earlier tool evidence: [lesson.md | Chunk #0]"
  }]
}
```

该引用指向 messages 中之前已有的完整 tool 证据，不是外部 URL 或自动取回机制。ctx.sources 仍保留全文，供核验、权限检查和最终返回。因此未来若引入滑动窗口，不能直接删除引用所依赖的旧消息，否则模型只看到引用而无法看到原文。

### 14.3 缓存、准入和片段缩减

```mermaid
flowchart TD
    A["校验并规范化工具参数"] --> B{"请求内工具缓存命中？"}
    B -->|是| C["复用结果并验证来源"]
    B -->|否| D["执行工具"]
    C --> E["compact_result：重复原文引用化"]
    D --> E
    E --> F{"结果字节数和下一轮上下文都符合预算？"}
    F -->|是| J["追加 tool observation"]
    F -->|否| G{"search_knowledge / read_passages？"}
    G -->|是| H["尝试保留完整片段，记录遗漏"]
    H --> I{"缩减后可准入？"}
    I -->|是| J
    I -->|否| K["evidence_budget 错误，恢复新增来源"]
    G -->|否| K
    J --> L["计算新增证据与 stalled_steps"]
    K --> L
```

缓存 key 为工具名和规范化参数 JSON；search_knowledge 的 query 去除首尾空白、document_ids 排序去重、缺省 top_k 补为 ctx.top_k。缓存命中仍计入工具次数，可增加停滞计数，但不再次执行检索。成功且不含 sources 的缓存结果可变为 result_reference。

admit_result 检查两个条件：编码后的单条工具结果 <=18000 UTF-8 bytes；全部现有 messages、新 observation 和工具 schema 能进入下一轮，并额外预留 1024。重复引用化在计算大小时已经生效。

只有 search_knowledge/read_passages 有完整片段缩减路径。按原顺序逐条尝试，放不下则跳过，后面更小的片段仍可能加入；不截断正文，也不是再排序。返回 budget_limited、returned_count、omitted_count。Top-K 是请求数，不保证模型最终获得该数量。

无法准入则返回 evidence_budget，execute_tools 恢复本次新增 sources/requirements。部分准入成功时仅保留原有来源及本次实际接收的新增来源，避免把未交给模型的新增材料放进最终引用列表。

### 14.4 上下文 units 与真实 tokens 的区别

源码：[context.py](../backend/app/agents/context.py)、[document_chat.py](../backend/app/core/document_chat.py)、[config.py](../backend/app/agents/config.py)。

输入计量是保守 UTF-8 字节准入单位，不是精确 tokenizer 或供应商 input token usage。messages、工具 schema、tool-call arguments 一并序列化计量；input_units 还加入 framing 余量。概念公式：

```text
输入估算单位 + 本阶段输出配额 + safety 余量 <= context 配额
```

基础 safety=512。ctx.fits 在其上追加 reserve；工具结果 reserve=1024，评分反馈 reserve=512。fits 使用默认回答输出额度；实际模型调用还由 _admit 根据 phase_limits 检查。中文多字节文本消耗更多输入单位，因此不能将 units 直接解释为真实 token 数。

| 配置 | 默认值 | 含义 |
| --- | --- | --- |
| AGENT_CONTEXT_UNITS | 65536 | 单次上下文准入配额 |
| AGENT_OUTPUT_TOKENS | 4096 | 正常答案输出 |
| AGENT_DECISION_OUTPUT_TOKENS | 1024 | 工具决策输出 |
| AGENT_MAX_ROUNDS | 6 | 主图 agent 节点轮数 |
| AGENT_MAX_TOOL_CALLS | 8 | 工具次数，包含初始检索 |
| AGENT_MAX_MODEL_CALLS | 12 | 请求累计模型调用限制 |
| AGENT_MAX_TOTAL_INPUT_UNITS | 300000 | 累计输入量；重复发送历史会重复计量 |
| AGENT_MAX_TOTAL_OUTPUT_TOKENS | 20000 | 累计输出预留/结算限制 |
| AGENT_TIMEOUT_SECONDS | 180 | 请求总时限 |
| tool_result_bytes | 18000 | AgentConfig 字段，当前 load() 没有对应环境变量映射 |

阶段默认输出/超时：Expansion 512/10 秒，Grading 1536/15 秒，Verification 1024/30 秒，Revision 4096/60 秒；正常 Answer 超时 60 秒。上述为源码默认值，未读取用户实际部署环境。

### 14.5 预算预留、停滞和退出

decision/tool/expansion/grading 为之后的回答和核验预留两次模型调用及相应输入、输出、时间预算；answer/revision 为核验预留一次。charge 在调用前计入请求数、输入量和最大输出；settle 仅在供应商返回有效正整数输出 usage 时以实际使用量替换该次预留。usage 缺失或不可信时不退款。

因此总预算尚未耗尽也可能关闭探索，以保留回答和核验机会；这不保证后续调用一定成功。ctx.check 另外处理取消和总时限。

工具失败、缓存复用，或 search_knowledge/read_passages 没新增证据时增加 stalled_steps；有进展则归零。连续两次停滞后进入 finishing，关闭工具并要求说明局限。权限或版本变化、取消等可以直接中止请求，不必经过 next_step 的正常 END。

### 14.6 长对话的实际限制与后续扩展

当前 history 不进行语义压缩。去重只减少新增冗余，不能让任意长历史进入固定窗口。初始历史已超长时可能无法准入初始结果或模型调用，返回预算错误，而不是偷偷总结后继续。

response_truncated 是模型输出达到长度上限，和输入 compaction 不同。文档摘要、层级阅读的 notes 也不能证明已具备聊天自动压缩。

若以后增加摘要，需要另外实现并验证：保留原问题和未决任务；维护 tool_call 与 tool_result 配对；摘要标记为可出错衍生信息；来源 ID 映射回原文；淘汰旧原文消息时重建引用；摘要调用计入预算。以上均是后续设计要求，不能作为当前功能宣传。

## 15. Academic Skill 的实际机制

### 15.1 专家路由与 Skill 加载

[专家注册](../backend/app/agents/experts/__init__.py) 包含 Basic、Academic、Requirement。[工具注册](../backend/app/agents/tools/registry.py) 按专家白名单筛选并检查重复/未知工具，全文开关还能移除相关工具。

Academic 通过 [skills/__init__.py](../backend/app/agents/skills/__init__.py) 从仓库固定路径读取 [review-mistakes/SKILL.md](../backend/app/agents/skills/review-mistakes/SKILL.md)，去掉 frontmatter，把正文拼入专家系统指令。当前不是后端按 description 动态检索并加载 Skill；name/description 没有被加载器用于匹配。模型根据已经注入的正文和请求决定何时执行复习流程，Skill 不能扩大工具权限。

### 15.2 错题复习流程与 Diagnosis 边界

```mermaid
flowchart LR
    A["学生要求复习错题"] --> B["list_mistakes 定位记录"]
    B --> C["按需查询 progress / review attempts"]
    C --> D["read_concept 或复用充分原文"]
    D --> E{"题目、答案键、原文有争议？"}
    E -->|有| F["指出可能题目问题"]
    E -->|无| G["观察事实与暂定诊断"]
    G --> H{"原因明确？"}
    H -->|否| I["一个诊断问题；结束本轮等待学生"]
    H -->|是| J["针对性讲解或未保存练习草稿"]
```

这是提示词指导的语义流程，不是新增的 LangGraph 节点；runtime 仍会先强制初始 RAG。Skill 的 Start with list_mistakes 表示错题复习行为的优先查询，并不覆盖后端启动顺序。

Skill 明确要求区分自评困难、客观错误和部分得分；单次答错不能证明稳定误区；同题多次尝试不是独立掌握证据；后续正确回答应修正对早期错误的解释。未记录的作答时间、置信度、提示使用和动机不能推断。历史题目 payload 是当前存储题目，不保证不可变快照；答案键与模型核验也可能错误。

当前 Diagnosis 是自然语言的观察、暂定解释、下一步及局限说明；此 Skill 路径没有独立结构化 Diagnosis schema、诊断持久化表或确定性误区分类器。检索评分 JSON 不能当作学生诊断结构。

Study 尝试记录可跨会话重读；Skill 自己不保存诊断、聊天回答、复习计划或提醒。draft_practice 是未保存草稿，不能声称已记分或更新掌握度。提出问题等待学生后正常结束当前图，不代表教学任务永久完成。

## 16. 维护与验证说明

### 16.1 源码和现有测试对应

| 行为 | 主要源码 | 现有测试 |
| --- | --- | --- |
| 图循环、模型决策与预算 | agents/graph.py、nodes.py、model.py、context.py | backend/unit_tests/agents_tests.py |
| 原文引用化、完整片段缩减 | agents/observations.py | agents_tests.py |
| Grader 两次上限、自动补检索一次 | retrieval_grader_service.py、nodes.py | backend/unit_tests/test_retrieval_grader.py |
| 初始相关词生成与失败降级 | query_expansion_service.py | backend/unit_tests/test_query_expansion.py |
| 答案核验、返工与失败状态 | agents/verification.py | backend/unit_tests/test_verification.py |

已有相关用例包括 test_retrieval_admits_whole_passages_and_reports_omissions、test_new_tool_evidence_cannot_overflow_the_next_model_call、test_context_and_cumulative_budgets、test_low_budget_finishes_graph_without_another_tool_decision，以及 Grader 的 test_grader_routes_one_followup_with_original_question_and_document_scope。

在安装好后端依赖的环境，从仓库根目录运行：

```bash
python -m pytest -c backend/pytest.ini backend/unit_tests/agents_tests.py backend/unit_tests/test_retrieval_grader.py backend/unit_tests/test_query_expansion.py backend/unit_tests/test_verification.py
```

以上为相关离线单元测试入口；数据库集成测试需要相应基础设施与配置。测试存在不等于本次文档更新已重新运行通过。

### 16.2 技术评估不能替代学习效果实验

[evaluation/README.md](../evaluation/README.md) 记录 RAG、Agent、Expansion、Reranker、Grader 的对照与消融方法。内部 Grader/Verifier 判断不是独立正确率标签。检索召回和回答支持性提升不等于学生保持、迁移或误区改善；后者需要以学习者为对象的对照实验。

### 16.3 本次更新范围

本次依据源码阅读更新 Agent 总览、runtime 说明，补充流程图、上下文压缩、Skill 和维护说明。未修改业务代码，没有新增自动摘要、持久化图记忆或结构化诊断。第 12 章保留历史生成的清单和统计，未将其冒称当前全量索引。

文档使用 Mermaid 代码块，需支持 Mermaid 的 Markdown 查看器渲染。本次验证范围为文档结构、源码链接和关键行为对照；不包含真实模型调用、部署或学习效果验证。
