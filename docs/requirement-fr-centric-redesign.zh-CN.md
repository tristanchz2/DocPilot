# Requirement 专家：以 FR 为中心的规则清单 — 诊断与改造方案

| 项目 | 内容 |
|---|---|
| 状态 | 方案 + 已实现（P0、关系收敛、确定性召回、FR↔rule 与全局规则控制已落地） |
| 日期 | 2026-10-20 |
| 范围 | `backend/app/services/requirements/requirement_rule_service.py`、`backend/app/database.py`、`backend/app/routers/{frs,requirements}.py`、`backend/app/agents/{tools,experts}/requirement.py`、`frontend/src/components/requirements/` |
| 目标 | 每条 FR 一个完整的“实现时要遵守的规则”清单：项目级约定 + NFR + BR + API/约束 |

---

## 1. 结论

**数据层已经实现了“FR → 规则”的匹配，但产品层没有把它呈现成“每条 FR 一个清单”。**

具体有三层错位：

1. **入口错位**：默认看到的 `RequirementPanel` 是把 FR / NFR / BR / constraint 平铺成一张表，只展示“重复 / 细化 / 冲突”。FR→规则的清单只在左侧导航的独立 `frs` 视图里，还要再点开某条 FR。
2. **内容错位**：项目级规则（`scope='global'`）被**刻意**从每条 FR 的清单里剔除，收纳到面板顶部一个默认折叠的 `<details>`。被剔除的恰好是跨所有 FR 的 API 约定、安全、可用性、可观测性。
3. **完整性错位**：判定是“每条 FR 单独一次 LLM 调用”，只保留模型判为相关的边。当前项目里大量 FR 只有 1 条甚至 0 条规则；再叠加第 2 点，展开后基本是空清单。

另外还有两个确定的 bug/黑洞：

- 聊天 agent 的 `rules_for_requirement` 只调用 `list_fr_rules()`，而该函数排除 global → **模型永远看不到项目级规则**，尽管 prompt 和工具描述都承诺会返回。
- `kind='other'` 不参与匹配，也永远不出现在任何 FR 清单里。

> 现有设计文档 `docs/requirement-rule-matching.md` §6.4 / §12.6 明确写了“global 规则不画进每个 FR”。本方案要**反转这个决定**：global 规则仍然不落成 N 条边，但必须在每条 FR 的清单里可见。

---

## 2. 现状证据（本机项目 3）

```
FR: 100 条（全部已确认） 规则: 85 条  FR→规则边: 299 条
global 规则: 7 条
每条 FR 的专属规则数分布：
  0 条:   3
  1 条:  23
  2 条:  19
  3 条:  22
  4 条:  12
  5 条:  12
  6~10 条: 9
```

分布已经说明问题：**近一半 FR 只有 0~1 条**。

7 条 global 规则（每一条都值得出现在每个 FR 的实现清单里）：

| code | 标题 | 内容摘要 |
|---|---|---|
| NFR-G-001 | Transport security | 所有对外端点必须 TLS 1.2+ |
| NFR-G-002 | Availability target | 生产环境月度可用性 ≥ 99.9% |
| NFR-G-003 | Secrets management | 生产密钥必须放 secret manager |
| NFR-G-005 | Time representation | 时间戳统一 UTC 存储 |
| NFR-G-006 | Service observability | 所有服务输出 correlation ID / 结构化日志 |
| CON-G-002 | API contract standard | 所有公开 API 非 2xx 使用统一 JSON error envelope |
| （无 code） | Common API conventions | 鉴权、角色与资源级授权约定 |

这些规则当前对每条 FR 都是不可见的，只出现在 `FrPanel` 顶部折叠区。

---

## 3. 代码层面的根因

### 3.1 默认面板不是 FR 中心

