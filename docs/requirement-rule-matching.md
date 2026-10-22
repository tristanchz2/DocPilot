# 需求关联规则（FR ↔ BR/NFR）匹配 — 设计文档

| 项目 | 内容 |
|---|---|
| 状态 | 设计草案（Draft） |
| 日期 | 2026-10-18 |
| 适用范围 | `feature/requirement_agent` 之上的增量功能 |
| 相关模块 | `backend/app/services/`、`backend/app/routers/requirements.py`、`backend/app/database.py`、`frontend/src/components/requirements/` |

---

## 1. 背景与目标

### 1.1 要解决的问题

当前系统把 URS/SRS 里的需求抽出来，只记录三种"成对关系"：`duplicate` / `refinement` / `contradiction`（见 `requirement_link_service.py`）。需求之间是**扁平**的；`feature` 字符串只作为后端召回的隐藏信号，不再驱动前端分组、Map 或 Quality。

但开发者真正需要的是另一个问题：

> **实现某一条功能需求（FR）时，到底有哪些业务规则（BR）、非功能需求（NFR）和约束（constraint）是必须遵守的？**

现在的系统回答不了这个问题：它没有"FR → 规则"的关联，只有"需求 ↔ 需求"的冲突/重复关系。

### 1.2 目标

- 为每条 FR 建立一份**稳定的、可复核的**关联规则清单。
- 支持两个方向的增量：**新 FR 能接上已有规则**；**新规则能挂到已有 FR 上**。
- 处理**全局规则**（对所有 FR 都适用的规则），且**不产生 O(N) 条边**。
- 复杂度与 token 消耗**只与"新增量"线性相关**，与历史规模基本无关。

### 1.3 非目标

- **不做** 规则↔规则的重复/矛盾检测（这是当前 `analyse_links` 的能力，本设计不依赖它）。
- **不做** 全局 O(n²) 的冲突扫描。冲突检测若需要，只限定在"同一条 FR 的规则集合内部"。
- **不建父子树**。规则与 FR 是**多对多关系（边）**，不是归属。一条 NFR 通常约束多条 FR。

---

## 2. 为什么不做"两两关系"

| | 现有做法（两两关系） | 本设计（FR → 规则匹配） |
|---|---|---|
| 比较对象 | 规则×规则 + FR×规则 + FR×FR | **仅 FR × 规则** |
| 触发范围 | 每条新条目 × 全部历史 | 新条目 × **所属桶 + ANN 候选** |
| 复杂度 | 接近 `O(n²)` | **`O(新增 × k)`，k 通常 ≤ 20** |
| 是否回答"实现 FR 要遵守什么" | ❌ | ✅ |

核心区别：本设计**不再枚举规则与规则之间的关系**，因此那个平方级（且随着数据增长会爆炸）的部分被整体移除。

---

## 3. 核心概念

| 概念 | 定义 |
|---|---|
| **FR** | `requirements.kind = 'functional'` 的需求，作为匹配的**锚点** |
| **规则 (Rule)** | `requirements.kind ∈ {non_functional, business_rule, constraint}` 的需求 |
| **关联边 (Edge)** | 一条 `FR → Rule` 的匹配结果，带强度、理由、来源 |
| **全局规则 (Global)** | 与具体 FR 无关、对所有 FR 都成立的规则（如"数据必须加密"）。**存一条，不铺边** |
| **锚点原则** | 无论新条目从哪个方向来，判定时**始终以 FR 为主语**（见 §6.3） |

---

## 4. 数据模型

新增一张边表，独立于 `requirement_links`（因为它不是"冲突"，语义不同，混用会污染现有的裁决/supersede 逻辑）。

```sql
CREATE TABLE IF NOT EXISTS requirement_rules (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id      BIGINT REFERENCES requirements(id) ON DELETE CASCADE,   -- 全局规则时为 NULL
    rule_id    BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    scope      VARCHAR(10) NOT NULL DEFAULT 'fr' CHECK (scope IN ('fr', 'global')),
    strength   VARCHAR(10) NOT NULL DEFAULT 'related'
                   CHECK (strength IN ('must', 'should', 'related')),
    rationale  TEXT NOT NULL DEFAULT '',
    origin     VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (origin IN ('auto', 'user')),
    status     VARCHAR(10) NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);

CREATE INDEX IF NOT EXISTS requirement_rules_fr_idx
    ON requirement_rules (project_id, fr_id);
CREATE INDEX IF NOT EXISTS requirement_rules_rule_idx
    ON requirement_rules (project_id, rule_id);
-- 全局规则：每个 project 下每条 rule 只有一条 global 记录
CREATE UNIQUE INDEX IF NOT EXISTS requirement_rules_global_unique
    ON requirement_rules (project_id, rule_id) WHERE scope = 'global';
```

**字段语义**

