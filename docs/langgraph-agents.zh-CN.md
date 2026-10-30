# Basic 和 Academic Agent 技术说明

Basic 和 Academic 的聊天入口使用 LangGraph 1.2.16。服务器先强制检索当前项目，再由模型根据用户目标选择后续工具，读取工具结果后继续决策，直到输出答案或达到执行限制。现有文档入库、检索、全文分析、概念和学习服务继续提供底层能力。本文已按 2026-10-18 的工作区实现更新。

第一版默认开启 Agent，保留配置回退。Academic 支持生成经过来源检查的练习草稿；草稿不会写入题库或改变学习进度。需要持久化练习时，继续使用现有 Study 界面。Requirement 和 Enterprise 继续使用原聊天服务，没有实现新的专家 Agent。

## 架构与职责

```mermaid
flowchart TD
    UI[React 聊天界面] --> API[FastAPI chat 路由]
    API --> AUTH[验证用户与项目]
    AUTH --> MODE{数据库中的专家模式}
    MODE -->|Basic 或 Academic 且 Agent 开启| RUN[可取消的 Agent 执行]
    MODE -->|其他模式或关闭 Agent| OLD[原 document chat 服务]
    RUN --> EXP[可选查询扩展：最多一次]
    EXP --> RAG[强制执行 search_knowledge]
    RAG --> AGENT[模型决定下一步]
    AGENT -->|工具调用| TOOLS[参数校验与授权工具]
    TOOLS --> SERVICES[现有业务服务]
    SERVICES --> OBS[工具结果加入消息]
    OBS --> AGENT
    AGENT -->|最终答案| CHECK[重新校验来源与访问权限]
    CHECK --> RESPONSE[ChatResponse]
```

图包含 `agent` 和 `tools` 两个节点。条件边检查最新 assistant 消息是否带有 `tool_calls`；有调用则执行工具并回到模型，没有调用则结束。节点执行的是实际 LangGraph `StateGraph`，不是以固定 Python 顺序调用冒充 Agent。

专家模式由服务器读取的 `projects.expert` 决定。HTTP 请求和模型参数都不能覆盖专家模式。两个专家共享图结构，各自在定义文件中声明指令和 `tool_names` 白名单。当前没有 Supervisor、跨专家委派或多 Agent 讨论。

| 层级 | 文件 | 职责 |
| --- | --- | --- |
| HTTP 入口 | `backend/app/routers/chat.py` | 认证、项目检查、Agent 与旧服务分派、HTTP 错误映射 |
| 执行入口 | `backend/app/agents/runtime.py` | 加载用户模型设置、专家选择、构造消息、执行图、校验来源 |
| 图定义 | `backend/app/agents/graph.py` | 只连接模型节点、工具节点和条件边 |
| 节点执行 | `backend/app/agents/nodes.py` | 单轮模型决策、参数校验、工具执行和下一步判断 |
| 状态 | `backend/app/agents/state.py` | 当前请求的消息和模型决策轮数 |
| 配置 | `backend/app/agents/config.py` | Agent 开关、默认预算和环境变量校验 |
| 可信上下文 | `backend/app/agents/context.py` | 用户与项目身份、配置、模型预算、文档版本和来源记录 |
| 专家定义 | `backend/app/agents/experts/` | 公共指令、Basic 定义、Academic 定义和专家注册 |
| 工具实现 | `backend/app/agents/tools/` | 按文档与学习领域分组的工具、参数及公共定义 |
| 工具注册 | `backend/app/agents/tools/registry.py` | 按专家白名单装配工具，拒绝重复或不存在的工具名 |
| 模型适配 | `backend/app/agents/model.py` | 原生工具调用解析及 Ollama 消息转换 |
| HTTP 生命周期 | `backend/app/services/llm/cancellable_chat_service.py` | 异步 HTTP、连接断开监测、超时、模型任务取消与回收 |
| 执行事件 | `backend/app/services/agent_progress.py` | 请求级进度、NDJSON 输出及流断开后的任务回收 |