- `frontend/src/pages/ProjectPage/ProjectPage.tsx:767`：只有 `activeView === "frs"` 才渲染 `FrPanel`。
- `ProjectPage.tsx:938`：chat 视图右侧渲染的是 `RequirementPanel`。
- `RequirementPanel.tsx`：整个组件只读 `GET /requirements` 和 `GET /requirements/links`，从未调用 `/requirements/{id}/rules`；它呈现的是 `requirement_links`（duplicate / refinement / contradiction），不呈现 `requirement_rules`。
- NFR / BR / constraint 在这里只是“另一类需求行”，不是“某条 FR 的规则”。

### 3.2 项目级规则被从 FR 清单里排除

- `backend/app/database.py:2389` `list_fr_rules()`：`WHERE ... AND rr.fr_id = %s`，注释明确说“Project-wide rules are deliberately not included”。
- `backend/app/database.py:2413` `list_global_rules()`：单独读 global。
- `frontend/src/components/requirements/FrPanel.tsx:215`：global 只出现在顶部 `<details>`。
- `FrPanel.tsx:304`：展开 FR 只渲染 `entry.rules`，**不渲染 `entry.global`**；而 API 其实已经把 `global` 放在同一个响应里了（`backend/app/routers/requirements.py:386`）。
- `backend/app/database.py:1896`：`rule_count` 只数 `rr.fr_id = r.id` 的边，所以“Matched against N rules”也不含 global。

**这是最小、收益最大的修复点：数据已经在响应里，只是前端没用。**

### 3.3 聊天 agent 拿不到 global

- `backend/app/agents/tools/requirement.py:40`：`links = db.list_fr_rules(...)`。
- `backend/app/agents/experts/requirement.py:10`：prompt 说 “rules with scope global apply to the whole project”。
- 工具描述（`requirement.py:63`）也说会返回 `scope 'global'`。

三者矛盾：工具永远不会返回 global。

### 3.4 `other` 黑洞

- `backend/app/services/requirements/requirement_service.py:17`：抽取允许 `kind='other'`。
- `backend/app/services/requirements/requirement_rule_service.py:43`：`RULE_KINDS = ("non_functional", "business_rule", "constraint")`。
- `backend/app/database.py:2249`：同样的三分类。

落进 `other` 的需求：不参与匹配、不出现在 FR 清单、也不在 `frs` 视图里（视图只显示 functional）。当前项目恰好 0 条，属潜在风险。

### 3.5 规则行信息量太低

`FrPanel.tsx:146` `renderRule()` 只显示 `rule.code + rule.title`：

- 正文 `rule.text` 不显示；
- `rationale` 只在 `title` tooltip 里；
- 来源文档、`origin`（auto/user）都不显示。

所以即使挂上了，用户看到的是一串标签，无法判断“实现时到底要注意什么”。

### 3.6 triage 是不可见的单点决策

- `requirement_rule_service.py:66` 的 prompt 把规则分 `global / scoped`。
- `recall_node`（:315）把 global 从所有 FR 候选池排除。
- `persist_node`（:408）写一条 global 边。
- UI 上没有任何地方显示“这条被判成项目级”，也不能手动改回 scoped；只有强制重跑可能改变。

---

## 4. 目标形态

### 4.1 用户看到的东西

```
┌ FR-IDENTITY-001  Register account                      confirmed ┐
│ The system shall let a buyer register an account ...              │
│                                                                   │
│ 实现时必须遵守：                                                   │
│                                                                   │
│ ▸ 项目级（7）  applies to every requirement                        │
│    must  NFR-G-001  Transport security                            │
│          所有对外端点必须 TLS 1.2+ …                               │
│    must  CON-G-002  API contract standard                         │
│    …                                                              │
│                                                                   │
│ ▸ 非功能需求（4）                                                  │
│    must  NFR-C-004  PII and password handling …                    │
│    must  NFR-C-011  Rate limiting on public endpoints …            │
│    …                                                              │
│                                                                   │
│ ▸ 业务规则（1）                                                    │
│    must  BR-I-001   Email uniqueness is case-insensitive …         │
│                                                                   │
│ ▸ 约束 / API 契约（1）                                             │
│    must  API-IDENTITY-001  POST /auth/register …                   │
└───────────────────────────────────────────────────────────────────┘
```

