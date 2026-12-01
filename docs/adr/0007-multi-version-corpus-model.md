# ADR-007 · 多版本法规库 —— 版本模型与检索语义

- **状态**: Proposed(待业务方确认后转 Accepted)
- **日期**: 2026-12-01
- **决策者**: qingmang(青芒 CTO)
- **关联**: ADR-004(DDD 限界上下文)、ADR-006(M4 监测数据源 —— 版本管理的上游)
- **触发**: 客户需求「目前以 2023 版本为基线,后续提供更多的饲料法规网址同步更新,但需要支持版本管理;做成支持后续输入新版本资料,查询时返回不同版本的相关内容」
- **基线**: `deploy/c-b-hybrid` @ `c3a9b75`(生产 `d07de383`)
- **关联方案**: Obsidian `projects/siliao/多版本法规库方案-2026-12-01.md`

---

## 背景

### 1. 当前系统是单版本 RAG,且「版本」这个概念是空的

实测(2026-12-01):

```
documents    doc_id(PK) · ... · version TEXT DEFAULT 'v1'   ← 字段存在,但从未写入真实值
articles     article_id(PK) · chapter_id · doc_id · number · body · sort_order   ← 无版本维度
chapters     chapter_id(PK) · ...                          ← 无版本维度
articles_fts article_id UNINDEXED · ...                    ← 无版本维度
entities / entity_articles                                  ← 无版本维度
```

生产库里 `documents.issue_date` **196/196 全为 NULL**,有文号的文档只有 **53/196**。

### 2. 决定性约束:article_id 会静默撞车

`build/export/ingest_minimax.py` 的 id 生成规则:

```
<doc_slug>_<文件序号>_<条序号>       三段式,不含版本
```

同一份《饲料和饲料添加剂管理条例》出 2023 版和 2026 版,`doc_slug` 相同 →
`article_id` **完全相同** → `seed_d1.sql` 的 `INSERT OR REPLACE` 会**静默覆盖**。

这不是报错,是数据丢失且无痕迹。项目已有相关教训:
> 坑 #15:`article_id` 会被复用 —— 语料重切后,同 id 可能对应完全不同的正文。

### 3. 多版本有真实业务价值(不是伪需求)

语料实测(2023 版)维生素D3 限量:「鱼类 3000 IU/kg · 其他动物 2000 IU/kg」。

而第 1025 号公告(2026-05-29)已改为:
> 「鲑科鱼 60000 IU/kg」「其他鱼 3000 IU/kg」

**同一个问题,不同版本答案不同。** 合规判定若不知道用的是哪版,会给出**现行有效但错误**的结论。

### 4. 已有资产(不是从零开始)

| 资产 | 位置 | 可复用性 |
|---|---|---|
| `documents.version` 字段 | `schema.sql` | 字段已在,但从未用过 |
| `change_type`(new/revised/unchanged)+ `fingerprint` | `migrate_monitoring.sql` | **直接可复用**做版本去重 |
| `release_key`(公告号) | `regulation_releases` | 天然的版本标识符 |
| `rule_set_version`(NOT NULL + 索引) | `compliance_rules` | 已有版本化先例与查询模式 |
| 1941 / 2976 条文有「第X条」中文编号 | 语料实测 | 跨版本对齐的自然键 |
| `moa-source.acl.ts` | `interfaces/acl/` | 网页抓取的现成骨架(ADR-006) |

---

## 决策

### 决策 1 · 版本粒度 = **法规级**(汇编作为承载容器)

| 候选 | 结论 |
|---|---|
| A. 汇编级(一次导入 = 一个快照) | ❌ 汇编里的**单部法规**修订无法单独版本化,而客户说的「提供更多法规网址」单位恰恰是法规 |
| **B. 法规级 + 汇编作容器** | ✅ **采纳** —— 版本主体是法规,汇编只是导入批次 |
| C. 条文级 | ❌ 条号会因插入/删除错位,不能作主键,复杂度爆炸 |

### 决策 2 · **双 id 分离**

| 概念 | 字段 | 语义 |
|---|---|---|
| 逻辑文档 id | `doc_id` | 跨版本稳定,检索/引用/前端路由用 |
| 物理版本 id | `doc_version_id` = `<doc_id>@<version_id>` | 含版本,存储/主键用 |

`article_id` 加版本后缀:`<原 id>@v2023`。
→ 根治主键撞车,且 bge 向量天然按版本隔离(向量键本来就是 article_id)。

### 决策 3 · 版本谱系用 **(文号, 条号)** 关联,不用 article_id

- 文号是法规的权威唯一标识(「中华人民共和国国务院令2011年第609号」),跨版本稳定
- 条号「第X条」实测覆盖 1941/2976 条,跨版本可比对
- 文号缺失时(143/196 文档)降级用 **标题 + 条号**
- `doc_versions.supersedes` 显式记录「谁取代谁」,由 ⑤ 的 `change_type=revised` 驱动

### 决策 4 · 幂等去重:同文号 + 同内容哈希 → **不产生新版本**

复用 ADR-006 的 `fingerprint` 算法。避免「同一批文件反复导入」产生版本爆炸。

### 决策 5 · 检索默认返回**现行版**,`?versions=all` 才展开全部

