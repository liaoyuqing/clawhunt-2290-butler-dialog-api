# 会员空间管家对话接口（S3-MINI-079）

会员端管家会话 API。问题归一化后与已审核知识的 question 完全一致，或相似度达到阈值时，逐字返回命中知识答案并附来源；低于阈值时生成 AI 草稿进入 L1 人工复核队列，复核通过后才对会员可见。涉及费用、价格、合同等金额语义的问题不进入 AI 生成，直接转人工。

本仓库是独立可运行的交付件：包含 FastAPI 服务、SQLAlchemy 2 模型、Alembic 迁移、30 条虚构知识/问答评测集、复核领域函数，以及连接真实 PostgreSQL 16 与 Redis 的集成测试。

## 1. 交付范围

- 会员管家会话：创建或复用当前 active 会话，记录入口页面与入口上下文。
- 消息收发：1–500 字校验，同一会员每分钟最多 10 条。
- 已审核知识直答：归一化后与知识 question 完全一致，或相似度达到 `BUTLER_KB_THRESHOLD`（默认 0.82）时返回 `kb_answer`；正文直接取命中知识答案原文，不重写，并返回引用来源。
- AI 草稿复核：低于阈值的问法统一调用生成，落库为 `pending` 且 `visible_to_member=false`，会员只能看到系统提示；只有金额关键词在检索/生成前转人工。
- 复核流转：`approve_draft`、`edit_and_approve`、`reject_draft`、`list_pending_drafts` 四个领域函数，带行锁、幂等与状态冲突保护；批准时写入 outbox 并发布 `butler.reply_ready`。
- 增量拉取：`after` 游标只返回会员可见消息；未读数按会话统计。
- 安全边界：金额关键词转人工；联系方式出站脱敏。

## 2. 技术栈

- Python 3.11+、FastAPI 0.115、SQLAlchemy 2.0、Alembic 1.14、psycopg 3
- PostgreSQL 16、Redis（限流与事件扇出）
- pytest 8 + httpx TestClient

目录：

```text
app/
  api/mini_butler.py      # 4 个会员端接口与消息编排
  domain/review.py        # 复核领域函数（工作台调用）
  services/butler_service.py  # ButlerService 协议 + 离线桩
  models.py               # 5 张业务表
  schemas.py              # 请求/响应契约
  security.py             # 联系方式脱敏
  keywords.py             # 金额关键词
  rate_limit.py           # Redis 固定窗口限流
  events.py               # outbox + Redis 发布
  seed.py                 # 知识投影种子脚本
alembic/                  # 迁移
data/knowledge_qa_30.json # 30 条虚构知识/问答
docs/                     # 验收映射、实测日志、OpenAPI
tests/                    # 64 个离线单测 + 39 个集成用例
```

## 3. 本地运行

依赖一个 PostgreSQL 16 数据库和一个 Redis 数据库。所有连接信息只从环境变量读取，仓库不保存任何真实凭据。

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

export DATABASE_URL='postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler'
export REDIS_URL='redis://cache.internal:6379/0'

alembic upgrade head
python -m app.seed --member-id 11111111-1111-4111-8111-111111111111
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

健康检查：`GET /healthz`；OpenAPI：`docs/openapi.json` 或运行后的 `/docs`。

会员身份边界（本工单用桩）：请求头 `X-Member-Id`、`X-Org-Id`、`X-Site-Id` 均为 UUID。`X-Member-Id` 缺失返回 401；任一 UUID 非法、或该会员在目标 org/site 没有 active membership 时返回 403。org/site 缺省时使用配置中的演示值。服务默认只绑定回环地址，生产环境由网关/反向代理注入这三个身份头并限定来源，服务本身不直接暴露公网。正式环境由会员登录工单签发身份，替换 `app/api/mini_butler.py::get_identity` 即可，业务层无需改动。

## 4. 数据模型

