# Verification 与 Thinking

## Thinking

回答生成过程中显示最近 5 个活动步骤及简短结果：检索词、返回片段数量、最多 3 个来源文件名、验证分类与简短原因、修订轮次。最终答案出现后默认折叠，展开可查看全部活动摘要。不会展示完整 prompt、工具参数 JSON、来源全文或整段模型回复；摘要来自明确允许的进度字段，不是模型内部推理。完整版本核对仍在 Verification 的 Revision history 中。

## 相关知识扩展

答案下方提供默认折叠的 Explore related knowledge，首次展开才调用 `/api/projects/{project_id}/chat/expand`。模型依据原问题和最终答案，使用通用知识补充相关解释、例子、对比、应用和常见误解。标明 Model general knowledge / Not web-verified，不声称进行联网搜索，不编造外部链接或资料引用。

扩展与基于项目 sources 的答案、verification 分开，不改变原答案及其验证结果，也不自动加入后续聊天历史。生成成功后当前组件复用结果，失败可重试；请求受权限、输入输出预算和超时约束，离开页面会取消待完成请求。

## 验证与返工

原 agent 生成答案后，验证器读取 query、当前 answer 和 related sources，每次验证只调用一次 LLM，返回 classification 与 reason（兼容原 explanation 字段）。

系统提示、用户审阅请求和返工复核提示均使用详细英文，reason 也要求英文（原始文件名及必要的来源短引文保持原文）。用户请求的骨架如下，完整内容见 `backend/app/agents/verification.py`：

> Original user question: …
>
> Here is my answer: …
>
> Here are my sources: [filename | Chunk #index] …
>
> Is this answer supported by these sources, in the context of the original question? Explain which parts are supported. For each material problem, identify the specific answer statement, what the relevant source actually says, why they differ, and how the original agent should correct the answer.

系统提示详细定义证据边界、事实支持、概念归属、问题相关性、来源描述准确性、答案内部一致性、四分类及优先级、可执行 reason 和 JSON 字段规范。返工复核提示逐条检查旧问题是否在新正文中修复，而不只相信 changes 声明。流程仍最多返工 3 次。

不仅判断单句定义，还检查概念归属、与原问题的相关性、答案对 sources 的描述是否准确。reason 可分点说明，原样保存在报告 summary 并传给原 agent 的 reason 字段；不只传分类标签。此变更不启用 provider JSON 输出模式。

- supported：停止，返回当前答案。
- partially_supported：把具体未获支持的内容交回原 agent 修订。
- insufficient：停止返工，保留证据不足的判断和当前答案。
- contradicted：交回原 agent 修正与来源冲突的内容，再验证。

默认 VERIFICATION_MAX_REVISIONS=1，可配置 0–3；0 表示只验证不返工。每次返工执行“原 agent 修订 → 再验证”，任一轮 supported 即停止。设置为 3 时最多 4 次验证，仍受请求总预算约束。

`VERIFICATION_ENABLED=false` 完全跳过验证：直接返回原 agent 的答案，响应中的 `verification` 为 null，前端不显示 Verification 面板。评测做 on/off 消融时用这个开关，两种设置都走同一条 agent 路径。

验证和返工共用 agent 的总时限（`AGENT_TIMEOUT_SECONDS`）。时限在验证阶段用尽时不会丢掉已经生成的答案：首次验证超时显示 Review unavailable（termination_reason=model_budget），返工阶段超时保留最后一次已验证的答案及其分类（revision_budget）。只有访问撤销和用户取消仍然终止整个请求。

修订保留原 agent 上下文，使用已有来源，不开放额外工具。每轮携带上一轮分类、具体问题和来源；不能靠删除原问题的重要部分来逃避验证。实际调用仍受累计模型、上下文和时间预算约束。

返工必须返回 `{"answer":"修订后的正文","changes":["针对每条意见的具体改动及位置"]}`。不能只承诺修改、追加免责声明，或保留被指出的错误。后端只将 answer 展示为正文，changes 留在版本记录中，作为待核实的修改声明。

没有有效修改记录时不接受返工。忽略空白差异后正文完全相同时，以 revision_not_applied 停止，保留原分类及未解决问题。每次复核同时收到旧答案、原始 reason 和 changes，必须核对正文是否落实各项改动；判 supported 时必须显式返回 `feedback_resolved: true`。仅声称改过不能作为依据；语义判断仍由验证模型完成，不是代码保证所有意见都已正确落实。

## 最终结果

Verification 显示最后一次实际分类；展开显示具体原因、完成的返工次数及达到上限的说明。partial 应说明哪些表述缺少支持或强于来源，contradicted 应说明冲突，insufficient 应说明缺少哪些证据。达到次数上限不会把 partial 或 contradicted 改成 insufficient。

多轮时可展开 Revision history，逐版查看实际答案和对应 verifier reason，默认折叠。返工进度区分“返回新文本”和“原样返回”；返回新文本不代表语义错误已经修复。回归测试分别检查普通 HTTP、流式响应以及前端 Answer 区域使用最终修订文本，而不是初稿。

如果修订失败，保留最后已验证的答案与分类并说明未能继续修订。如果新答案生成后的验证失败，显示 Review unavailable，不把旧答案的分类套到新答案上。权限和取消错误仍终止请求。

模型只返回分类而缺少解释时，保留分类并明确说明未提供证据解释，不编造具体问题。语义判断仍取决于模型能力；测试通过不等于真实模型不会漏判。

## RAG

聊天默认首次请求 5 个 chunk；后续检索数量可调整。实际可用片段不足或证据预算有限时返回实际数量，不复制来源凑数。

## 核验技术失败

核验失败保留当前答案，classification 为 null，显示 Review unavailable，而不是判为证据不足或已通过。技术失败不会自动重试核验、重新检索或重新生成答案；权限和取消错误仍向上传播。

termination_reason 区分 provider_http_error、provider_error（包括 HTTP 200 中的错误对象）、provider_timeout、provider_connection_error、response_truncated、response_refused、empty_response、invalid_response_structure、invalid_model_response（分类格式不合法）和 model_budget。Thinking 的失败事件携带相应 error_code，界面只展示固定英文说明。

在线响应诊断读取 choices[0].message，记录结束原因、内容类型、字符数和工具是否存在，不记录正文、推理、密钥或供应商原始错误文本。无工具阶段不发送空 tools 数组，但仍保留 Agent 对原始响应的严格验证；不会把截断或异常结束的输出当成有效核验。

最终 Checking source access and versions 仅检查文档权限和来源版本，不代表答案语义核验成功。旧记录没有保存原始响应，不能仅凭旧日志中的 content_chars=0 推断当时模型输出为空；新增诊断只对后续请求生效。

## 测试

backend/unit_tests/test_verification.py 覆盖四分类路由、三次返工上限、原上下文保留、最终具体问题及预算/验证失败。frontend/tests/verification.test.tsx 覆盖最终分类与返工上限说明。Thinking 的折叠行为保持不变。
