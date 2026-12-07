# 测试实测日志

- 日期：2026-12-07（Asia/Shanghai）
- 解释器：Python 3.11.9
- 数据库：PostgreSQL 16.16，本工单独立测试数据库
- 缓存：Redis 3.0.504，测试使用独立逻辑库
- 依赖：FastAPI 0.115.6、SQLAlchemy 2.0.36、Alembic 1.14.0、psycopg 3.2.3、redis-py 6.4.0、pytest 8.4.2、httpx 0.28.1

## 一、离线测试（不依赖任何外部服务）

```bash
python -m pytest -q -m "not db"
```

结果：

```text
64 passed, 37 deselected, 1 warning in 1.39s
```

`tests/offline/` 全部走 fake repository 与 FakeRedis，不读取 `TEST_DATABASE_URL`/`TEST_REDIS_URL`。缺少服务时，37 个 `db` 用例由 `conftest.py` 自动 skip，不会在 import 阶段报错。

## 二、集成测试（真实 PostgreSQL 16 + Redis）

```bash
export TEST_DATABASE_URL='postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler_test'
export TEST_REDIS_URL='redis://cache.internal:6379/15'
python -m pytest -q
```

`conftest.py` 在会话开始时执行 `alembic upgrade head`；每个 `db` 用例前 TRUNCATE `butler_events, butler_messages, butler_sessions, butler_knowledge, butler_memberships`，并对专用 Redis 库执行 `FLUSHDB`、清空桩调用日志，保证用例独立。

已有测试库升级到最新迁移后：

```text
101 passed, 1 warning in 102.67s (0:01:42)
```

另建空数据库，从零执行迁移后跑同一套全量：

```text
101 passed, 1 warning in 109.75s (0:01:49)
```

唯一警告来自 Starlette TestClient 对 `anyio.abc.BlockingPortal` 的上游弃用提示，与被测代码无关。

## 三、本轮修复记录

- 撤销 similarity 的 0.89 封顶：非 exact 命中返回真实 bigram 分数；路由改为 `score >= 阈值` 即直答，只有低于阈值才进入草稿/转人工。
- 新增 `butler_memberships` 身份读模型与迁移；`get_identity` 校验三个 UUID 头并查询 active membership，伪造 org、未知会员、disabled、非 UUID 均拒绝。
- 新增 5 个集成用例：similarity 达阈值直答（断言答案取知识原文、未调用生成）+ 4 个身份/membership 拒绝用例。
- 复核用例在阈值 0.9 下运行，0.86 的改写问法稳定落草稿；测试内用 `monkeypatch` 恢复默认配置。
- 首轮离线失败 1 个：`test_below_threshold_uses_draft_and_handoff_bands` 把 `0.59` 配 `threshold=0.5`，按新规则应直答，是测试预期写错；改为 `0.65 + threshold=0.7 -> ai_draft`、`0.49 + threshold=0.5 -> handoff` 后全绿。
- 发布前复核：无环境变量执行离线命令通过；带真实 PG/Redis 执行全量通过；空库首次迁移后全量通过。

## 四、测试清单

| 文件 | 用例数 | 关注点 |
| --- | --- | --- |
| `tests/offline/test_exact_match.py` | 34 | 30 条 question 全 exact、标点归一、改写 similarity、高 bigram 保留真实分数 |
| `tests/offline/test_keywords.py` | 18 | 17 个金额关键词、非金额不误报 |
| `tests/offline/test_rate_limit.py` | 2 | FakeRedis 第 11 条 blocked、按会员隔离 |
| `tests/offline/test_review_state.py` | 4 | approve/edit/reject 幂等与非法流转 |
| `tests/offline/test_routing.py` | 4 | 阈值直答边界、similarity 可达阈值、低置信转人工、高阈值降级 |
| `tests/offline/test_unread.py` | 2 | 未读数只计可见且未读的管家回复 |
| `tests/test_sessions.py` | 10 | 创建/复用/隔离/401/伪造 org/未知会员/disabled/非 UUID/越权/上下文大小 |
| `tests/test_messages_kb.py` | 10 | exact 与 similarity 直答逐字、阈值、未发布知识、低置信转人工、长度、游标、30 条评测 |
| `tests/test_review_flow.py` | 5 | 待复核不可见、批准事件、编辑、拒绝、队列 |
| `tests/test_money_handoff.py` | 6（1 个函数 × 6 组参数） | 金额关键词参数化 |
| `tests/test_rate_limit.py` | 3 | 第 11 条 429、跨会员隔离、默认配置 |
| `tests/test_contact_masking.py` | 3 | 正则脱敏、幂等、API 出站 |

合计 101 个用例（离线 64 + 集成 37）。

## 五、迁移复核

在空数据库执行 `alembic upgrade head` 成功，生成 5 张表（`butler_sessions`、`butler_messages`、`butler_events`、`butler_knowledge`、`butler_memberships`）、全部索引/约束与 `butler_messages.seq` 标识列；`alembic downgrade base` 可回滚。已有测试库从上一版 head 升级到 `3f9c1b7a2d41` 亦通过。