所有业务表统一带 `id`(UUID)、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`（软删）。

| 表 | 用途 | 关键点 |
| --- | --- | --- |
| `butler_sessions` | 管家会话 | `(org_id, member_id)` 上仅 active 的部分唯一索引，保证并发下只复用一条会话 |
| `butler_messages` | 会话消息 | `role`=member/butler/system；`source_type`=member_text/kb_answer/ai_draft/system_prompt/human_reply；`review_status`=pending/approved/rejected；`citations`、`ai_draft`、`meta` 为 JSONB；`seq` 为单调插入序号，分页与展示按它排序，避免粗粒度系统时钟导致 `created_at` 相同 |
| `butler_events` | 事件 outbox | `(event_type, aggregate_id)` 唯一，保证重复批准不产生重复事件 |
| `butler_knowledge` | 已发布知识读模型 | 知识库工单是事实源；这里是检索桩读取的本地投影，`status` 必须为 `published` |
| `butler_memberships` | 会员身份读模型 | 网关身份头的 org/site/member 组合必须命中 active 行；会员/空间工单为事实源，本仓库提供 seed 与只读校验 |

## 5. 接口

统一前缀 `/api/mini/butler`，除健康检查外都要求会员身份头。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/sessions` | 创建或复用 active 会话；返回 `201`（新建）或 `200`（复用） |
| POST | `/sessions/{session_id}/messages` | 发送消息；返回 `kb_answered`、`pending_review` 或 `handoff_required` |
| GET | `/sessions/{session_id}/messages?after=&limit=` | 仅返回 `visible_to_member=true` 的消息，按 `seq` 升序增量拉取 |
| GET | `/unread` | 当前会员未读的管家回复数 |

发送消息请求：

```json
{ "content": "访客如何预约会议室？" }
```

直答响应（节选）：

```json
{
  "status": "kb_answered",
  "messages": [
    { "role": "member", "source_type": "member_text", "content": "访客如何预约会议室？" },
    {
      "role": "butler",
      "source_type": "kb_answer",
      "content": "<与知识库答案逐字一致>",
      "citations": [
        { "knowledge_id": "...", "title": "访客预约会议室", "category": "faq", "score": 1.0 }
      ]
    }
  ]
}
```

**低于阈值、生成草稿待复核响应（节选）：**

```json
{
  "status": "pending_review",
  "messages": [
    { "role": "member", "source_type": "member_text" },
    { "role": "system", "source_type": "system_prompt", "content": "问题已转交管家团队，审核后回复你" }
  ]
}
```

金额问题响应（节选）：

```json
{
  "status": "handoff_required",
  "handoff": { "required": true, "options": [{ "type": "handoff", "label": "转人工" }] }
}
```

`after` 是上一页返回的 `next_cursor`（消息 `seq` 的字符串形式），非法游标返回 422。

`entry_context` 必须是 JSON 对象，序列化后不超过 2000 字符；非对象或超限返回 422。

## 6. 处理流程

1. 校验会话归属与限流；先记会员消息，再判定意图。
2. 命中金额关键词（费用、价格、多少钱、报价、合同、发票、收费、计费、账单、付款、押金、定金、租金、折扣、优惠、预算、成本）：写转人工系统提示，`stub.calls` 中不会出现 `generate_draft`。
3. 对每条已发布知识调用 `match_knowledge`：问题经 NFKC、casefold、去空白/标点后与知识 question **完全相等**时返回 `score=1.0, matched_by=exact`；否则计算真实字符 bigram Dice 相似度，不做封顶，`matched_by=similarity`。
4. 取 top1 命中；只要 `score >= BUTLER_KB_THRESHOLD`（默认 0.82）就写 `kb_answer`，exact 与 similarity 都走同一门槛。正文直接取命中知识 answer 原文，引用写入 `citations`，响应 meta 记录 `matched_by` 与实际分数。因此“问法不同但语义匹配且达到阈值”也能直答，答案仍来自已审核知识，不是模型生成。
5. 低于阈值（且未命中金额关键词）统一调用 `generate_draft`，草稿写为 `ai_draft`、`review_status=pending`、`visible_to_member=false`，另写系统提示；会员只能看到系统提示，GET 看不到草稿。没有额外的“低置信直接转人工”档。
6. 管家工作台调用复核函数：批准后 `visible_to_member=true`，同一事务写 `butler_events`，提交后发布 Redis 频道 `butler.events` 的 `butler.reply_ready`；编辑批准保留 `ai_draft.original_content`；拒绝不发布事件。
7. 所有出站消息统一经过联系方式脱敏（手机、座机、邮箱、微信、QQ），占位符为 `[联系方式已隐藏]`。