- 每组可折叠，默认展开；计数分开显示：`3 specific + 7 project-wide`。
- 每条规则显示：强度、code、标题、正文、理由、来源文档。
- 每条规则可 `忽略 / 重新启用`；项目级规则的忽略语义要写清楚（整个项目 / 仅这条 FR，见 §6.4）。

### 4.2 数据定义

对 FR `f`：

```
R(f) = ProjectWide(project) ∪ Specific(f)
ProjectWide = requirement_rules where scope='global' and status='active'
Specific(f) = requirement_rules where fr_id=f and scope='fr' and status='active'
```

**不把 global 展开成 N 条边**（避免回到“假数字”问题），只在读取时合并。

去重规则：同一 `rule_id` 同时存在 global 与 fr 边时，fr 边优先（它更具体）。  
例外规则（可选 P2）：如果存在 `fr_id=f, rule_id=r` 的 dismissed 边，则把这条 global 从 `f` 的清单里隐藏——这天然被 `UNIQUE(fr_id, rule_id)` 支持，不需要新表。

### 4.3 API 形状（向后兼容）

`GET /api/projects/{pid}/requirements/{fr_id}/rules` 保持 `global` / `rules` 两个字段，增加：

```json
{
  "fr": { "id": 187, "code": "FR-IDENTITY-001", "text": "..." },
  "counts": { "specific": 3, "project_wide": 7, "total": 10 },
  "groups": [
    { "scope": "project_wide", "kind": "non_functional", "label": "Project-wide", "rules": [ ... ] },
    { "scope": "fr", "kind": "non_functional", "label": "Non-functional requirements", "rules": [ ... ] },
    { "scope": "fr", "kind": "business_rule", "label": "Business rules", "rules": [ ... ] },
    { "scope": "fr", "kind": "constraint", "label": "Constraints & API contracts", "rules": [ ... ] }
  ],
  "global": [ ... ],
  "rules": [ ... ]
}
```

`GET /api/projects/{pid}/frs` 的每行增加：

```json
{ "rule_count": 3, "global_rule_count": 7, "rule_total": 10 }
```

列表页只拿计数；展开某条 FR 时再拉明细，避免 100 × 7 行的载荷。

---

## 5. 后端改造清单

### 5.1 `backend/app/database.py`

| 位置 | 改动 |
|---|---|
| `FR_SELECT`（:1892） | 增加 `global_rule_count` 子查询（`scope='global' AND status='active'`），保留现有 `rule_count`（专属） |
| `list_fr_rules`（:2389） | 保留现状，作为“专属边”读取；**不要**在这里合并 global，避免反向查询语义混乱 |
| 新增 `list_fr_rule_set` | 返回 `specific + project_wide` 去重后的列表，标注 `scope`；处理 §4.2 的例外规则 |
| 新增 `count_fr_rule_set`（可选） | 一次查询返回两种计数，供 `GET /frs` 批量使用 |
| `RULE_KINDS`（:2249） | 决定是否纳入 `other`（见 §5.2） |

### 5.2 `backend/app/services/requirements/requirement_rule_service.py`

| 位置 | 改动 |
|---|---|
| `RULE_KINDS`（:43） | 纳入 `other`，或把抽取阶段的 `other` 归一为 `constraint`。**二选一，不要继续静默丢弃**。推荐纳入规则池并在 UI 里用 “Other” 分组 |
| `recall_node`（:312） | 维持“global 不参与逐 FR 判定”，但把注释改成“展示层会合并”；不要再把“不在候选池”等同于“不属于这条 FR” |
| `triage`（:66） | 把输出语义从“是否属于这条 FR”改成“是否项目级展示”；prompt 可保留，但 UI 必须能看见并覆盖（见 §5.4） |
| `judge_node`（:333） | 不变；它仍然只负责专属边 |