模型通过工具访问项目数据，不生成 SQL，不获取数据库连接，不接收 API Key。工具调用身份从可信上下文注入。

## 强制 RAG、evidence 与回答语言

`runtime.py` 在可选查询扩展之后、第一次回答决策之前构造服务端控制的 `search_knowledge` 调用，
复用 `execute_tools()` 执行。检索使用当前项目、认证用户、当前 `query` 和请求的
`mode`；首轮固定请求 5 个片段，不传 `document_ids`，范围是整个授权项目。
后续模型可按证据缺口把 `top_k` 调整到 1–20；实际结果可能少于请求数量。
真实工具结果以 assistant tool-call / tool-result 消息对进入模型上下文，同时登记
`ctx.sources`。这一步计入工具次数和总时间，不占模型决策轮数。

初始检索抛错或返回工具预算错误时停止生成，不静默转为无检索回答。
成功检索但 `sources=[]` 时仍允许模型继续；提示词要求明确说明缺少项目证据，
并标记一般知识解释。检索服务可能返回零分回退片段，因此非空 sources 也不保证相关性。
模型可继续检索、读取片段或使用 Academic 工具。只有启用全文读取开关时才暴露
`read_document`；`analyze_document` 还要求启用文档路由开关。

相同工具和规范化参数的结果在单次请求内复用，复用前仍检查来源权限和版本。
消息中重复出现的相同原文使用 `content_reference` 指向此前完整片段，不重复发送正文。
连续两次工具调用失败、复用旧结果或未找到新片段后，下一轮关闭工具并要求模型基于
已有证据回答、说明不足；达到最后一个模型轮次或工具次数上限时也采用此方式。

来源以 `(document_id, chunk_index)` 去重。同一原文被检索后再读取时，
不会用 `score=None` 覆盖已有分数；分数来自检索的 `rrf_score`，不是答案质量分。
未经检索的原文允许 `score=null`。前端显示四位小数的 `retrieval score`，
无分数时显示 `not retrieval-scored`；全文回答也保留可展开的 chunk 原文。
来源列表记录实际提供的材料，不等同于逐句核验通过的引用。

Agent 提示词要求正文使用 `[filename | Chunk #index]` 引用实际工具来源。
Agent、旧 RAG、全文直接回答和分层最终回答的语言提示均以当前问题为准，
不跟随资料或历史语言；当前问题明确指定另一输出语言时遵循该要求。
文件名、引用编号、代码和直接引述保持原样。这些是生成指令，尚无自动语言检测、
翻译重试或正文引用语义校验，仍需真实模型验证。

前端 `ChatMarkdown.tsx` 使用 `react-markdown` 与 `remark-gfm` 渲染 assistant
正常回答中的标题、列表、加粗、代码块和表格；用户输入和错误消息保持普通文本。
没有启用原始 HTML 执行。`SourcesAccordion.tsx` 继续独立显示原始 evidence。

## 实时执行状态

聊天页面通过同一个 POST `/api/projects/{project_id}/chat` 请求发送
`Accept: application/x-ndjson`，订阅 Basic/Academic Agent 的真实执行事件：

- `retrieval`：Using RAG，调用 `search_knowledge`。
- `tool`：Calling 工具名，例如 `read_passages`、`draft_practice`。
- `model`：模型生成回答或选择下一步工具。
- `validation`：最终来源和权限校验。

每步具有 `running`、`completed` 或 `failed` 状态。事件只包含步骤 ID、阶段、
状态和工具名，不包含提示词、模型内部推理、凭据或工具原始结果。最终 `result`
事件仍返回原有 ChatResponse，包括回答、sources 和评分；失败通过 `error` 事件返回。
空行是保活消息。普通客户端不发送该 Accept 时，继续收到原有 JSON 响应。
其他专家及关闭 Agent 的回退路径也保持原有 JSON 协议。

