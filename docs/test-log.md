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
64 passed, 32 deselected, 1 warning in 1.67s
```

`tests/offline/` 全部走 fake repository 与 FakeRedis，不读取 `TEST_DATABASE_URL`/`TEST_REDIS_URL`。缺少服务时，32 个 `db` 用例由 `conftest.py` 自动 skip，不会在 import 阶段报错。

## 二、集成测试（真实 PostgreSQL 16 + Redis）

```bash
export TEST_DATABASE_URL='postgresql+psycopg://butler_user:change_me@database.internal:5432/member_butler_test'
export TEST_REDIS_URL='redis://cache.internal:6379/15'
python -m pytest -q
```

`conftest.py` 在会话开始时执行 `alembic upgrade head`；每个 `db` 用例前 TRUNCATE `butler_events, butler_messages, butler_sessions, butler_knowledge`，并对专用 Redis 库执行 `FLUSHDB`、清空桩调用日志，保证用例独立。

结果：

```text
96 passed, 1 warning in 120.63s (0:02:00)
```

唯一警告来自 Starlette TestClient 对 `anyio.abc.BlockingPortal` 的上游弃用提示，与被测代码无关。

## 三、本轮修复记录

- 首轮全量出现 6 个失败：复核用例创建草稿时未请求 `kb` fixture，知识投影为空，无法生成草稿。已在 `_create_pending` 与相关用例中显式请求 `kb`，修复后全绿。
- 新增 exact 快路径后，原复核用例的改写问句不再直答，按 0.86 similarity 进入草稿，符合新契约。
- 发布前复核：无环境变量执行离线命令通过；带真实 PG/Redis 执行全量命令通过。

## 四、测试清单

| 文件 | 用例数 | 关注点 |
| --- | --- | --- |
| `tests/offline/test_exact_match.py` | 34 | 30 条 question 全 exact、标点归一、改写 similarity、高 bigram 封顶 |
| `tests/offline/test_keywords.py` | 18 | 17 个金额关键词、非金额不误报 |
| `tests/offline/test_rate_limit.py` | 2 | FakeRedis 第 11 条 blocked、按会员隔离 |
| `tests/offline/test_review_state.py` | 4 | approve/edit/reject 幂等与非法流转 |
| `tests/offline/test_routing.py` | 4 | 三档边界、exact 门槛、similarity 不直答、低置信转人工 |
| `tests/offline/test_unread.py` | 2 | 未读数只计可见且未读的管家回复 |
| `tests/test_sessions.py` | 6 | 创建/复用/隔离/鉴权/越权/上下文大小 |
| `tests/test_messages_kb.py` | 9 | 直答逐字、阈值、未发布知识、低置信转人工、长度、游标、30 条评测 |
| `tests/test_review_flow.py` | 5 | 待复核不可见、批准事件、编辑、拒绝、队列 |
| `tests/test_money_handoff.py` | 6（1 个函数 × 6 组参数） | 金额关键词参数化 |
| `tests/test_rate_limit.py` | 3 | 第 11 条 429、跨会员隔离、默认配置 |
| `tests/test_contact_masking.py` | 3 | 正则脱敏、幂等、API 出站 |

合计 96 个用例（离线 64 + 集成 32）。

## 五、迁移复核

在空数据库执行 `alembic upgrade head` 成功，生成 4 张表、全部索引/约束与 `butler_messages.seq` 标识列；`alembic downgrade base` 可回滚。
