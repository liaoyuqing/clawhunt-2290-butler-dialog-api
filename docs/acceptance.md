# 验收条款与测试证据

对应工单 2290（S3-MINI-079）。所有测试均连接真实 PostgreSQL 16 与 Redis，测试库与 Redis 逻辑库专用于本套件。

## AC1 命中已审核知识时逐字直答并带来源

- 阈值 `BUTLER_KB_THRESHOLD` 默认 0.82；`search_knowledge` 只查 `published`、未软删、同 org 且同 site/全局的条目。
- 命中后 `content = KnowledgeHit.content`（知识 answer 原文），`source_type=kb_answer`，`visible_to_member=true`。
- `citations[0]` 含 `knowledge_id`、`title`、`category`、`score`。
- 证据：
  - `tests/test_messages_kb.py::test_kb_hit_returns_verbatim_answer_with_citations` — 断言正文与数据集 `answer` 完全相等、引用字段完整、`score >= 0.82`、无草稿。
  - `tests/test_messages_kb.py::test_eval_set_all_30_questions_are_answered_verbatim` — 30 条虚构问答逐条新建会员会话发送，均返回 `kb_answered` 且正文逐字相等。
  - `tests/test_messages_kb.py::test_kb_hit_does_not_call_generation` — 命中时桩调用日志只有 `search_knowledge`，没有 `generate_draft`。
  - `tests/test_messages_kb.py::test_unpublished_knowledge_is_not_used` — 将某条知识置为 `draft` 后，该条不再作为引用来源返回。

## AC2 未命中时会员只看到系统提示，GET 不返回待复核草稿

- 草稿落库为 `source_type=ai_draft`、`review_status=pending`、`visible_to_member=false`。
- 同事务写系统提示 `问题已转交管家团队，审核后回复你`，该条可见。
- GET 消息只筛 `visible_to_member=true`，因此 pending 草稿不可见；未读数为 0。
- 证据：`tests/test_review_flow.py::test_pending_draft_is_not_visible_and_system_prompt_is_returned` — 断言 GET 仅有 `member_text` + `system_prompt`、正文精确匹配系统提示、草稿正文不出现在响应中、`/unread == 0`。

## AC3 批准后草稿出现在 GET 且发出 butler.reply_ready

- `approve_draft` 在行锁内校验状态，置 `visible_to_member=true`、`review_status=approved`，写 `butler_events`（`(event_type, aggregate_id)` 唯一）。
- 事务提交后 `after_commit` 钩子向 Redis 频道 `butler.events` 发布 `butler.reply_ready`，信封含 `event_id` 与 payload。
- 证据：`tests/test_review_flow.py::test_approve_makes_draft_visible_and_emits_event` — 先订阅 Redis，再批准，断言 outbox 行、频道消息、GET 出现 `ai_draft`、`/unread` 1→0；重复批准事件数仍为 1。
- 编辑批准：`test_edit_and_approve_replaces_content_and_masks_contacts` — 正文被替换、`ai_draft.original_content` 保留原文、事件 `review_mode=edit_and_approve`、出站联系方式被脱敏。
- 拒绝：`test_reject_keeps_draft_hidden_and_emits_no_event` — 草稿保持不可见、无 outbox 事件、已拒绝不能再批准。
- 队列：`test_review_queue_lists_only_pending_drafts` — 批准一条后队列从 2 变 1。

## AC4 金额关键词不调用生成、返回转人工

- `detect_money_keyword` 在知识检索与生成之前短路，命中即写转人工系统提示并返回 `handoff_required`。
- 关键词：费用、价格、多少钱、报价、合同、发票、收费、计费、账单、付款、押金、定金、租金、折扣、优惠、预算、成本。
- 证据：`tests/test_money_handoff.py::test_money_question_is_handed_off_without_generation`（6 个问题参数化）— 断言 `handoff.required=true`、`options=[{type:handoff,label:转人工}]`、系统提示含“转人工”、`get_stub_service().calls == []`、数据库无 `ai_draft`。

## AC5 同一会员 1 分钟内第 11 条返回 429

- Redis 固定窗口，键 `butler:rl:{member_id}:{window}`，窗口 60 秒，阈值 10。
- 响应头 `X-RateLimit-Limit`、`X-RateLimit-Remaining`；超限 429 带 `Retry-After`。
- 证据：`tests/test_rate_limit.py::test_eleventh_message_in_window_returns_429` — 冻结窗口时间，前 10 条均 201 且剩余量递减，第 11 条 429；`test_rate_limit_is_per_member` 断言另一会员不受影响；默认值断言为 10/60 秒。

## 附加校验

- 会话：`tests/test_sessions.py` 覆盖新建 201、复用 200、不同会员隔离、缺身份 401、越权 404、入口上下文 4096 字节上限 422。
- 消息长度：空、全空白、501 字 422；500 字 201（`test_message_length_validation`）。
- 增量：`test_incremental_after_cursor` 与 `test_invalid_after_cursor_is_rejected`。
- 脱敏：`tests/test_contact_masking.py` 覆盖手机、邮箱、微信、座机、QQ 与幂等性，以及 API 出站替换。