事件信封字段：`event_id`、`event_type`、`occurred_at`、`org_id`、`site_id`、`aggregate_type`、`aggregate_id`、`payload`。`payload` 含 `session_id`、`message_id`、`member_id`、`reviewer_id`、`review_mode`、`preview`。Redis 不可用时 outbox 行仍在，供补发任务重放。

## 7. 验收条款对应

| 条款 | 实现 | 验证 |
| --- | --- | --- |
| 命中阈值逐字直答并带来源 | exact 或 similarity `>=` 阈值均可直答；content 始终取命中知识 answer 原文；`citations` 记录 knowledge_id/title/category/score | `test_kb_hit_returns_verbatim_answer_with_citations`、`test_similarity_hit_above_threshold_returns_matched_answer`、`test_eval_set_all_30_questions_are_answered_verbatim`、`tests/offline/test_exact_match.py` |
| 未命中会员只见系统提示，GET 不返回 pending 草稿 | 低于阈值统一生成草稿；草稿 `visible_to_member=false`；系统提示 `visible_to_member=true` | `test_messages_kb.py::test_low_confidence_question_generates_pending_draft`、`test_review_flow.py::test_pending_draft_is_not_visible_and_system_prompt_is_returned` |
| 批准后草稿出现在 GET 且发事件 | `approve_draft` 置可见并写 outbox；`after_commit` 发布 | `test_review_flow.py::test_approve_makes_draft_visible_and_emits_event` |
| 金额关键词不生成、转人工 | `detect_money_keyword` 在检索和生成之前短路 | `test_money_handoff.py`（6 个关键词参数化 + 1 个低相似金额用例，断言 `stub.calls == []`、无草稿） |
| 同一会员 1 分钟内第 11 条 429 | Redis 固定窗口，键含 member 与窗口号；响应带 `Retry-After` | `test_rate_limit.py::test_eleventh_message_in_window_returns_429` |

更细的逐条证据见 `docs/acceptance.md`。

## 8. 测试与实测

测试分两层。`tests/offline/` 不连接任何外部服务，使用 fake repository 与内存 Redis 窗口；其余用例标记为 `db`，连接真实 PostgreSQL 16 与 Redis。缺少 `TEST_DATABASE_URL`/`TEST_REDIS_URL` 时 db 用例自动 skip，不会导致整套测试在 import 阶段失败。

**离线命令（无需任何外部服务）：**

```bash
python -m pytest -q -m "not db"
```

本机实测：`64 passed, 39 deselected, 1 warning in 1.16s`。

**全量命令（真实 PostgreSQL 16 + Redis）：**

```bash
export TEST_DATABASE_URL='postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler_test'
export TEST_REDIS_URL='redis://cache.internal:6379/15'
python -m pytest -q
```

本机实测（已有测试库升级后）：`103 passed, 1 warning in 84.72s`；另在空库首次执行迁移后全量：`103 passed, 1 warning in 84.81s`。

覆盖：归一化精确匹配与 30 条评测集、similarity 达阈值直答且答案取知识原文、低相似非金额问题生成草稿且会员不可见、金额关键词低相似仍短路、身份 UUID 与 active membership 校验（伪造 org、未知会员、disabled、非 UUID 均 403）、入口上下文 2000 字符上限与对象类型校验、会话创建/复用/越权、500 字边界、增量游标、复核批准/编辑/拒绝/队列、事件 outbox 与 Redis 频道、第 11 条限流、跨会员隔离、联系方式脱敏。完整记录见 `docs/test-log.md`。