生成期间实时展示步骤，结束后在消息的 Agent activity 中保留可展开记录。
这些记录只存在于当前页面的消息状态中，不是数据库持久化的 LangGraph checkpoint，
不提供刷新后恢复执行的能力。断开连接继续取消并回收正在运行的任务。

NDJSON 是逐行 JSON，不是 SSE，也不是逐 token 输出。例如一次仅检索后回答的请求
会依次发出 retrieval、model、validation 的状态，最后发出 result：

```jsonl
{"type":"progress","data":{"id":"tool-1","stage":"retrieval","tool":"search_knowledge","status":"running"}}
{"type":"progress","data":{"id":"tool-1","stage":"retrieval","tool":"search_knowledge","status":"completed"}}
{"type":"progress","data":{"id":"model-1","stage":"model","status":"running"}}
{"type":"progress","data":{"id":"model-1","stage":"model","status":"completed"}}
{"type":"progress","data":{"id":"validate-sources","stage":"validation","status":"running"}}
{"type":"progress","data":{"id":"validate-sources","stage":"validation","status":"completed"}}
```

后续 `result.data` 是完整 ChatResponse；失败终止事件形如
`{"type":"error","detail":"Retrieval unavailable"}`，不再附带成功答案。
流开始前仍按 HTTP 返回认证、项目权限及请求校验错误；流开始后 HTTP 状态通常已是
200，客户端必须读取终止事件，不能仅凭 HTTP 200 判断成功。每 10 秒无事件发送空行保活。
步骤 ID 仅在本次请求内有效；前端按 ID 更新状态，流提前结束且无 result 时显示错误。

## 目录导航

目录按“入口、执行、专家、工具”组织：

```text
backend/app/agents/
├── runtime.py             一次请求的入口与收尾
├── graph.py               图的连接关系
├── nodes.py               图节点的执行逻辑
├── state.py               图中传递的消息与轮数
├── context.py             可信身份、来源记录与运行预算
├── config.py              开关与预算配置
├── model.py               模型协议适配
│
├── experts/
│   ├── __init__.py        EXPERTS 注册表
│   ├── base.py            Expert 数据类型、公共指令与文档工具名
│   ├── basic.py           Basic 指令与工具白名单
│   └── academic.py        Academic 指令与工具白名单
│
└── tools/
    ├── __init__.py        对外导出 make_tools 与公共类型
    ├── base.py            Tool、严格参数基类、分页和来源格式化
    ├── registry.py        工具装配与白名单检查
    ├── documents.py       文档检索、片段读取、全文分析及对应参数
    └── academic.py        概念、进度、练习草稿及对应参数
```

阅读主线是 `runtime.py → graph.py → nodes.py → tools/`。修改专家行为时，从 `experts/basic.py` 或 `experts/academic.py` 开始；修改工具业务时，进入对应领域的工具文件；修改调用次数或超时时，查看 `config.py`。

专家文件只声明“是谁、遵循什么指令、能使用哪些工具”，不调用数据库或模型。工具文件只实现业务能力，不决定哪个专家有权使用。`tools/registry.py` 将两者连接，工具白名单中的名字必须存在且不能重复。

公共参数 `Arguments`、`Page` 在 `tools/base.py`；`Document`、`Search` 等文档参数与文档工具放在一起；`Concept`、`Practice` 与学习工具放在一起。这样修改某个工具时，参数和实现可以在同一文件内阅读。

原来的 `experts.py`、`tools.py` 已分别替换为同名 Python 包。`from app.agents.experts import EXPERTS` 和 `from app.agents.tools import make_tools` 继续有效。测试替身应指向实际定义模块，例如 `app.agents.tools.academic.bounded_chat`。

## 与原有流程的关系

原问答由固定入口选择局部检索、全文回答或分层分析。Agent 在服务端强制首轮检索后，可以自主列出文件、补充检索、读取邻近段落，或调用整份文档分析工具。一个请求可以包含多次工具调用。