| 字段 | 说明 |
|---|---|
| `fr_id` | 关联的 FR；`scope='global'` 时为 NULL |
| `scope` | `fr` = 挂在具体 FR 下；`global` = 对所有 FR 生效 |
| `strength` | `must` 必须遵守 / `should` 应当遵守 / `related` 相关参考 |
| `rationale` | LLM 给出的一句话理由（可复核，抗幻觉） |
| `origin` | `auto` = 系统生成；`user` = 用户确认/手工添加 |
| `status` | `dismissed` = 用户标记为"不相关"，**永久保留、不再自动重建** |

**迁移**：在 `backend/app/database.py` 的 `initialize_database()` 里按现有风格追加 `CREATE TABLE IF NOT EXISTS` + 必要的 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`（幂等）。

---

## 5. 总体架构与数据流

```
               新文档入库
                    │
                    ▼
        提取需求（已有能力：requirement_service）
                    │
        ┌───────────┴────────────┐
        ▼                        ▼
  新增 FR (functional)     新增规则 (nfr/br/constraint)
        │                        │
        └──────────┬─────────────┘
                   ▼
          ① 规则分诊（每条新规则一次）
             判定：global / scoped / 非规则
                   │
                   ▼
          ② 候选召回 blocking
             跨类型 + feature 桶 + ANN + 词法 + 编号引用
                   │
                   ▼
          ③ FR 锚点判定（每条 FR 一次 LLM 调用）
             输入：1 条 FR + 其全部候选规则
             输出：每条规则的 相关? / 强度 / 理由
                   │
                   ▼
          ④ 合并写库（保留人工决策，见 §6.4）
                   │
                   ▼
        requirement_rules 表
                   │
        ┌──────────┼───────────────┐
        ▼          ▼               ▼
    需求详情      FR 面板        导出 / 聊天引用
```

---

## 6. 匹配算法

匹配质量 = **召回（相关规则是否进入候选）** × **判定精度（进入候选的有没有判对）**。这两段必须分开设计与度量。

### 6.1 步骤一：规则分诊（Rule Triage）

**目的**：识别全局规则，避免"一条全局规则 × N 条 FR"的边爆炸。

每条**新出现的规则**做一次轻量 LLM 判定：

```
输入：一条规则原文
输出：{"scope":"global" | "scoped", "why":"..."}
```

- `global`：对**每一条** FR 都以完全相同的方式生效，且没有任何一个子集受到更强约束（例："所有 API 响应都是 JSON"、"所有时间戳存 UTC"、"所有端点都需要鉴权"）→ 写一条 `scope='global'` 记录，**跳过后续逐 FR 匹配**。
- `scoped`：规则指向具体的功能、界面、端点、数据或流程。**安全/性能/可用性/合规并不等于 global** —— 只要文本点名了系统里某个具体东西，就是 scoped。默认 scoped。

> **注意这里的失效模式是不对称的**：误判成 global 的规则会**永远不挂到任何 FR**（recall 阶段直接排除它），一条也补不回来；而误判成 scoped 最多多召回几个候选，由 judge 兜底。所以 prompt 必须明确"默认 scoped"。早期版本的 prompt（"security, compliance, availability..."）把 26 条 NFR 里的 13 条判成 global，直接造成大片 FR 没有 NFR 可挂。

**收益**：全局规则本来会对几乎每条 FR 都判为相关（N 条边 + N 次判定），分诊把它压成 1 次调用 + 1 条记录。

**强制重跑时的分诊漂移**：分诊每轮都重跑，一条规则可能从 global 变成 scoped。`persist` 阶段会对所有本轮判为 scoped 的规则调用 `clear_global_rules()`，删掉遗留的自动 global 边（`origin='user'` 或 `status='dismissed'` 的保留），否则这条规则会被那条旧 global 边永久排除在 FR 候选之外。

### 6.2 步骤二：候选召回（Blocking）

对每个新条目 R，只在**互补类型**里召回候选（**绝不 FR×FR 或 规则×规则**）：

| 信号 | 作用 | 上限 |
|---|---|---|
| **feature 相同** | 精确分桶，高精度 | 40 |
| **向量近邻**（`embedding <=> ...`，**按 kind 分别取**） | 抓改写、跨 feature | 每种 10 |
| **词法重叠**（去停用词的名词交集 / Jaccard） | 抓专有术语 | 10 |
| **显式编号引用**（规则文本中出现 `FR-3`） | 精确 | 全部 |

合并去重后，用**混合分**预排序，取前 30 条进入判定：

```
score = 0.5 * cos_sim + 0.3 * jaccard + 0.2 * (feature_match ? 1 : 0)
```

> **按 kind 取近邻是必须的**：ANN 的近邻列表会被其它 FR 和"复述该 FR"的接口规格占满。参考项目实测：单一近邻列表下平均每条 FR 只有 **7.2** 个候选，**49% 的 FR 一条 NFR 都没进候选**；改成每种 kind 各取 10 条后，平均 30 个候选、三种 kind 全覆盖。这一层饿死的是判定质量，不是速度，所以不能省。

> **每种 kind 预留 6 个名额**：预排序后先按 kind 各取 6 条，再按分数补满 30 条。否则一堆措辞高度相似的候选（例如接口规格）仍然可能把某一类规则整体挤出 prompt。

> **召回宁可宽不可漏**：漏掉的规则永远连不上；多召回几条只是多几行 LLM 输入，成本可忽略。

### 6.3 步骤三：FR 锚点判定

**一次一条 FR**，把该 FR 的全部候选规则一次性交给 LLM：

```
输入：
  一条 FR 原文
  N 条候选规则（各带 code / kind / text）