### 5.3 `backend/app/routers/requirements.py`

| 位置 | 改动 |
|---|---|
| `get_requirement_rules`（:386） | 增加 `counts` 和 `groups`；继续返回 `global` / `rules` |
| `get_global_rules`（:404） | 保留，供“规则库”或折叠区使用 |
| `resolve_rule`（:421） | 增加可选 `fr_id` 参数：对项目级规则创建/更新一条 FR 级例外（`status='dismissed'` 或 `active`） |
| 新增 `GET /rules/overview`（可选 P1） | 一次返回所有已确认 FR 的计数 + 前 N 条预览，供默认面板使用 |

### 5.4 `backend/app/routers/frs.py`

| 位置 | 改动 |
|---|---|
| `get_frs`（:65） | `FrResponse` 增加 `global_rule_count` / `rule_total`；可选 `counts_by_kind` |
| 新增 `PATCH /frs/{id}/rules/{rule_id}`（可选 P2） | 项目级规则的单 FR 例外开关 |

### 5.5 `backend/app/schemas/requirement.py`

- `FrResponse`：`global_rule_count: int = 0`、`rule_total: int = 0`。
- `RequirementRulesResponse`：`counts: RuleCounts`、`groups: list[RuleGroup]`。
- `RuleGroup`：`scope`、`kind`、`label`、`rules`。

### 5.6 `backend/app/agents/tools/requirement.py`

`rules_for_requirement` 改为：

```python
specific = db.list_fr_rules(ctx.project_id, ctx.user_id, args.requirement_id)
project_wide = db.list_global_rules(ctx.project_id, ctx.user_id)
```

返回：

```json
{
  "requirement": { "id": 187, "code": "FR-IDENTITY-001", "kind": "functional" },
  "project_wide": [
    { "rule_id": 88, "code": "NFR-G-001", "kind": "non_functional", "title": "...", "text": "...", "strength": "must" }
  ],
  "rules": [ ... ]
}
```

同时把 `ctx.remember_requirements` 扩展到 global 规则，这样最终回答里的 `[NFR-G-001]` 也能被引用。

可选新增工具 `implementation_brief(requirement_id)`：直接返回按 kind 分组的完整清单，减少模型自己拼装的错误。

### 5.7 `backend/app/agents/experts/requirement.py`

instruction 补三条：

- 被问到“如何实现 / 要注意什么”时，必须先调用 `rules_for_requirement`。
- 回答按 `Project-wide / Non-functional / Business rules / Constraints` 分组。
- 每条都要引用 code；项目级规则也要引用。

---

## 6. 前端改造清单

### 6.1 `frontend/src/components/requirements/FrPanel.tsx`

1. `renderRule` 增加正文、rationale、来源文档；长文本用 `<details>` 或截断 + 展开。
2. 展开 FR 时，先渲染 `entry.global` 的 “Project-wide” 分组，再渲染 `entry.rules` 按 kind 分组的列表。
3. 计数：`Matched against 3 rules + 7 project-wide`，不再只显示专属数。
4. 顶部 global `<details>` 改成“项目级规则总览 / 图例”，即使保留也不影响 FR 内可见性。
5. 空状态：如果 `entry.rules` 为空但 `entry.global` 非空，显示 “No requirement-specific rules; project-wide rules still apply.” 而不是 “No matching rules yet.”
6. 项目级规则的忽略按钮文案区分 `this requirement`（P2 的例外）和 `this whole project`（现有 global 边的 dismiss）。

### 6.2 `frontend/src/components/requirements/RequirementPanel.tsx`

两种路线，建议 B：