文档上传仍然使用既有后台流程：预处理、分块、摘要、向量、概念提取。用户上传文件后需要稳定完成这些处理，不需要由模型判断是否执行。

`study_service.py` 拆出 `prepare_study_items()`，负责选概念、取来源、生成、去重和验证，返回 `Prepared`。现有 `generate_study_items()` 继续调用准备函数并保存结果，因此原学习接口保留保存行为。Agent 调用准备函数生成草稿，不调用保存函数。

## Basic 工具契约

| 工具 | 参数 | 行为与范围 |
| --- | --- | --- |
| `list_documents` | `offset`、`limit` | 返回当前项目文件 ID、名称、状态和块数量；分页，每页最多 20 项 |
| `search_knowledge` | `query`、可选 `document_ids`、`top_k` | 调用既有混合检索服务；文件过滤最多 10 个，Top K 最多 20 |
| `read_passages` | `document_id`、`start_chunk`、`count` | 读取已就绪文档的连续原始块；一次最多 10 块 |
| `read_document` | `document_id` | 读取已保存且通过完整性校验的完整 Markdown；超出工具预算时要求改用分析工具 |
| `analyze_document` | `document_id`、`question` | 复用原全文和分层问答服务，返回整体分析及对应来源 |

所有工具参数使用 Pydantic 严格类型校验，禁止额外字段。模型传入 `user_id` 或 `project_id` 会被拒绝。

`search_knowledge` 沿用请求的检索 `mode` 和默认 `top_k`，也保留原检索服务的降级策略。因此命中某个片段不代表该片段足以支持所有结论；返回结果明确标注检索片段不等于完整文档覆盖。

`read_document` 需要 `DOCUMENT_FULLTEXT_CHAT_ENABLED=true`，并要求上传时已经保存全文。它会调用既有全文校验，拒绝缺失、部分转换或不一致的记录。工具预算不足时不会静默裁掉文档尾部。

`analyze_document` 需要既有路由和全文回答开关。其内部保留原意图识别、模型配置档案、上下文限制及可选分层处理。只有返回 `fulltext_direct` 或 `fulltext_hierarchical` 才作为完成的整体分析；澄清、局部回退或配置不足会返回明确的未完成结果。返回来源必须属于模型请求的那个文件。

## Academic 的额外工具

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `list_concepts` | `offset`、`limit` | 列出项目概念、描述及来源数量 |
| `read_concept` | `concept_id` | 返回概念解释及最多六个原始来源片段，同时给出总片段数 |
| `get_learning_progress` | `offset`、`limit` | 返回掌握度、练习次数和已有题目数量；已练习概念按掌握度升序，未练习概念随后 |
| `draft_practice` | `kind`、`concept_ids`、`count` | 对一至三个概念生成最多十个闪卡或测验草稿 |

掌握度沿用现有服务：最近最多五次作答的正确比例；没有练习时为 `null`。Agent 不自行推断或修改该数值。

练习草稿遵循以下规则：

1. 先验证概念属于当前用户的当前项目，并记录相关文档版本。
2. 复用现有生成与验证服务，模型调用进入同一个请求预算和取消机制。
3. 只返回 `verified=true` 的题目。验证失败、未验证或被判定不支持的题目不进入草稿结果。
4. 返回 `saved=false`、实际题目数、请求数量和来源；不足数量不伪装成完整生成。
5. 不保存题目、答案尝试或学习进度。题目中的答案和解释属于草稿内容，不是可在现有 QuizRunner 中提交的持久化题目。

如果关闭 `STUDY_VERIFY`，原 Study 功能仍按自身配置运行，但 Agent 草稿没有经过正向验证的条目可返回。模型检查也不等于事实正确性的证明。

例如用户提出“找出我较弱的知识点，出三道题”，Academic 可以先调用学习进度工具，选定概念后读取资料，再调用草稿工具，最后说明题目是未保存草稿。执行顺序由模型决定，不保证每次调用完全相同的工具组合。

