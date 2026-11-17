# 饲料法规 RAG 项目 · 现状报告

- **报告日期**: 2026-11-17
- **测量方式**: 生产环境实调 + 生产 D1 直查 + 本地门禁实跑 + 25 项体检脚本（非文档复述）
- **代码基线**: `deploy/c-b-hybrid` @ `3cc831d`（**本地领先 origin 1 个 commit，未 push**）
- **生产地址**: 前端 https://siliao-web.pages.dev · API https://siliao-api.guoguoping.workers.dev
- **生产部署**: Worker 最后一次部署 2026-11-16 17:28 · Pages 代理链路正常

---

## 〇、一句话结论

> **生产链路健康，语料结构无缺陷。** 相比 11-15 的报告，最大的变化是
> **HTML 实体残留已彻底修复并上线生产**（D1 实测 `&lt;` 残留 = 0），
> **问答延迟从「中位数 60s、偶发 524」回落到 8-18s**（本次 3 次实调无 524）。
> 剩余唯一业务阻塞没有变：**② 合规速查双闸门仍未开**。
> 本轮挖出一个新问题：**QA 答案质量不稳定**（3 次实调有 1 次返回「未找到相关规定」且引用为空）。

---

## 一、结论速览

| 维度 | 状态 | 本次实测依据 |
|---|---|---|
| ① 法规检索 | 🟢 **生产可用** | `/api/search?q=维生素C` 200 · 2.9s · 命中原文表格 |
| ③ 知识问答 | 🟡 **延迟已修复，质量不稳** | 3/3 次 200，延迟 **7.9 / 14.7 / 17.5s**（中位 14.7s）；**但 1/3 次返回「未找到相关规定」且 citations 为空** |
| ④ 知识图谱 | 🟢 **生产可用** | `/api/entities?q=维生素` → **15 条**（连跑 5 次稳定）；`/api/entity/烟酰胺` → 2 条关联 |
| ② 用量合规速查 | 🔴 **闸门未开** | 37 规则 + 387 目录 **双表全 `pending`** → 恒返回 `not_covered` |
| ⑤ 法规监测 | 🟢 **健康** | `/api/monitoring/runs` 200 · 连续 `status=ok` · bodiesFail=0 |
| ③ 多轮会话 | 🟢 **生产可用** | 表已建 · 引用正常 |
| 数据质量 | 🟢 **18 OK / 2 WARN / 1 BAD / 1 BLOCKED** | `quality_report.py --check` 实跑 |

**关键变化（vs 11-15 报告）**：
1. ✅ **HTML 实体残留清零** —— 1572 处 `&lt;`/`&gt;` 全部反转义并已同步生产 D1
2. ✅ **问答延迟回落** —— 60s 中位数 → 14.7s；本次 3 次无 524
3. 🆕 **QA 答案质量不稳定** —— 同问题 3 次有 1 次答「未找到相关规定」且零引用
4. 🔴 **bge 语料有 2 条幽灵向量** —— D1 已无该条目，语义层仍在召回
5. ⚠️ **本地领先 origin 1 个 commit** —— `3cc831d` 未 push

---

## 二、生产实测明细（2026-11-17 19:4x）

### 2.1 端点矩阵

| 端点 | 方法 | 实测 |
|---|---|---|
| `/` | GET | 🟢 200 · 1.0s |
| `/api/documents` | GET | 🟢 200 · 61177 B · 0.5s |
| `/api/search?q=维生素C` | GET | 🟢 200 · 31984 B · 2.9s · 命中含原文表格 |
| `/api/entities?q=维生素` | GET | 🟢 200 · **15 条**（连跑 5 次稳定） |
| `/api/entity/烟酰胺` | GET | 🟢 200 · 2 条关联条文 |
| `/api/entity/L-抗坏血酸(维生素C)` | GET | ⚪ 200 `entity_not_found`（括号别名未命中） |
| `/api/qa` | POST | 🟡 200 ×3 · **7.9 / 14.7 / 17.5s** · 1 次空引用 |
| `/api/compliance/usage` | POST | 🔴 200 `not_covered` · 闸门未开 |
| `/api/monitoring/runs` | GET | 🟢 200 · 连续 `ok` · found=5 · bodiesFail=0 |
| `/api/compliance/recipe` | POST | ⚪ 404（C2 未实现） |
| `/api/compliance/label` | POST | ⚪ 404（C3 未实现） |
| `/api/calendar` | GET | ⚪ 404（未实现） |