输出：
  {"rules": [
     {"id": 12, "relevant": true,  "strength": "must",  "why": "..."},
     {"id": 30, "relevant": false}
  ]}
```

设计要点：

1. **锚点原则**：无论新条目是 FR 还是规则，判定都以 **FR 为主语**——"为了实现这条 FR，这条规则是否必须遵守？" 不要反过来问"NFR 和哪些 FR 有关"，因为规则文本往往很短，作主语时判定不稳定。
2. **必须输出 `why`**：逼模型给依据，显著减少乱挂，也便于用户复核。
3. **分强度**：`must` / `should` / `related`，避免"是/否"二值带来的边界噪声。
4. **一批一条 FR**：上下文一致，同 feature 的规则一起看，自然消歧。
5. **只判候选，不发明**：prompt 明确"只能从给定列表里选，不得新增"。

### 6.4 合并与人工决策保留

写库时遵循"**人工优先**"：

```
对每条候选 (fr_id, rule_id)：
    若已存在 origin='user' 或 status='dismissed' 的记录 → 不动
    否则 INSERT ... ON CONFLICT (fr_id, rule_id) DO UPDATE 更新 strength/rationale
```

用户在前端"标掉"一条错误关联时，写 `status='dismissed'`，之后任何自动重建都**不会复活**它。这是长期提升精度的关键闭环。

这条闭环要成立，`dismissed` 的记录必须**继续可见**：`GET /requirements/{id}/rules` 默认返回 `active`，FR 面板显式传 `include_dismissed=True`，把用户关掉的规则以划掉（`dismissed`）样式留在原位，并带一个"重新启用"按钮（`PATCH` 回 `status='active'`）。否则用户点一下就没法反悔，等于不可逆。

区分两种"忽略"：

| 作用范围 | 边的形态 | 影响 |
|---|---|---|
| 单个 FR | `scope='fr'`，`fr_id` 有值 | 只有这条 FR 不再看到该规则 |
| 整个项目 | `scope='global'`，`fr_id` 为 NULL | 该规则从项目级区块消失（`GET /requirements/rules/global` 读的就是这张表的 global 边） |

所以 global 规则的忽略按钮语义是"项目级"的，前端按钮文案要区分（`this requirement` / `this whole project`）。

**global 规则不落成 N 条边，但要在每个 FR 的清单里可见**：`list_fr_rules()` 只返回 `fr_id = ?` 的边，避免把项目级规则物化成 N 条边；读取时前端把 `GET /requirements/{fr_id}/rules` 已返回的 `global` 作为该 FR 清单的第一个分组（"Project-wide · applies to every requirement"）渲染，并按 kind 分组专属规则。计数拆开显示（`N requirement-specific rules + M project-wide rules`），`rule_count` 仍然只数 `fr_id = r.id` 的边，`global_rule_count` 单独统计。项目顶部另有一个折叠区块用于批量管理 global 规则。

早期版本把 global 塞进每个 FR 且不分组，导致每条 FR 都显示"matched against 15 rules"却没有区分，数字看起来是假的；现在的做法是**可见但明确分组**。

---

## 7. 增量处理（回答两个方向）

两个方向走**同一套函数**，因为本质都是"新条目 R → 在互补类型里召回 → 判定"：

| 场景 | 新条目 | 候选池 | 结果 |
|---|---|---|---|
| 新 FR 到来 | FR | 已有规则 | 新 FR 接上历史 NFR/BR |
| 新规则到来 | NFR/BR/constraint | 已有 FR | 新规则挂到多条历史 FR |

**增量判据**：沿用现有的 `analysed_at IS NULL` 标记。只有"未处理过"的条目才参与召回与判定；已处理的历史条目**不重复扫描**。

> 这是避免 `O(n²)` 的根本机制：永远只处理"增量"，而不是"增量 × 全量"的重新配对。

---

## 8. 冲突检测（可选，非核心）

用户可以直接肉眼比对；若要做自动检测，**只限定在"同一条 FR 已关联的规则集合内部"**：

- 集合很小（通常几条到几十条）→ `O(k²)` 完全可接受；
- 复用 `requirement_link_service` 的判定 prompt，把输入限制为该子集；
- **不做**全局扫描。

---

## 9. API 设计

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/projects/{pid}/requirements/rules/analyse` | 触发匹配（增量 / `force` 重检） |
| `GET` | `/api/projects/{pid}/requirements/{fr_id}/rules` | 取某条 FR **自己的**规则（`rules`），`global` 字段仍返回项目级规则以保持接口自洽 |
| `GET` | `/api/projects/{pid}/requirements/rules/global` | 项目级规则，整个面板读一次，不按 FR 重复 |
| `GET` | `/api/projects/{pid}/requirements/rules?rule_id=` | 反向查某条规则关联了哪些 FR |
| `PATCH` | `/api/projects/{pid}/requirements/rules/{id}` | 用户确认 / 标为 `dismissed` / 改强度 |