## 状态与消息协议

`AgentState` 仅包含：

```python
class AgentState(TypedDict):
    messages: list[dict]
    rounds: int
```

消息使用可序列化的原生聊天字典，包含 `system`、`user`、`assistant` 和 `tool`。内部工具调用统一使用 OpenAI 风格的调用 ID 与 JSON 参数字符串；Ollama 请求由适配层转成参数对象，工具结果使用 `tool_name`。

每个工具调用都得到带匹配 ID 的工具结果，再交回模型。多个工具请求顺序执行，便于共享预算和权限检查；当前不并行执行工具。

客户端历史中的 `system` 角色被转换成 `user`，只有服务器生成的专家指令是 system。客户端历史仍然是未经证明的输入，不能替代数据库来源或工具结果。

`AgentContext` 保存当前认证身份、项目、模型配置、运行预算和来源。图通过 `functools.partial` 绑定节点上下文，工具通过请求级工厂绑定上下文，不放进 State。当前图为每次请求单独构建，避免共享用户上下文。

本版没有 checkpointer、`thread_id` 或服务端聊天历史表；State 只在当前请求内存在。前端继续按原接口发送历史。刷新页面后的恢复、断点续跑和长期记忆尚未实现，也不需要修改 `init.sql` 或 `fulltext_schema.sql`。

## 模型与取消机制

依赖固定为 `langgraph==1.2.16`。直接使用 `StateGraph`，模型适配继续使用现有 HTTP 通道，不要求替换全部 service 为 LangChain 组件，也不要求 LangSmith 账户。

支持两类协议：

| Provider | 端点 | 工具调用形式 |
| --- | --- | --- |
| `online`、`openai`、`custom` | 兼容 `chat/completions` 的接口 | `tools` 请求字段，`tool_calls` 响应，匹配调用 ID |
| `ollama` | `/api/chat` | `tools` 请求字段，参数对象和 `tool_name` 结果 |

所选模型及服务端必须支持原生工具调用。仅能生成普通文本的模型不一定能完成资料检索任务；本版没有启动时工具能力探测。错误或截断的工具响应会终止请求，不会静默回退成普通 RAG。

OpenAI 兼容响应要求工具调用完成原因是 `tool_calls`，最终文本完成原因是 `stop`；Ollama 要求 `done=true` 且 `done_reason=stop`。重复调用 ID、非法参数 JSON、空答案和异常终止均被拒绝。

`execute_cancellable()` 仍在受管理的线程中运行同步业务，模型 HTTP 在事件循环中执行。新增 `CURRENT_MODEL_ADMISSION` 在每次模型调用前计费，包括 Agent 决策以及工具内部的出题、验证、全文路由和分层分析调用。嵌套工具不另起一份无限预算。

客户端断开或总时限到达时，模型请求被取消并等待清理；请求范围内的数据库连接沿用已有取消机制。现有 Embedding 调用和 Ollama 配置检查仍使用同步 HTTP，不会立即被取消，清理可能等待它们结束。本版不声称所有外部操作都能在精确的 180 秒内停止。

## 执行预算

Query expansion now generates related English terms using saved document concepts,
including adjacent organizational roles, relationships and attributes. It runs once
before initial retrieval, with up to five terms, 512 output tokens and a 10-second timeout.
Initial retrieval still requests five chunks. The original question remains the answer target.

The retrieval grader labels individual passages and assesses collective coverage before
answer decisions. It can trigger one scoped follow-up search and makes at most two model
calls per request, each capped at 1536 output tokens and 15 seconds. All calls share the
existing request budget and preserve answer/verification capacity.

See [Agentic retrieval](agentic-retrieval.md) for the English implementation guide,
configuration, failure behavior, API contract and validation results.