### 2.2 D1 远程直查（`wrangler d1 execute --remote`）

```
articles              3162   (body 1,269,999 字符 · p50=115 · p90=1460 · max=3000)
articles_fts          2976
chapters               531
documents              196
entities               481   (SUBSTANCE 398 / 其他类型 83)
substance_catalog      387   review_status: pending 387   ← 第二道闸门
compliance_rules        37   review_status: pending 37    ← 第一道闸门
```

**关键验证**：
- `SELECT count(*) FROM articles WHERE instr(body,'&lt;')>0` → **0**
  → **HTML 实体反转义已完整落地生产 D1**
- `SELECT count(*) FROM entities WHERE instr(name,'维生素')>0` → **15**
  → D1 数据正确，实体搜索功能正常（早期 0 条为 D1 读副本短暂不一致，复测已恢复）

### 2.3 基础设施

| 项 | 状态 | 实测 |
|---|---|---|
| 前端 https://siliao-web.pages.dev | 🟢 | 200 · 1.0s |
| Worker 直连 | 🟢 | 200 · 0.4s（11-15 报告里的「本机直连超时」已不成立） |
| Pages → Worker 代理 | 🟢 | 响应正常，`X-Proxied-By` 链路通 |
| bge 语义服务 | 🟢 | `https://ns.hbnongfengyuan.cn/health` 200 · BAAI/bge-m3 · dim 1024 · **corpus 3164** · uptime 84686s |
| 检索降级标记 | 🟢 | `degraded=false` · 语义召回生效 |
| ⑤ Cron | 🟢 | 连续 `status=ok` · found=5 · bodiesFail=0 · new=0 · rev=0 |

---

## 三、门禁现状（本地实跑）

| 门禁 | 结果 | 对比 |
|---|---|---|
| worker 单测 | 🟢 **309/309**（20 个测试文件） | 持平 |
| worker typecheck | 🟢 干净 | 持平 |
| 检索 eval | 🟢 recall@10 **76.0%** / MRR **0.647** | 与基线严丝合缝 |
| 引用准确率 | 🟢 100%（阈值 95%） | 持平 |
| 数据体检 25 项 | 🟢 **18 OK / 2 WARN / 1 BAD / 1 BLOCKED** | 11-16 是 17/3/1/0 |

> ⚠️ 体检脚本的 D1 读需要有效 token。**wrangler OAuth token TTL 只有 1 小时**，
> 本次实测前已跑 `python build/export/refresh_cf_token.py` 刷新（过期时 401）。

---

## 四、🔴 唯一业务阻塞：合规速查双闸门（未变）

```
compliance_rules    : 37 条 | pending 37  | reviewed 0
substance_catalog   : 387 条 | pending 387 | reviewed 0
```

生产实测（参数齐全）：
```json
POST /api/compliance/usage
{"substance":"维生素C","species":"猪","value":200,"unit":"mg/kg"}
→ {"status":"not_covered","matchedSubstance":null,"matchMethod":null,
   "ruleHits":[],
   "coverageGap":{"reason":"规则库未覆盖该物质/动物组合, 需人工确认",
                  "relatedArticles":[...]}}
```

**两道闸门任一没开都恒返回 `not_covered`** —— 只开规则不放行目录没有用。
`review_checklist.csv` 37 行的 `decision` 列 **仍 100% 为空**，一条都没校核过。

**这是业务方的人工动作，不是技术债。** 人工量：37 规则 + 387 目录 ≈ 2-3 小时。

---

## 五、🆕 本轮新发现的问题

### 5.1 【P1 · 答案质量】同问题 3 次实调有 1 次答不出来且零引用

同一问题「维生素C 限量」连跑 3 次：

```
try1  200  17.5s  ✅ 答案正确（猪150～300 mg/kg …）  有引用
try2  200  14.7s  ❌ "未找到相关规定"                citations: []   ← 空引用
try3  200   7.9s  ⚠️ "未找到相关规定。检索证据[3]仅列示了…"  有引用但自我否定
```