## 9. 配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 示例占位 | PostgreSQL 16 连接串（psycopg 3） |
| `REDIS_URL` | 示例占位 | 限流与事件频道 |
| `BUTLER_KB_THRESHOLD` | `0.82` | 知识直答阈值（0–1） |
| `BUTLER_RATE_LIMIT_PER_MINUTE` | `10` | 每会员每分钟消息数 |
| `BUTLER_RATE_LIMIT_WINDOW_SECONDS` | `60` | 限流窗口 |
| `BUTLER_EVENT_CHANNEL` | `butler.events` | 事件 Redis 频道 |
| `BUTLER_SERVICE_PROVIDER` / `BUTLER_SERVICE_MODEL` | `stub-butler` | 草稿来源标签 |

密钥不落库、不进代码；`.env` 已被忽略。

## 10. 对接点

1. **AI 服务**：`app/services/butler_service.py::ButlerService` 固定两个方法 `search_knowledge` 与 `generate_draft`，输入含 org/site/session/query/context，输出 `KnowledgeHit` / `DraftResult`。当前 `StubButlerService` 用字符 bigram Dice + 关键词加权，完全离线；接入真实模型时实现同一协议并替换 `get_butler_service` 即可，API 层无需改动。
2. **知识库**：以 `butler_knowledge` 读模型为准，`status=published`、未软删、同 org 且同 site 或全局 site 的条目参与检索。知识发布工单负责同步本表。
3. **会员身份**：`get_identity` 是唯一身份入口；当前校验网关注入的三个 UUID 头，并查询 `butler_memberships` 的 active 行，防止改写 org/site 头横向越权。会员/空间工单负责同步该读模型；正式环境替换为微信登录会话解析后仍保留同一校验点。
4. **复核工作台**：调用 `app/domain/review.py` 的四个函数；工作台可使用 `list_pending_drafts(org_id, site_id, limit)` 拉队列。批准/编辑/拒绝均带 `reviewer_id`，状态冲突抛 `ReviewConflictError`，不存在抛 `DraftNotFoundError`。
5. **通知/订阅**：消费 Redis `butler.events` 的 `butler.reply_ready`；事件同时落 `butler_events`，消费者可用 `event_id` 去重，宕机后可按 outbox 补发。

## 11. 已知边界与风险

- 会员身份是桩，生产必须接入会员登录工单，否则请求头可伪造。
- 检索桩只用于离线验收；真实语义检索/生成由 AI 模块替换。阈值 0.82 是演示值，similarity 达阈值即直答，需按真实语义分布回归调参，避免把“字面相近但语义不同”的问题直答出去。
- 未命中统一生成草稿，低质量草稿由 L1 人工复核兜底；如果产品希望低置信直接转人工，需要在 `route_confidence` 之外另加策略，当前工单按二元口径实现。
- 单会员在单 org 下只保留一条 active 会话；如产品要求多会话，需要调整部分唯一索引与创建接口语义。
- Redis 故障时限流降级为单进程内存窗口，多实例部署下不精确；生产应保证 Redis 高可用。
- 事件发布是提交后 best-effort；Redis 不可用时 outbox 保留，但需要外部补发任务，本仓库不包含调度器。
- 复核工作台只提供领域函数，不含员工端 HTTP 接口与权限模型（由工作台/权限工单负责）。
- 金额语义用关键词短路，命中即转人工，不做金额计算；同义词扩充应维护 `app/keywords.py`。
- 联系脱敏是正则规则，可能误伤或漏检变形写法；如需更强保证应在网关层叠加检测。

## 12. 数据声明

`data/knowledge_qa_30.json` 中机构、空间、问答、联系方式全部为虚构测试数据，不包含真实客户信息。