响应示例：

```json
{
  "fr": { "id": 12, "code": "FR1", "text": "..." },
  "global": [
    { "rule_id": 88, "code": "NFR9", "kind": "non_functional", "text": "...", "strength": "must" }
  ],
  "rules": [
    { "rule_id": 31, "code": "BR1", "kind": "business_rule", "text": "...",
      "strength": "must", "rationale": "退款窗口限制了该功能的实现", "origin": "auto" }
  ]
}
```

---

## 10. 前端展示

- **需求列表**：文件分组 + kind 过滤 + 搜索；展开一条需求显示正文、来源 chunk、关系 chips，以及可选的 wording 提示（vague / unmeasured / compound 等）。提示只是行内建议，不再有 Quality tab、分数或 `no_feature`。
- **需求详情**：每条已确认 FR 在 “Implementation rules” 面板里按 kind（NFR / 业务规则 / 约束）分组；每条可“确认 / 标为不相关”。
- **全局规则**：在 FR 面板顶部单独一块“全局规则”，所有 FR 共享展示，不重复出现。
- **Conflicts**：只列 `contradiction` 或 `needs_reconcile=true`；清晰说明为什么冲突，并只提供 keep / both / dismiss 这些真正需要人决定的操作。重复和纯细化不打断用户。
- **已移除**：Requirement Map / Matrix、Review tab、Features tab、Quality tab / 分数、feature 输入与展示。`feature` 字段只保留在后端匹配内部，不再出现在界面、API 响应或 CSV/JSON 导出中；wording 提示随需求列表一起返回，不再有单独的 quality 接口。

---

## 11. 性能设计

### 11.1 复杂度

| 阶段 | 复杂度 | 说明 |
|---|---|---|
| 规则分诊 | `O(新增规则数)` | 每条新规则 1 次调用 |
| 候选召回 | `O(新增 × k)` | k ≤ 30，且每种 kind 都有配额，与历史规模无关 |
| FR 锚点判定 | `O(新增 FR 数)` 次调用 | 每次带 ≤30 条候选 |
| 写库 | `O(边数)` | `ON CONFLICT` |

**没有 FR×FR 或 规则×规则，因此没有 `O(n²)`。**

### 11.2 索引与现有代码修复（P0）

> 以下三处是**现有分支已经存在的性能隐患**，本设计依赖它们被修复。

1. **向量索引缺失**：`requirements.embedding` 目前无 ANN 索引，`embedding_neighbours` 是每查询全表扫描。
   ```sql
   CREATE INDEX IF NOT EXISTS requirements_embedding_idx
       ON requirements USING hnsw (embedding vector_cosine_ops);
   ```
2. **审查页 `O(rows × links)`**：`routers/requirements.py::get_review` 对每条需求扫描全部链接。改为先按 `requirement_id` 建 `dict`，降到 `O(rows + links)`。

附加项（P1）：聊天侧缓存每行词集；`list_project_requirement_rows` 加分页。

### 11.3 Token 预算

| 操作 | 估算 | 评价 |
|---|---|---|
| 规则分诊 | ~200 tokens / 新规则 | 很省 |
| FR 锚点判定 | ~1000–2000 tokens / FR（FR + ≤30 候选） | 比"两两对"更省 |
| 增量全流程（新增 100 条） | ~10–20 万 tokens | 可接受 |
| `force` 全量重判（N=5000） | ~500 万 tokens、数千次调用 | 昂贵，需异步分片 |

### 11.4 规模阈值

| 规模 | 状态 |
|---|---|
| ≤ 几百条 | 无感知 |
| 几千条 | 需先完成 §11.2 的 P0 修复 |
| ≥ 上万条 | 必须完成 P0 + `force` 异步分片 |

---

## 12. 度量与调优

"相关"带有主观性，必须用**评测集**验证，且**分段度量**：

1. **评测集**：人工标注若干真实规格的 `(FR, 规则, 是否相关, 强度)`。
2. **召回率 recall@k**：标注相关的对，有多少进入了候选池？低 → 加大 top_k / 增加召回通道。
3. **判定精度 precision**：进入候选的，LLM 判对了吗？低 → 调 prompt / 换模型。
4. **人工反馈闭环**：统计 `dismissed` 比例，作为精度代理指标；被 dismissed 的模式用于迭代 prompt。

---

## 13. 风险与局限

