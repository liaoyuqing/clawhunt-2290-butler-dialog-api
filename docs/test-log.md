# 测试实测日志

- 日期：2026-12-07（Asia/Shanghai）
- 解释器：Python 3.11.9
- 数据库：PostgreSQL 16.16，本工单独立数据库
- 缓存：Redis 3.0.504，测试使用独立逻辑库
- 依赖：FastAPI 0.115.6、SQLAlchemy 2.0.36、Alembic 1.14.0、psycopg 3.2.3、redis-py 6.4.0、pytest 8.4.2、httpx 0.28.1

## 执行命令

```bash
export TEST_DATABASE_URL='postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler_test'
export TEST_REDIS_URL='redis://cache.internal:6379/15'
python -m pytest -q --durations=5
```

`conftest.py` 在会话开始时执行 `alembic upgrade head`；每个用例前 TRUNCATE `butler_events, butler_messages, butler_sessions, butler_knowledge`，并对专用 Redis 库执行 `FLUSHDB`、清空桩调用日志，保证用例独立。

## 结果

```text
...............................                                          [100%]
31 passed, 1 warning in 107.39s (0:01:47)
```

唯一警告来自 Starlette TestClient 对 `anyio.abc.BlockingPortal` 的上游弃用提示，与被测代码无关。

最慢用例：

```text
29.78s call  tests/test_messages_kb.py::test_eval_set_all_30_questions_are_answered_verbatim
4.09s call   tests/test_review_flow.py::test_approve_makes_draft_visible_and_emits_event
4.05s setup  tests/test_messages_kb.py::test_eval_set_all_30_questions_are_answered_verbatim
3.98s setup  tests/test_messages_kb.py::test_unpublished_knowledge_is_not_used
3.88s setup  tests/test_messages_kb.py::test_incremental_after_cursor
```

## 测试清单

| 文件 | 用例数 | 关注点 |
| --- | --- | --- |
| `tests/test_sessions.py` | 6 | 创建/复用/隔离/鉴权/越权/上下文大小 |
| `tests/test_messages_kb.py` | 8 | 直答逐字、阈值、未发布知识、长度、游标、30 条评测 |
| `tests/test_review_flow.py` | 5 | 待复核不可见、批准事件、编辑、拒绝、队列 |
| `tests/test_money_handoff.py` | 6（1 个函数 × 6 组参数） | 金额关键词参数化 |
| `tests/test_rate_limit.py` | 3 | 第 11 条 429、跨会员隔离、默认配置 |
| `tests/test_contact_masking.py` | 3 | 正则脱敏、幂等、API 出站 |

合计 31 个用例。

## 迁移复核

在空数据库执行 `alembic upgrade head` 成功，生成 4 张表、全部索引/约束与 `butler_messages.seq` 标识列；`alembic downgrade base` 可回滚。