| 限制 | 默认值 | 配置方式 |
| --- | --- | --- |
| Agent 开关 | `true` | `AGENTS_ENABLED` |
| 验证开关 | `true` | `VERIFICATION_ENABLED`，false 时直接返回原 agent 答案，`verification` 为 null |
| 验证返工次数 | 3 | `VERIFICATION_MAX_REVISIONS`，0 至 3 |
| 模型决策轮数 | 6 | `AGENT_MAX_ROUNDS`，1 至 12 |
| 工具调用数量 | 8 | `AGENT_MAX_TOOL_CALLS`，1 至 24 |
| 请求总时限 | 180 秒 | `AGENT_TIMEOUT_SECONDS`，10 至 180 |
| 每次输入上下文预算 | 65536 单位 | `AGENT_CONTEXT_UNITS`，4096 至 200000 |
| 工具决策输出 / 超时 | 1024 tokens / 30 秒 | `AGENT_DECISION_OUTPUT_TOKENS` / `AGENT_DECISION_TIMEOUT_SECONDS` |
| 最终回答输出 / 超时 | 4096 tokens / 60 秒 | `AGENT_OUTPUT_TOKENS` / `AGENT_ANSWER_TIMEOUT_SECONDS` |
| 核验输出 / 超时 | 1024 tokens / 30 秒 | `AGENT_VERIFICATION_OUTPUT_TOKENS` / `AGENT_VERIFICATION_TIMEOUT_SECONDS` |
| 修订输出 / 超时 | 4096 tokens / 60 秒 | `AGENT_REVISION_OUTPUT_TOKENS` / `AGENT_REVISION_TIMEOUT_SECONDS` |
| 自动修订次数 | 1 | `VERIFICATION_MAX_REVISIONS`，0 至 3 |
| 全部模型调用数量 | 12 | `AGENT_MAX_MODEL_CALLS`，包含工具内部模型调用 |
| 累计输入预算 | 300000 单位 | `AGENT_MAX_TOTAL_INPUT_UNITS` |
| 累计输出预算 | 20000 tokens | `AGENT_MAX_TOTAL_OUTPUT_TOKENS` |
| 单个工具结果大小 | 18000 UTF-8 字节 | `AgentConfig.tool_result_bytes` |

输入单位是序列化后的 UTF-8 字节数加固定开销，不是模型 tokenizer 测得的 tokens。消息、工具定义、工具调用参数及结果都参与检查。预算用于限制资源消耗，不能保证适配所有模型上下文窗口；应根据实际模型调小配置。

工具决策只选择工具或返回 READY，完整答案在独立调用中生成，避免被决策阶段的小输出额度截断。
探索阶段预留回答和一次核验的调用次数、输入、输出及时间；默认预留两次调用、131072 输入单位、5120 输出 tokens 和 90 秒。
回答或修订阶段继续预留下一次核验；剩余额度不足以探索时直接进入回答阶段。各阶段超时是上限，仍受请求总时限约束。

每次请求前按最大输出预留，响应后使用有效的 `usage.completion_tokens`（Ollama 为 `eval_count`）结算。
缺失、零值或无效用量保留原预留额，不把短响应推算成零成本；输入预算仍使用本地 UTF-8 单位。
核验缺少具体反馈、证据不足或无法为修订及复核提供预算时，保留已有答案和核验结论，不再循环生成。
默认最多修订一次并复核，修订阶段不再调用工具。

工具结果写入消息前会检查单条大小及下一次模型调用的上下文空间，并预留 1024 单位。
检索和片段读取超预算时保留能容纳的完整片段，通过 `budget_limited`、`returned_count`
和 `omitted_count` 说明限制，不截断片段正文；没有完整片段能容纳时返回要求缩小范围
的错误观察。未提供给模型的新增来源不会附到答案中。其他超大工具结果仍返回错误。

## 权限和来源一致性

每个模型节点、工具调用以及最终返回前都检查项目所有权和专家模式。单文档操作同时验证所属项目及 `ready/completed` 状态。

第一次访问文档时记录 `updated_at`，后续访问和最终输出重新比较，避免把重试、删除或更新前的结果当成当前资料。来源通过服务端真实 `document_id` 和 `chunk_index` 维护，最终再次读取原块并比较内容。模型文本中的自造来源不会进入 API 的 `sources` 数组。