| 风险 | 说明 | 缓解 |
|---|---|---|
| **召回天花板** | 词面不重叠、向量也不高的跨领域规则可能永远进不了候选 | 放宽 ANN top_k；接受部分漏配 |
| **过度挂靠（over-attach）** | LLM 可能把同 feature 的规则全挂上 | `why` 约束 + 强度分级 + 人工 dismissed |
| **全局规则识别错误** | 分诊判错会退化成 N 条边或漏配 | 分诊 prompt 明确标准；允许人工改 `scope` |
| **相关性主观** | 不同人对"相关"标准不同 | 明确判定标准；人工反馈 |
| **前缀依赖** | 依赖 §11.2 的 P0 修复 | 作为前置任务 |

---

## 14. 实施计划

| 阶段 | 内容 | 交付 | 工作量 |
|---|---|---|---|
| P0 | 评测集 + 判定标准；`requirement_rules` 表 + 迁移 | gold set、DDL | 1 天 |
| P1 | 规则分诊 + 跨类型候选召回 + FR 锚点判定 | 服务函数 | 2 天 |
| P2 | API（analyse / get / patch）+ 人工决策保留 | 接口 | 1 天 |
| P3 | 前端 FR 详情规则区 + 全局规则区 | UI | 1.5 天 |
| P4 | P0 性能修复（向量索引 / review / diff） | 补丁 | 1 天 |
| P5 | 用评测集调优 prompt 与召回参数 | 指标报告 | 持续 |

**验收标准**

- 增量新增 100 条需求，端到端 < 2 分钟，token < 20 万。
- 在评测集上：召回率 ≥ 0.85，判定精度 ≥ 0.75（阈值可依据实际调整）。
- 全局规则不产生逐 FR 的边。
- 用户 `dismissed` 的记录在重跑后不复活。

---

## 附录 A：DDL（完整）

见 §4。

## 附录 B：判定 Prompt 骨架

**规则分诊**

```
You decide whether a software requirement rule applies to every functional
requirement or only to some of them. Reply with one JSON object only:
{"scope": "global" | "scoped", "why": "..."}

global: the rule constrains every functional requirement in exactly the same
way, and no subset of features is affected more than another. Examples: "all
API responses are JSON", "all timestamps are stored in UTC", "every endpoint
requires authentication".

scoped: the rule is about specific capabilities, screens, endpoints, data or
workflows. Being a security, performance, availability or compliance rule does
NOT make it global — if the text names something concrete the system does, it
is scoped.

Default to scoped. A global rule is never attached to any individual functional
requirement, so answer global only when nothing narrower is being described.
why: one short sentence; for a scoped rule, name the capability it constrains.
Use only the requirement text given.
```

**FR 锚点判定**

```
You decide which of the listed rules a developer must follow when implementing
the given functional requirement. Reply with one JSON object only:
{"rules": [{"id": 12, "relevant": true, "strength": "must", "why": "..."}]}

Rules:
- relevant: true only if the rule constrains how this functional requirement is
  built or verified.
- strength: "must" (mandatory), "should" (recommended), "related" (context only).
- why: one short sentence explaining the link.
- Choose only from the ids given. Never invent a rule. Judge from the point of
  view of implementing the functional requirement.
```

---

## 11. 实施状态（Implementation status）

已按本设计实现，并接入 main 的 LangGraph 框架。

### 11.1 数据模型

- `requirements` 新增列 `rule_checked_at TIMESTAMPTZ`（与 `analysed_at` 分离，避免与关系检查互相标记）。
- 新表 `requirement_rules`：

  | 列 | 含义 |
  |---|---|
  | `fr_id` | 功能需求；`NULL` 表示 `scope='global'` |
  | `rule_id` | BR / NFR / constraint |
  | `scope` | `fr` \| `global` |
  | `strength` | `must` \| `should` \| `related` |
  | `rationale` | 一句话理由 |
  | `origin` | `auto` \| `user` |
  | `status` | `active` \| `dismissed` |

  约束：`UNIQUE (fr_id, rule_id)`；`UNIQUE (project_id, rule_id) WHERE scope='global'`（全局规则每个项目一条，不展开成 N 条边）。

### 11.2 LangGraph 工作流

- `backend/app/services/requirements/requirement_rule_service.py` —
  `START → triage → recall → judge → persist → END`
  - `triage`：每 20 条规则一次批量调用（`TRIAGE_BATCH`），返回 `{"rules":[{id, scope, why}]}`，判定 `global` / `scoped`。模型漏掉的 id 一律按 `scoped` 处理——错判成 global 会把这条规则从所有 FR 的候选池里摘掉，代价远大于错判成 scoped。
  - `recall`：纯 Python 分桶召回（feature + 向量 ANN（按 kind 分别取近邻）+ 词面 + 显式编号），无模型调用；已判定为 global 的规则不再作为 FR 候选。
  - `judge`：以 FR 为锚点，每条 FR 一次调用，只在其候选集合内选择；同时最多 `RULE_MATCH_CONCURRENCY`（默认 6，上限 16）条并发，每判完一条立即落库并标记，面板边跑边填充。
  - `persist`：写入项目级（global）边，然后标记规则已检查。FR 边由 `judge` 写入。
  - 写入语义：`judge` 对每条 FR 先删除它上一轮的 `origin='auto' AND status='active'` 边再写入，因此重建结果等于模型"现在"的判断，而不是历次判断的并集；`origin='user'` 和 `status='dismissed'` 的行始终保留。
  - 耗时参考（100 FR + 85 规则）：全量重建约 9 分钟——判定作用域 5 次调用约 72 秒，FR 匹配 100 次调用（每条 30 个候选，prompt 约 9k 字符）在 6 路并发下约 476 秒，单次均值 27 秒。吞吐仍受供应方按请求数限流约束（约 12–23 次/分钟），所以候选数与耗时基本成正比——把候选从 7 条放宽到 30 条，重建从 5.5 分钟涨到 9 分钟，但覆盖率从 78% 提到 97%。增量场景只重算受影响的条目，一条 FR 约 27 秒。