- **A（最小）**：保留现有面板，只在 FR 行展开时内嵌 `FrPanel` 的规则清单。需要批量接口，避免 N 次请求。
- **B（推荐）**：Requirement 专家默认右侧面板改为 FR 中心：
  - 主区：已确认 FR 列表，每行显示 `N specific + M project-wide`，展开即完整清单；
  - 次区（tab 或折叠）：Rules library，列出所有 NFR / BR / constraint，用于查找和反向查看“这条规则约束了哪些 FR”；
  - 现有 Review / Conflicts / Quality / Features **不再保留**：Requirement 面板只保留 **List + Conflicts**，FR 中心视图通过 “Implementation rules” 进入。Map / Matrix、Review 的重复/细化分组、Features、Quality 分数和 `no_feature` 全部移除；wording lint 只作为需求展开行内的提示，不再单独成栏。
- 这样“默认界面”就是 FR 中心，而不是平铺需求表。

### 6.3 `frontend/src/types/index.ts`

- `Fr` 增加 `global_rule_count`、`rule_total`。
- `FrRules` 增加 `counts`、`groups`（若采用）。

### 6.4 项目级规则的人工决策语义

必须先定义，否则按钮会误导：

| 操作 | 作用范围 | 存储 |
|---|---|---|
| 现有 `PATCH /rules/{global_edge_id}` | 整个项目 | global 边 `status='dismissed'` |
| 新增 `PATCH /frs/{fr_id}/rules/{rule_id}` | 仅这条 FR | 一条 `scope='fr'` 的例外边 |

读取时：例外边优先于 global 边。这样用户既能“项目级关掉”，也能“这条 FR 不适用”。

---

## 7. 匹配质量（为什么清单会薄）

只修展示，`FR-CART-001` 仍然只有 1 条。需要同时处理召回：

1. **候选上限与配额**：`MAX_CANDIDATES=30`、`PER_KIND_SLOTS=6`、`EMBEDDING_PER_KIND=10`。当前 85 条规则足够，但规则库变大后会饿死。建议把召回数写进日志/指标，先测量再调。
2. **显式编号/前缀匹配**：`API-CART-001` ↔ `FR-CART-001`、`CON-G-*`、`NFR-G-*` 这类同 stem 关系目前只能靠 embedding/词面。增加一条确定性通道：提取 code 中段（`IDENTITY` / `CART` / `PAYMENT`）与 feature token 做匹配。
3. **feature 同义**：`Identity` vs `Authentication`、`Catalog` vs `Products`。当前是精确字符串；建议 feature 归一化（小写、去复数）后再比，或只作为加权信号。
4. **`other` 纳入规则池**（§5.2）。
5. **triage 误判的代价**：现在判成 global 就从候选池消失；展示层合并后，这个代价从“漏配”降为“只是没有专属理由”，因为清单里仍然可见。
6. **评测**：用现有项目人工标注 `(FR, rule, relevant)`，至少测 `recall@30` 和 judge precision，再决定是否放宽候选。没有评测就调参是盲调。

---

## 8. 兼容与迁移

- **P0/P1 不需要数据库迁移**：`scope`、`strength`、`rationale`、`origin`、`status` 都已存在。
- **P2 的 FR 级例外**也不需要迁移：`UNIQUE(fr_id, rule_id)` 已支持；global 的唯一索引是 partial index，不冲突。
- **纳入 `other` 后**：对受影响项目执行 `POST /api/projects/{id}/requirements/rules/analyse {force: true}` 重新判定；旧边由 `replace_fr` 清理，人工决策保留。
- **文档同步**：`docs/requirement-rule-matching.md` §6.4、§12.6 的“global 不出现在 FR 清单”需要改写为本方案 §4.2 的读取时合并。

---

## 9. 测试改造

现有测试把旧行为写死了，必须一起改：