**根因判断**：try2 的 `retrieval` 数组非空（能拿到 `…46_饲料添加剂安全使用规范__p001_s00`），
但**引用抽取环节没把证据转成 citations** → LLM 认为「没有证据」→ 拒答。
try3 更严重：**检索到了正确条文，LLM 却自己否定**。

这是比延迟更严重的问题 —— **延迟是慢，答不出来是错**。
11-15 报告只记了「延迟 + 524」，没测出这个。

**这条必须在下一轮修复**：引用抽取的失败路径需要单测覆盖，
以及 prompt 里对「检索证据非空但引用为空」这种组合要有兜底。

### 5.2 【P2 · 语义层】bge 语料有 2 条幽灵向量

```
BGE_COVERAGE: bge 3164 条 · D1 3162 条 · D1 有而 bge 无 0 · bge 有而 D1 无 2
  · …126_农业农村部办公厅关于开展"瘦肉精"专项整治行动的通知__a004_s08
  · …126_农业农村部办公厅关于开展"瘦肉精"专项整治行动的通知__a004_s07
```

语料反转义后切分边界变了（`0652.md` 变短 → 少 2 片），D1 已删，
但 **bge cache 还留着旧向量** → 语义层召回这些 id 时 Worker 取不到正文，返回空条目。

`build/export/embed_articles.py` 在 11-17 commit 里已加了内容哈希校验（能识别这类孤儿），
但 **bge 服务端的 cache 还没重灌** —— 需要在 bge 侧跑一次重建。

### 5.3 【P2】`/api/entity/L-抗坏血酸(维生素C)` 返回 `entity_not_found`

括号别名查询未命中（`/api/entities?q=维生素` 能命中 15 条）。
说明**单实体端点的别名解析路径与列表端点不一致** —— 列表走 `instr(name,?)`，
单实体端点走另一套 alias 匹配。两条路径需要对齐。

### 5.4 【流程】本地领先 origin 1 个 commit

```
deploy/c-b-hybrid  3cc831d [origin/deploy/c-b-hybrid: ahead 1]
  fix(corpus): HTML 实体反转义 + 三个同步口径修正
```

**D1 的数据已经同步了**（实测 `&lt;` 残留 = 0），但**代码本身没 push**。
下次 push 会触发 deploy workflow 重部署 Worker —— 这是好事（把 11-17 的改动固化到部署），
但要意识到 **push = 一次生产重部署**。

---

## 六、代码结构（ADR-004 DDD 落地态）

```
query/worker/src/
├── index.ts                        (只做「Request 交给路由层」)
├── interfaces/http/routes/         regulation / inquiry / compliance / retrieval / monitoring
├── interfaces/acl/                 llm · llm-stream · embedding · regulation · moa-source
├── application/                    inquiry · compliance · monitoring
├── domain/                         ① regulation ② compliance ③ inquiry ④(空壳) ⑤ monitoring
└── infrastructure/                 persistence/d1(6 repo) · persistence/retrieval(hybrid)
```

**ADR 台账**：

| ADR | 主题 | 状态 |
|---|---|---|
| 0001 | 检索后端选型 FTS5(trigram) | Accepted |
| 0003 | 语料重建 + bigram RRF + 标题加权 | Accepted |
| 0004 | DDD 限界上下文与分层 | **Proposed（待业务方确认后转 Accepted）** |
| 0005 | 方案文档 vs 实现对照 | 提案 |
| 0006 | M4 监测数据源选型与实现路径 | Accepted（已实现） |

> ⚠️ ADR-004 仍是 **Proposed**。它是整个代码结构的宪法，建议顺手转 Accepted。

---

## 七、未完成功能（实测复核）

| # | 功能 | 状态 | 阻塞 | 工作量 |
|---|---|---|---|---|
| 3 | **37 条规则校核** | ⏳ **等人** | **业务方人工** | 2-3 小时 |
| 3b | **🆕 387 条物质目录放行** | ⏳ **等人** | **业务方人工** | 需先核名/别名 |
| 5 | 组合/条件规则抽取 | 🚧 未开工 | 可做 | 1-2 天 |
| 4 | 禁用规则抽取 | 🚧 未开工 | 可做 | 2-3 天 |
| 9 | 合规日历 | 🚧 未开工 | 可做 | 2-3 天 |
| 10 | 版本追溯 + 领域标记 | 🚧 未开工 | 可做 | 2-3 天 |
| 6 | C2 配方批量审查 | 🚧 未开工 | 可做 | 5-8 天 |
| 7 | C3 标签审查(GB 10648) | 🚧 未开工 | 可做 | 5-8 天 |