- `backend/app/services/analysis_service.py` 的 `after_analysis` 改为 LangGraph 编排图
  `START → organise → link → match → END`（两种专家共用，互相 no-op）。

### 11.3 API

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/projects/{id}/requirements/rules/analyse` | 触发（可 `force` 全量重跑），返回 `{pending, running, error}` |
| `GET` | `/api/projects/{id}/requirements/{fr_id}/rules` | 某条 FR 的全局规则 + 专属规则 |
| `GET` | `/api/projects/{id}/requirements/rules?rule_id=` | 反向：某条规则挂在哪些 FR 上 |
| `PATCH` | `/api/projects/{id}/requirements/rules/{edge_id}` | 人工确认 / 忽略 / 调整强度（写入即 `origin='user'`） |

### 11.4 聊天专家（Requirement Agent）

- 注册 `requirement` 专家（`backend/app/agents/experts/requirement.py`）+ 工具
  `list_requirements` / `read_requirement` / `rules_for_requirement`
  （`backend/app/agents/tools/requirement.py`），并复用文档工具。
- `/api/projects/{id}/chat` 现对 `requirement` 专家走 LangGraph（与 basic/academic 一致）。
- `AgentContext` 收集被引用的需求，`ChatResponse.requirements` 返回结构化引用；前端 requirement 聊天改用 `/chat` 并流式展示执行步骤。
- `/api/projects/{id}/requirements/ask` 保留为旧路径（向后兼容）。

### 11.5 性能

- `get_review`：先把链接按需求 id 建索引，从 `O(rows × links)` 降为 `O(rows + links)`。
- 需求向量 ANN 索引：pgvector 要求固定维度，当前 `embedding vector` 无维度，索引创建被安全跳过；待列改为 `vector(n)` 后自动生效。

### 11.6 测试

- `backend/tests/test_requirement_rules.py`（7 项）：新 FR 关联既有规则、全局规则不展开、反向查询、人工决定在强制重跑后仍保留、状态与权限。
- `backend/tests/test_agents.py`：Requirement Agent 通过 `rules_for_requirement` 返回并引用规则。
- `frontend/tests/requirement-chat.test.tsx`：requirement 专家经 `/chat` 回答并渲染需求引用。

---

## 12. FR 为中心的改造（FR-centric requirements）

目标：FR 必须准确、可控，且来源唯一。功能需求（FR）从**上传的文档**中由 LLM 抽取，但一律先成为**草稿**；只有用户确认后的 FR 才参与匹配、检索与引用。文档同时产出规则（BR / NFR / 约束），规则即时生效。

### 12.1 数据模型

- `requirements.source` 保持 `document | note | manual | import`（兼容历史数据；文档抽取的 FR 记为 `document`）。
- `requirements.confirmed_at TIMESTAMPTZ`（`NULL` = 草稿）：
  - 文档抽取：`functional` 行插入时为 `NULL`（草稿）；`non_functional` / `business_rule` / `constraint` / `other` 行插入时即写 `CURRENT_TIMESTAMP`（规则即时生效）。
  - note 行插入即确认。
- 迁移：`ALTER TABLE ... ADD COLUMN IF NOT EXISTS confirmed_at`、重建 `source` 的 CHECK，并把历史 `document` / `note` 的**非 functional** 行回填为已确认（历史 functional 行保留为草稿，等待确认）。

### 12.2 门禁（确认后才生效）

- 匹配池、未匹配计数、关系检查、旧 `/ask` 检索、Requirement Agent 的 `list_requirements` 一律排除草稿 FR：
  `kind <> 'functional' OR confirmed_at IS NOT NULL`（规则永不门禁）。
- 列表 / 导出 / review / 质量检查只包含已确认需求（`list_project_requirements` 默认 `include_drafts=False`）；草稿 FR 只出现在 FR 面板。
- **重新分析文档不会覆盖已确认 FR**：`replace_document_requirements` 保留该文档下已确认的 functional 行；同编号或同文的抽取结果不再重复插入。

### 12.3 文档抽取

- `requirement_service.SYSTEM_PROMPT` 一次性抽取全部需求并按 `kind` 分类（functional / non_functional / business_rule / constraint / other）。
- `normalise_kind` 接受常见别名（FR、NFR、BR、C 等），减少误归类。
- 上传时分**两条通道**：需求文档（可能含 FR）与支持性文档（不应含 FR），见 12.8。

### 12.4 专用 FR 入口（无导入）

- 后端 `backend/app/routers/frs.py`，前缀 `/api/projects/{id}/frs`：

  | 方法 | 路径 | 说明 |
  |---|---|---|
  | `GET` | `` | 列出 FR（草稿优先）+ 计数 + 匹配进度 |
  | `PATCH` | `/{fr_id}` | 编辑（改动正文会重置关系 / 规则检查） |
  | `DELETE` | `/{fr_id}` | 删除 |
  | `POST` | `/confirm` | 确认（可指定 ids，默认全部草稿），随后后台触发 `after_analysis` |

- 不再有手工新增，也没有 CSV / Markdown 模板导入：**上传文档是 FR 进入系统的唯一方式**（`fr_import_service.py` 与模板下载已删除）。

### 12.5 关系检查的范围

- `requirement_link_service` 只在**规则**之间配对：NFR / BR / constraint / other ↔ 同类。FR ↔ FR 不再检查：开发者无法据此行动，而且会生成需要人工裁决的重复 / 细化决定。FR ↔ 规则的**相关性**仍由 `requirement_rules` 匹配工作流负责；**不一致**由确定性通道 `sync_fr_rule_conflicts` 写入 `requirement_links(kind='fr_rule')`，避免两套机制在语义上重叠。
- 规则↔规则的候选除 embedding / 词面近邻外，还有确定性召回：同归一化 `feature`、同 endpoint、同指标名且数值不同。它只补召回，不替代 LLM 判定；`MAX_FORCED_PER_RULE` / `MAX_FORCED_PAIRS` 是硬上限。
- 草稿 FR 不参与关系检查；已确认 FR 也不再排队等规则↔规则分析（`count_unanalysed_requirements` 排除 `functional`）。
- 关系结果分两层：`relation`（duplicate / refinement / contradiction）描述形状，`needs_reconcile` 标记“同一对象同一范围的不同数值 / 数量 / 参数 / 行为”。只有 `contradiction` 或 `needs_reconcile=true` 会进入开发者视野（Conflicts tab 与 FR 规则清单的就地提示）；duplicate 与纯 refinement 只留在数据层作为 LLM 的安全阀。
- FR↔rule 的检查分两层。确定性层覆盖命名指标（`response` / `latency` / `respond` 视为同名）与 endpoint 显式参数个数，例如 FR 写 30 ms、规则写 50 ms，或 5 parameters vs 4 parameters；它在每次 link / rule 分析后重算，用户的 “Not a conflict” 决策按 `(source, target, relation)` 保留。模型层复用关系 prompt，只对每个 FR 最相近的最多 2 条已挂载规则检查（`MAX_FR_RULE_PER_FR=2`、`MAX_FR_RULE_PAIRS=120`），且只在 FR 刚匹配、FR 文本编辑后或手动全量重跑时运行。两层用 `origin` 分开存储，确定性刷新不会删掉模型发现。

### 12.6 前端

- 新增项目级视图 `frs`（`/projects/:id/frs`），仅在 Requirement 专家显示导航按钮。
- `frontend/src/components/requirements/FrPanel.tsx`：草稿 / 已确认筛选、逐条或批量确认、编辑、删除，并展开查看已匹配规则；文案指向“上传文档 → 草稿 → 确认”。
- 展开后的每条规则都带一个按钮：`active` 时是“忽略”（`PATCH status='dismissed'`），`dismissed` 时是“重新启用”（`PATCH status='active'`）。因此用户**不再需要**先有 `origin='user'` 才能操作——那条边本来就是自动匹配出来的，按钮必须对 `origin='auto'` 可见。每次判定后重拉当前 FR 的规则（同一条边可能被多条 FR 共享），global 规则另外重拉项目级列表。
- 在 FR 展开区内，global 规则的忽略 / 恢复写 `PATCH /requirements/{fr_id}/rules/overrides/{rule_id}`，只影响当前 FR；项目级 `<details>` 里的同一操作仍写共享 global 边。每条规则还有一个垃圾桶按钮，确认后调用 `DELETE /requirements/rule-library/{rule_id}` 从整个项目删除规则。
- 每条 FR 的清单分成两组：**Project-wide**（来自 `global`，标注 "applies to every requirement"）和按 kind 分组的**专属规则**；顶部的 `<details>` 仍保留，用于对整个项目批量管理 global 规则。计数拆成 `N requirement-specific rules + M project-wide rules`，分别来自 `rule_count` 和 `global_rule_count`。
- FR 卡片顶部的冲突提示同时覆盖“两条规则互相不一致”和“FR 与其规则不一致”；对 global 规则点 “Ignore” 走 override，不会误伤其他 FR。

### 12.7 review（已移除）

- 版本系统移除后不再有"未提交变更 / commit / discard"，也没有 `base` 文档。需求一旦抽取（规则）或确认（FR）就立即生效，靠 FR 面板的忽略 / 恢复与规则本身的编辑删除来控制。
- 独立的 `GET /requirements/review`、Review tab、`/requirements/questions` 与 Features tab 已删除。文档状态在需求列表的文件分组里显示；真正的分歧统一进入 Conflicts tab（只显示 `contradiction` 或 `needs_reconcile=true`），人工决策仍用 `keep_source` / `keep_target` 把落败一方标记为 `superseded`。FR↔rule 的 `kind='fr_rule'` 链接只在 FR 面板处理，不进入 Conflicts tab。

### 12.8 上传通道（requirement / supporting）

误判是不对称的：规则被误判为 FR 只是多一条可删的草稿（危害小），而 FR 被误判为规则（NFR / BR / other）会**直接进入匹配且无人复核**，FR 被漏抽则用户无从得知。因此把上传分成两条通道，由用户在**上传动作**上做出选择。

- **两条通道**：
  - **Requirements**（SRS/URS）：可能含功能需求。prompt 明确"每个功能需求是各自独立的编号小节（FR-1、FR-2 之类），逐节抽成一条 FR 并把编号原样保留为 `code`；不要把散落的正文当成 FR"，同时照抽 NFR / 业务规则 / 约束。
  - **Supporting**（policy / 接口 / API 说明）：**不应含功能需求**。prompt 声明这一点，并**硬过滤**掉 `functional`（`parse_reply(..., category="supporting")`）——这是唯一安全的硬过滤方向，因为该通道按约定本就不该有 FR。
- **自动对账靠编号，不靠正则**：编号会原样进入 `code`，所以漏抽会在 FR 面板里表现为**编号断档**，由人工确认门禁兜底。系统不做正则校验。
- **数据模型**：`project_documents.category VARCHAR(20) NOT NULL DEFAULT 'requirements' CHECK (category IN ('requirements','supporting'))`。
- **接口**：上传 `POST /api/projects/{id}/documents` 新增表单字段 `category`（未知值返回 422）；非 Requirement 专家忽略该字段并存为 `requirements`。
- **通道在选择上传时决定，之后不可原地更改**：要把一份文档换到另一条通道，就**删除后按新通道重新上传**；删除时勾选连带删除，才把旧通道产出的 FR/规则一起清掉（见 §12.9）。
- **重抽**：`reanalyse_documents` 按文档读取 `category` 再抽取；`_process_document` 上传阶段同样按通道抽取。supporting 文档只产规则，永不产出 FR。
- **supporting 文档只喂规则池**：它产出的规则**进入匹配池**，但不出现在需求列表的通道分组之外；`list_project_requirements(..., include_supporting=False)` 仍把它们排除在需求集合之外。
- **前端**：文件面板对 Requirement 专家分两组（Requirement documents / Supporting documents），各带自己的拖放区；工具栏两个上传入口（Add requirement files / Add supporting files）。卡片不提供切换通道的控件。

### 12.9 文档删除与来源（无版本）

版本系统已**整体移除**：`requirement_history_service.py`、`/changes*`、`/versions*`、`base/update` 角色、`after_analysis` 的 `version` 节点全部删除，`requirement_versions` 表不再创建也不再读取（旧库里已存在的历史表原样保留、不再使用，需要时手工 `DROP TABLE requirement_versions`）。替换它的是一条更简单的规则：

- **来源永远记住**。`requirements.document_id` 已有且 100% 填充；文档删除改为**软删除**（`project_documents.deleted_at`），文件与 `document_chunks` 清掉，但文档行保留。因此"这条 FR/规则来自哪份文档"永远可答，面板据此分组并标注来源文档已删除。
- **删除时由用户决定连带删什么**。`DELETE /api/projects/{id}/documents/{doc_id}?delete_rules=&delete_frs=`：
  - 默认（都不传）：只删文件，抽出来的 FR 与规则**全部保留**，仍指向该文档。
  - `delete_rules=true`：删掉该文档产出的非功能需求 / 业务规则 / 约束（`kind <> 'functional'`），挂在它们上面的 FR↔规则边随之级联删除。
  - `delete_frs=true`：删掉该文档产出的功能需求（草稿与已确认一并删）。
  - 前端把两个选择做成同一个删除对话框里的复选框，默认都不勾。
- **上传就是上传**。不做按文档替换、不做去重：重新上传一份改过的 SRS 会产生新的一批需求，用户通过删除旧文档（并按需连带删除）来清理。这样系统不需要知道"这两次上传是同一个槽位"。
- **需求列表只保留有解释力的文档**：`list_requirement_documents` 保留已删除文档，但当它一条需求都不剩（`count = 0`）时不再返回，避免删完还留一个空分组。
- **review 已移除**：`GET /requirements/review`、Review tab 和 `/requirements/questions` 已删除；文档状态在需求列表的文件分组里显示，跨文档分歧进入 Conflicts tab，人工决策仍然通过 `keep_source` / `keep_target` 把落败一方标记为 `superseded`。