| 文件 | 现有测试 | 改成 |
|---|---|---|
| `backend/tests/test_requirement_rules.py:70` | `test_global_rule_is_not_materialised_per_requirement` 断言 global 不在 `rules` 里 | 断言 **仍不落 fr 边**，但 `groups`/`global` 里可见，且 `counts.project_wide == 1` |
| `backend/tests/test_requirement_rules.py:81` | `test_project_wide_rules_are_read_once...` 断言 `rule_count == len(rules)` | 断言 `rule_count == 专属数` 且 `global_rule_count == 7`（或 `rule_total`） |
| `backend/tests/test_agents.py:76` | 只断言专属 `NFR1` | 增加一条 global 规则，断言工具返回 `project_wide` 且模型能引用 |
| `backend/tests/test_frs.py` | 列表字段 | 增加 `global_rule_count` 断言 |
| 新增 | — | `other` kind 能进入规则池；FR 级例外能隐藏/恢复单条 global |
| `frontend/tests/frs.test.tsx:111` | 只断言专属规则 | 断言展开后出现 “Project-wide” 分组和正文 |
| `frontend/tests/requirements.test.tsx` | 默认面板 | 断言默认面板是 FR 中心（若走 B 路线） |

---

## 10. 分阶段实施

| 阶段 | 内容 | 文件 | 验收 |
|---|---|---|---|
| **P0** | 让已有数据可见：FR 内渲染 global 分组；规则行显示正文；计数拆分；聊天工具合并 global | `FrPanel.tsx`、`types/index.ts`、`agents/tools/requirement.py`、`routers/requirements.py`、`database.py` | 任意 FR 展开后都能看到 7 条项目级规则；聊天回答引用 global code；无数据库迁移 |
| **P1** | FR 中心成为默认视图：Requirement 专家默认面板改为 FR 列表 + Rules library；批量计数接口 | `RequirementPanel.tsx`、`ProjectPage.tsx`、`routers/frs.py`、`routers/requirements.py` | “我打开项目第一眼就能看到每条 FR 的规则数量”，不再需要找 `frs` 入口 |
| **P2** | 完整性与人工控制：`other` 纳入、FR 级例外、triage 可覆盖、召回前缀通道 | `requirement_rule_service.py`、`database.py`、`schemas`、前端按钮 | 0 条规则的 FR 数量显著下降；用户可对单条 FR 关掉某条 global 规则 |
| **P3** | 评测与调优：gold set、recall/precision、候选日志 | `tests/`、服务日志 | recall@30 ≥ 0.85，precision ≥ 0.75（阈值待定） |

**建议先做 P0**：改动小、无迁移、立刻把“很多 FR 没有 list”变成“每条 FR 至少 7 条项目级规则 + 自己的专属规则”。

---

## 11. 风险

| 风险 | 说明 | 缓解 |
|---|---|---|
| 重新出现“假数字” | 每条 FR 都显示同样的 7 条会让人以为它们是专属匹配 | 分组 + “applies to every requirement” 标签 + 计数拆成 `specific / project-wide` |
| 清单过长 | 100 FR × 10 条规则 | 默认按 kind 折叠，先显示 must，再显示 should/related |
| 项目级规则误判 | triage 把本该 scoped 的判成 global | 展示层合并后不再“消失”；P2 提供手动改 scope |
| 规则正文过长 | `text` 上限 1200 字符 | 行内截断 2 行 + 展开 |
| 性能 | 每 FR 一次读取 | 列表只取计数，展开时再拉明细；批量 count 一条 SQL |
| 反向查询语义 | `GET /rules?rule_id=` 同时返回 global 与 fr 边 | 保持现状，前端区分 scope |

---

## 12. 最小可行改动（如果只做一件事）

> 在 `FrPanel.tsx` 展开 FR 时，把 API 已经返回的 `entry.global` 渲染成第一个分组，并把 `rule.text` 显示出来。

这一处就能让每条 FR 从“0~1 条规则”变成“至少 7 条项目级规则 + 专属规则”，且不需要任何后端 schema 改动。余下的 P1/P2 再解决入口和完整性问题。

---

## 13. 实现记录：关系收敛（2026-10-20）

开发者的实际工作流是“写一条 FR 时要遵守哪些约定”，不是替模型裁决“这两条是不是重复/细化”。因此关系检测收敛为**只服务规则与规则之间、以及 FR 与其规则之间的不一致**：