**依赖链**：#4 禁用规则 → #6 C2 配方审查。

**⑤ 监测的剩余缺口（诚实列）**：
`RegulationReleaseDetected` **无消费者**（`ingestRelease` 未开）· **无推送通道**（订阅表只落库不发通知）·
只到**公告级 diff**（条文级未做）· 关键词表需人工维护 · 无爬虫健康外部告警。

**明确不做（数据源不存在，不是没排期）**：
企业资质审查 · 抽检「同类产品风险提示」 · 合规日历·换证年检提醒 ·
真正的历史版本回溯 · 「物质→可用替代品」映射 · 跨模块 Planner。

---

## 八、下一步（双档）

### 快档（半天到一天，纯工程，无人工依赖）

| 项 | 做法 | 收益 | 代价 / 债 |
|---|---|---|---|
| **A1 · 修引用抽取的失败路径** | 排查「retrieval 非空但 citations 为空」，补单测锁死 | **消除「答不出来」** —— 比延迟更严重 | 需复现用例进 eval |
| **A2 · 对齐单实体端点的别名解析** | `/api/entity/L-抗坏血酸(维生素C)` 应命中 | 括号别名检索可用 | 与列表端点共用一套匹配器 |
| **A3 · bge cache 重建** | 在 bge 侧按新语料重灌，丢弃 2 条孤儿向量 | 语义层不再返回空条目 | bge 服务一次全量重建 |
| **A4 · push `3cc831d` + 触发部署** | 落后的 commit 上线 | 代码与生产数据对齐 | **push = 一次生产重部署**，需确认 |
| **A5 · ADR-004 转 Accepted** | 改 ADR 状态 | 架构宪法落地 | 无 |
| **A6 · 文档同步** | README / project-status 停在 11-09 | 消除认知偏差 | 无 |

### 对档（1-2 周）

| 项 | 做法 | 收益 | 代价 / 债 |
|---|---|---|---|
| **B1 · 双闸门开闸** | 37 规则逐条校核 + 387 目录核名放行 | ② 正式上线，三态可实测 | **人工 2-3 小时，卡在人** |
| **B2 · 问答质量 eval 体系** | 建「引用抽取成功率」指标 + 真实 API 跑全量 | 防止「答不出来」回归 | 需真打 API，成本上升 |
| **B3 · #10 版本追溯 + 领域标记** | 加 `domain` + `supersedes_doc_id` | 支持「只查兽药法规」 | schema 变更 → 单独 migration（**绝不能重跑 schema.sql**） |
| **B4 · #5 + #4 规则抽取** | 组合/条件 + 禁用规则 | 覆盖 39 个含「禁用」条款的文件 | 抽取必须走 `review_status` 闸门 |

### 我建议的顺序

> **A1 → A2 → A3 打包做（纯工程，无人工依赖），同时把 B1 的校核清单发给业务方。**
> A1 是本轮唯一**产生错误答案**的问题 —— 延迟已经回落，答案对错才是业务命门。
> B1 是 ② 上线的唯一门槛，但**卡在人**，越早发起越好。

---

## 九、已踩过的坑（别重蹈）