权限检查和最终返回不是跨所有外部系统的原子事务，仍存在最后一次检查之后的短暂并发窗口。来源记录证明工具接触过哪些原始材料，并不逐句证明最终答案的语义正确性。

Agent 提示词将文档和工具内容标为不可信数据；这不能完全消除提示注入。第一版工具能力限于当前项目的读取和无写入草稿，配合服务器工具白名单与权限检查限制影响范围。

## HTTP 和前端兼容

请求路径继续是 `POST /api/projects/{project_id}/chat`，请求字段保持不变：

```json
{
  "query": "根据课程资料解释正则化",
  "history": [],
  "top_k": 4,
  "mode": "hybrid"
}
```

响应保留 `answer`、`sources`、`model`、`provider`，扩展：

```json
{
  "answer": "回答正文",
  "sources": [],
  "model": "用户配置的模型",
  "provider": "online",
  "answer_path": "agent",
  "expert": "academic"
}
```

旧路径的 `expert` 为 `null`。前端 `ChatAnswerPath` 新增 `agent`；Agent 来源继续显示可展开片段列表。即便某一步调用了全文工具，也不把整个最终 Agent 回答标记为全部来自完整文档，因为后续步骤可能混合其他证据。

不订阅进度时仍返回一次完整 JSON；订阅时使用上文的 NDJSON 事件协议，最终答案仍一次性返回，不逐字输出。前端原有 210 秒聊天超时覆盖读取整个响应流，页面卸载取消继续适用。

普通 JSON 路径中，运行时模型或预算异常返回 400，意外内部错误返回不包含异常详情的 500；请求字段校验沿用 FastAPI 422。已启动的流通过 error 事件报告执行失败。日志记录专家、工具名称和调用计数，最终记录累计预算；进度事件不包含消息、工具参数或密钥。

## 配置与启动

新依赖加入 `backend/requirements.txt`，配置示例加入根目录 `.env.example`，Compose 转发 Agent 配置。实际 `.env` 不作修改。默认开启意味着更新后端并重启后 Basic 和 Academic 将进入 Agent，需要先确认 Settings 中模型支持工具调用。

本机开发可使用既有依赖安装方式：

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

Docker 用户可按现有 Compose 方式重建后端和前端。更新前等待正在处理的上传任务完成，因为上传后台任务仍与后端进程共享生命周期。配置校验可以使用 `docker compose config --quiet`，避免输出包含密钥的完整渲染配置。

新 Agent 不要求数据库迁移。完整文档分析仍依赖原有全文表、保存记录、`DOCUMENT_*` 开关与模型配置；不会自动为旧文档补全文。

回退时设置 `AGENTS_ENABLED=false` 并重启或重建后端容器。新工具能力停止，聊天重新使用原服务，文档、题库和学习记录不变。

## 测试方法

2026-10-18 本轮验证：Agent 离线测试 **31 项通过**；聊天进度、来源、Markdown、
超时及卸载测试 **19 项通过**；TypeScript/Vite 构建通过。
以上为早期进度功能的验证记录。2026-10-22 预算调整已重新运行：Agent/核验专项 74 项通过，
前端进度测试 10 项通过，TypeScript/Vite 构建通过；后端完整集成测试 370 项通过、4 项既有 assessment 失败。
其余离线测试 104 项通过、12 项既有文档聊天/分层摘要失败（与专项测试存在重叠，不应相加）。
这些既有失败已在调整前的基线确认；本次测试未调用真实模型。

```powershell
# 仓库根目录；使用现有后端容器，不访问真实模型或数据库
Get-Content backend/unit_tests/agents_tests.py -Raw | docker compose exec -T backend python -
cd frontend
npm test -- --run tests/chat-progress.test.tsx tests/chat-sources.test.tsx tests/chat-unmount.test.tsx tests/chat-timeout.test.ts tests/chat-markdown.test.tsx
npm run build
```