显式意图,不做魔法。默认全开会用历史版淹没用户 —— 而合规场景下用户要的是**现行有效**的结论。

### 决策 6 · 版本管理**不新建上下文**,归 ① 法规上下文的子域

理由:
- ADR-004 已定义 ⑤ 监测的事件契约(`RegulationReleaseDetected` → `RegulationVersionIngested` → `RulesRecalculated`)
- 版本数据是「法规文档」的数据,天然属 ①;⑤ 只负责**产出变更事件**
- 与 `compliance_rules.rule_set_version` **统一版本语义** —— 否则会出现「文档版本」和「规则版本」两套编号,回溯时对不上

### 决策 7 · 迁移采用**只增不改**的独立 migration

新建 `query/worker/migrate_versioning.sql`,**绝不重跑 `schema.sql`**。

> 铁律:生产库 3162 条条文,wrangler 4.127+ 对「schema 变了」的库报 `D1_RESET_DO`,**会清空远端表**。
> 历史教训:`migrate_c1.sql` / `migrate_c15.sql` 都是这么单独跑的。

---

## 目标数据模型

```
corpus_versions (version_id PK, label, source_type, imported_at, note)
      │ 1:N
      ▼
doc_versions (doc_version_id PK, doc_id, version_id, doc_number, title,
              issue_date, effective_date, status, supersedes, source_url, content_hash)
      │ 1:N
      ▼
article_versions (article_version_id PK, doc_version_id, article_id, number, body, sort_order)
```

`status`: `current | superseded | draft | repealed`

---

## 检索层改造点(实测定位)

```
query → FTS5(trigram) + phrase + bigram RRF  ─┐
      → bge 语义召回 ───────────────────────────┤
                                              ├→ RRF 融合 → hydrate → filter
```

| # | 文件/位置 | 改造 |
|---|---|---|
| 1 | `RetrievalParams` | 加 `versionIds?` / `docIds?` / `includeAllVersions?` |
| 2 | `articles_fts` | 加 `version_id UNINDEXED` 列 → 可 `AND version_id IN (...)` |
| 3 | `hybrid-retriever.adapter.ts` 的 `hydrate` | JOIN `articles → doc_versions → corpus_versions`,把版本元数据带进 hit |
| 4 | `build/export/ingest_minimax.py` | 加 `--version`;article_id 加后缀 |
| 5 | `build/export/sync_d1_corpus.py` | 增加「同 id 不同内容 → 判为新版本」而非「就地改动」 |
| 6 | `build/export/embed_articles.py` | 向量按版本隔离(改 article_id 即自动隔离) |

---

## 后果

### 正面
- 合规结论可回溯到「当时用的哪版」—— 审计刚需
- 同一法规多版本并存,新旧结论都能呈现
- 与 ⑤ 监测的事件流天然衔接(`RegulationVersionIngested` 已有定义)
- 与 `rule_set_version` 统一版本语义

### 负面 / 代价
- **必须重灌 D1 + 重跑 bge**(article_id 变了)—— 这是本决策最大的成本项
- 检索层 + 前端都要加版本维度,改动面不小
- 需要跨版本对齐算法,而**当前只有一版数据,算法无法用真实数据验证**
- D1 存储与 bge corpus 随版本数线性增长(实测当前正文 1.27MB / 3162 条,版本成本可忽略)

### 风险与对策

| 风险 | 对策 |
|---|---|
| 主键撞车导致静默覆盖 | article_id 加版本后缀(决策 2) |
| 跨版本对齐不准(条号错位) | 对齐后逐条比对,不承诺「第N条对第N条」;差异高亮标注「无法对齐」 |
| 重灌 D1 出事故 | 独立 migration + 先 dry-run + 备份(生产 3162 条不能丢) |
| 版本爆炸 | 幂等去重(决策 4) |

---

## 未决事项(需业务方拍板)

| # | 事项 | 建议 |
|---|---|---|
| 1 | 版本粒度 | 法规级(本 ADR 决策 1) |
| 2 | 旧版本是否保留 | **全部保留** —— 审计刚需,存储成本可忽略 |
| 3 | 默认返回哪个版本 | 默认现行版 + `?versions=all`(本 ADR 决策 5) |

---

## 实施顺序(阶段 0 → 3,不可跳序)

| 阶段 | 内容 | 风险 |
|---|---|---|
| **0 地基** | 建表 + FTS 加列 + 现有 3162 条挂 v2023 | 🟢 零(只增不改) |
| **1 快档** | 检索层版本过滤 + hit 带版本元数据 + 前端版本标签 | 🟢 零 |
| **2 对档** | 导入器版本化 + article_id 后缀 + 对齐器 + supersedes 链 + 版本切换 UI | 🟡 中(要重灌) |
| **3 对档+** | 网页增量导入器 + 差异高亮 + 审计回溯 | 🟡 中 |

> **建议先做阶段 0-1(2-3 天)**,验证「现有 3162 条挂 v2023」这个前提成立 ——
> 这一步会暴露真实的对齐难点,再决定是否投入阶段 2。
> 理由:跨版本对齐的复杂度取决于客户后续给的网址数据结构,现在只有一版,**无法用真实数据验证**,硬写风险高。