| 改动 | 位置 | 说明 |
|---|---|---|
| 停止 FR ↔ FR 配对 | `requirement_link_service.candidate_pairs` | `functional` 直接跳过；关系只在 NFR/BR/constraint/other 之间产生。 |
| FR 不再排队等关系分析 | `database.count_unanalysed_requirements`、`analyse_links` | `pending` 与 `analysed_at` 都不再看 FR，避免确认过的 FR 永远显示“未分析”。 |
| 新增 `needs_reconcile` | `requirement_links` 新列、`PairVerdict.reconcile`、`SYSTEM_PROMPT` | 同一对象、同一范围的数值/数量/参数/行为不一致（30 ms vs 50 ms、5 参数 vs 4 参数）即使被判为 `refinement` 也要标记，供开发者对齐。 |
| FR 清单内就地提示 | `GET /requirements/{id}/rules` 新增 `conflicts`；`FrPanel` 顶部警告块 | 只列“此 FR 同时挂载的两条规则互相不一致”；动作是 `Not a conflict`（改写 link 决策）或 `Ignore <rule>`（复用现有边状态）。 |
| Conflicts tab 只显示不一致 | `RequirementPanel.conflictsView` | `contradiction` 或 `needs_reconcile` 之外（duplicate、纯 refinement）不再进入决策队列，也不计入徽标。 |

保留 `refinement` 作为 LLM 三分类的安全阀：它仍会写入 `requirement_links`，但当 `needs_reconcile=false` 时不对开发者显示。

### 后续项（已完成）

| 改动 | 位置 | 说明 |
|---|---|---|
| 确定性召回 | `requirement_link_service.forced_pairs` | 同归一化 feature、同 endpoint、同指标名且数值不同时强制配对，绕开 embedding 最近邻 6 条的上限；`feature` 忽略大小写/复数，endpoint 归一化 `{id}` / `:id`。`MAX_FORCED_PER_RULE=6`、`MAX_FORCED_PAIRS=80` 防止大 feature 组两两爆炸。 |
| FR ↔ rule 不一致 | `sync_fr_rule_conflicts`、`requirement_links.kind='fr_rule'`、`GET /requirements/{id}/rules` | 两层检查。确定性层对已挂载的规则比较同名指标（`response` / `latency` / `respond` 归一）数值与同一 endpoint 的参数个数；模型层复用关系 prompt，只对每个 FR 最相近的最多 2 条已挂载规则检查（全局上限 120 对），且只在 FR 刚匹配、FR 文本编辑后或手动 “Compare everything again” 时运行。命中即写入 `needs_reconcile`（确定性数值/参数差异写 `contradiction`，模型也可能返回 `refinement` + `needs_reconcile`）。FR 卡片顶部提示 “Requirement and rules disagree”；Conflicts tab 只显示 `contradiction` 或 `needs_reconcile=true`，FR↔rule 的决策留在 FR 面板。`origin` 区分 `deterministic` 与 `model`，确定性刷新不会删掉模型发现，反之亦然。 |
| 全局删除规则 | `DELETE /requirements/rule-library/{rule_id}` | 删除规则本身，`requirement_rules`、`requirement_links`、override 全部 cascade；FR 规则行的垃圾桶按钮带确认框。 |
| global 规则仅此 FR 忽略 | `requirement_rule_overrides`、`PATCH /requirements/{fr_id}/rules/overrides/{rule_id}` | override 只影响当前 FR；`GET /requirements/{id}/rules` 把 global 行的有效状态改成 `dismissed` 并返回 `overridden=true`。项目级 `<details>` 里的开关仍然改共享 global 边。 |

> 已知边界：FR↔rule 的模型检查只覆盖每个 FR 最相近的最多 2 条已挂载规则（全局上限 120 对），不是所有已挂载规则的两两全检。更远的规则仍由规则匹配的相关性把关；确定性通道则始终覆盖所有已挂载规则中的命名指标与显式参数个数（如 30 ms vs 50 ms、5 parameters vs 4 parameters）。