新增覆盖包括强制检索先于模型、分数保留、空检索、检索失败、结果超预算、真实事件顺序、
流前权限检查、进度早于答案到达，以及断开连接后回收 worker。

离线测试入口：

```powershell
cd backend
python -B -m unittest discover -s unit_tests -p '*test*.py' -v
```

`unit_tests/agents_tests.py` 使用真实 LangGraph 和 `httpx.MockTransport`，对数据库与模型服务建立显式测试替身。验证模型工具循环、工具白名单、严格参数、来源变更、预算、取消、协议适配、HTTP 分派和草稿不写入。

`unit_tests/test_document_chat.py` 明确设置 `AGENTS_ENABLED=false`，继续验证原全文服务；上传流程测试补齐已有概念提取阶段的替身，避免无意访问模型。`tests/test_chat.py` 同样明确测试原 RAG 回退路径。

`tests/test_agents.py` 通过隔离的真实数据库验证 Basic 返回原始来源、Academic 使用实际概念生成草稿且不写题库，以及生成期间文档状态变化后丢弃旧答案。

后端 `tests/conftest.py` 会删除和创建测试数据库，并在测试间清理表。只能对隔离测试实例运行集成测试，不能将开发或生产数据库当成测试服务。前端测试新增 Agent 来源展示用例，构建继续执行 TypeScript 校验。

真实模型的工具选择准确性、引用质量和延迟需要在部署后的目标模型上单独评估；离线协议测试不能代替这些质量评估。

第一版功能重构的验证结果：

| 检查 | 结果 | 环境 |
| --- | --- | --- |
| 后端离线 unittest | 95 项通过 | 真实 LangGraph、模拟模型 HTTP 和数据库 |
| 后端 pytest | 260 项通过 | 临时 PostgreSQL 与 RustFS，隔离内部网络 |
| 前端 Vitest | 135 项通过 | 临时断网前端容器 |
| TypeScript 与 Vite 构建 | 通过 | 临时前端容器 |
| 依赖一致性 | `pip check` 通过 | 安装 LangGraph 的临时后端容器 |
| 配置和差异 | Compose 静默校验、`git diff --check` 通过 | 当前工作区 |

测试没有调用真实收费模型，也没有更新正在运行的应用或迁移现有数据库。后端测试保留一项 Starlette/AnyIO 弃用警告，部分前端既有测试输出 React `act(...)` 警告，均未导致失败。

后续目录拆分验证：97 项离线 unittest 通过；Agent、聊天、Study 和错题讲解相关的 40 项数据库集成测试通过；`git diff --check` 通过。新增测试检查专家工具白名单能完整解析，以及重复或未知工具名在执行前被拒绝。该轮使用独立临时 PostgreSQL，未重新运行没有改动的前端测试。

## 后续扩展

添加新工具时，在对应 `tools/` 领域文件中定义严格参数模型和执行函数，由该模块的工厂返回 `Tool`。然后在指定 `experts/` 定义的 `tool_names` 中加入名字。如果增加全新领域，再将其工具工厂接入 `tools/registry.py`。新增数据库写入工具前，应同时设计幂等标识、写入权限和前端可见的结果，不能只靠模型承诺避免重复执行。

需要长期会话或恢复执行时，可以增加会话表、持久化任务标识及 LangGraph checkpointer。checkpoint 只保存状态；后台重启后的调度仍需要 worker。持久化之后，还必须处理模型配置变化、文档版本变化、同一会话并发和敏感消息保留策略。

Requirement Agent 可以独立增加需求提取与冲突检查工具。出现明确的跨专家任务后，再考虑 Supervisor。当前共享的 Basic/Academic 图不需要提前引入多 Agent 委派。

框架参考：[LangGraph 官方 Quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart)、[Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)、[Ollama 工具调用](https://docs.ollama.com/capabilities/tool-calling)。