1. **`return promise` 不会进 try/catch** —— 必须 `return await promise`。
2. **`.gitignore` 行内注释不生效** —— `Images/   # 说明` 整行都是匹配模式，曾提交 3.2GB 扫描图。注释单独占一行。
3. **不能重跑 `schema.sql`** —— 生产库 3162 条条文，wrangler 4.127+ 对「schema 变了」的库报 `D1_RESET_DO`，**会清空远端表**。用 `migrate_c1.sql` / `migrate_c15.sql` 单独跑。
4. **不要用 wrangler OAuth token 跑 CI** —— 1 小时过期且 refresh_token 每次轮换。
5. **SQLite 的 `LIKE` 对中文无效** —— 实测 `?q=维生素` → 0 条。改用 `instr()` → 15 条。**换回 LIKE 不会报错，只是永远搜不到东西。**
6. **eval 不指定公网 BGE 地址会静默退化** —— 看着像指标掉了，实际没测到 hybrid。
7. **reasoning 模型 `max_tokens` 与 `content` 共用配额** —— 给太小答案整段变空，给太大延迟劣化到 40-60s，**再大就撞 100s 变 524**。
8. **合规速查是两道闸门** —— 只校核规则不放行目录，判定恒为 `not_covered`。
9. **`/api/qa` 的 body 字段是 `q`**（别名 `question`/`ask`）。写错字段名会静默返回 400 `missing_query`。
10. **`/api/compliance/usage` 必须 `value` 数字 + `unit` 必填** —— 缺一个都是 400。
11. **GB 10648 的 PDF 文本层是坏的** —— Identity-H CID 但没有 ToUnicode CMap，`get_text()` 抽出来是乱码，**渲染却完全正常**。只能 OCR。
12. **`MiniMax-Text-01` 已被 provider 下线**(404)。
13. **reasoning 模型会吐 `<think>` 思考块** —— 不剥掉会污染语料（而且这段话会进 D1 被检索到）。
14. **`ingest_minimax.py` 把 `minimax/` 下任何非「`<4位数字>.md`」的目录当成一份新文档** —— OCR 工作目录放 `minimax/` 里会被吃成一个新文档。工作产物要放语料树**外面**。
15. **article_id 会被复用** —— 语料重切后，同 id 可能对应完全不同的正文。增量同步的 FTS 差集必须比**内容**，不能只比「存在与否」。
16. **Windows 终端发中文 JSON 给 curl 会变乱码** —— 实测中文问句 16/22 个字符变成 U+FFFD，导致检索跑偏、LLM 答「未找到相关规定」。**这会伪装成「检索坏了」**。验证接口用 Python `urllib`（显式 `.encode('utf-8')`）。
17. **wrangler OAuth token TTL 只有 1 小时** —— 过期后 D1 写入/读取报 401。用 `python build/export/refresh_cf_token.py` 刷新（过期也能用）。
18. **D1 读副本可能短暂不一致** —— 本轮首次调 `/api/entities?q=维生素` 返回 0 条，复测 5 次全部 15 条。**单次 0 条不能立刻判死**，必须复测再下结论。
19. **改正文必须连 FTS 一起重灌** —— `articles` 改了正文而 FTS 没跟上，搜到的还是旧文。`sync_d1_corpus.py` 现在按**内容 + sort_order** 比对。
20. **`sort_order` 也要比** —— 语料重切后条文位置会变（反转义让 0652.md 变短 → 切分少 2 片 → 后面条文 `_ord` 全部前移）。只比正文识别不出来。

---

## 十、资源快照

| 项 | 值 |
|---|---|
| 语料 `minimax/` | 1021 页 → 4.8 MB |
| D1 `articles` | 3162 条 · body 1,269,999 字符 |
| D1 `articles_fts` | 2976 条（刻意排除封面/目录 186 条） |
| bge 服务 | `https://ns.hbnongfengyuan.cn` · BAAI/bge-m3 · dim 1024 · corpus **3164**（D1 是 3162，差 2 条幽灵） |
| LLM | MiniMax-M3.1-Flash（reasoning 模型，OpenAI 兼容端点） |
| Worker 最后部署 | 2026-11-16 17:28 |
| tag | `v1.0.0-production` @ `b4645d7`（纯 RAG 基线，M1~M4 均在其后） |

---

## 关联文档

| 文档 | 关系 |
|---|---|
| `docs/project-status-2026-11-15.md` | 上一版现状（本报告的增量来源） |
| `docs/data-quality-report-2026-11-16.md` | 数据质量体检报告（25 项检查） |
| `docs/unfinished-features.md` | 未完成功能清单 |
| `docs/adr/0004-ddd-bounded-contexts.md` | DDD 限界上下文（**仍 Proposed**） |
| `docs/deployment-info.md` | 生产资源与凭据权限 |
| `build/export/quality_report.py` | 本报告的体检脚本（25 项） |
| `build/export/sync_d1_corpus.py` | D1 增量同步（按内容 + sort_order 比对） |
| `build/export/embed_articles.py` | bge 向量生成（内容哈希校验 + 孤儿丢弃） |
| `build/export/apply_review_checklist.py` | **两道闸门**的权威说明 + 回写脚本 |
