# 课程目录「为你推荐」排序规则与个性化开关

会员空间平台学院模块的一个后端工单：把课程目录的 `sort=recommended` 做成一组可解释的规则打分，并在会员关闭个性化推荐或未认证时退化为纯运营排序，且完全不读取任何画像标签。

打分是纯规则算术，不引入任何模型、不加载权重文件、不依赖外部推理服务。全部输入来自本库四张表。

## 一、技术栈与运行环境

| 项 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.11.9 | 类型标注使用 `X | None` 写法，需 3.10+ |
| FastAPI | 0.115.6 | 只做 HTTP 路由与依赖注入 |
| SQLAlchemy | 2.0.36 | 2.0 风格 `Mapped` 声明 |
| Alembic | 1.14.0 | 迁移脚本在 `migrations/` |
| PostgreSQL | 16.4 | 真实库跑通全部用例；未使用 SQLite |
| psycopg | 3.2.3 | DSN 必须带 `+psycopg` 驱动名 |
| pytest | 8.3.4 | 53 条用例 |

## 二、安装与启动

依赖全部来自 `requirements.txt`，无私有源。

```
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements.txt
```

预期输出：`Successfully installed` 若干包，最后一行以 `fastapi-0.115.6 SQLAlchemy-2.0.36` 之类结尾。

### 配置

配置只从环境变量读，不落盘、不进代码：

| 变量 | 默认 | 含义 |
| --- | --- | --- |
| `ACADEMY_DATABASE_URL` | 见 `app/config.py` 里的本地演示值 | 业务库连接串，必须带 `+psycopg` |
| `ACADEMY_RECOMMEND_WINDOW_DAYS` | `14` | 近期开课窗口天数 |
| `ACADEMY_PAGE_SIZE` | `20` | 目录默认页大小 |
| `ACADEMY_PAGE_SIZE_MAX` | `100` | 单页上限，超过按上限截断 |

### 建库与迁移

```
createdb clawhunt1923
alembic upgrade head
```

预期输出：`INFO  [alembic.runtime.migration] Running upgrade  -> 0001_init, initial tables`，随后 `\dt` 应看到 `acad_member`、`acad_course`、`crm_tag_link`、`acad_enrollment` 四张业务表加 `alembic_version`。

### 起服务

```
uvicorn app.api:app --port 8000
```

预期输出一行 `Uvicorn running` 与一行 `Application startup complete.`。

## 三、测试

用例连真实 PostgreSQL，不为迁就 sqlite 语义改断言。

```
createdb clawhunt1923_test
set ACADEMY_TEST_DATABASE_URL=postgresql+psycopg://USER@HOST:PORT/clawhunt1923_test
pytest -q
```

实测输出（本机 PostgreSQL 16.4）：

```
53 passed in 2.74s
```

退出码 0。用例分布：

| 文件 | 条数 | 覆盖 |
| --- | --- | --- |
| `tests/test_score_rules.py` | 21 | 五条规则逐条、上限、边界、确定性、异常分支 |
| `tests/test_degraded.py` | 10 | AC1：关闭个性化/未认证不查标签、也不读报名表、退化排序、计数器自证 |
| `tests/test_completed_last.py` | 6 | AC2：已完成置底、高权重反例、两门并列、registered 不算完成 |
| `tests/test_handcalc.py` | 5 | AC3：手算总分、顺序、逐条明细、明细求和自洽 |
| `tests/test_api.py` | 9 | 接口各分支，newest/hot 未被改坏 |
| `tests/test_reverse_control.py` | 2 | 反向对照：孪生错误实现下 AC1 / AC2 确实变红 |

## 四、规则说明

规则表、两条排序路径与一份可以逐格核对的手算样例见 `docs/handcalc.md`。摘要：

| 规则 | 分值 | 上限/边界 |
| --- | --- | --- |
| 同维度标签重合 | 每个 +10 | 同一维度最多 3 个，按标签 id 升序截断 |
| 课程类别是未学过的类别 | +5 | 已学过的类别不加 |
| 会员已完成同一课程 | −100 | 已学完的课另由排序分区强制置底 |
| 距开课日在窗口内 | +8 | `0 <= 天数 <= 14` |
| 课程 `sort_weight` | 原值 | 可为 0 |

### 为什么不只靠 −100 置底

`sort_weight` 由运营手工填写，实际可以到 100 以上。若仅靠分数，「−100 + 120」仍为正数，已学完的课会排到前面，验收标准第 2 条不成立。所以排序键是 `(completed, −total, course_id)`：先按是否学完分组，组内再比分数。`tests/test_completed_last.py::test_completed_last_when_weight_exceeds_penalty` 就是这个反例的回归用例。

### 为什么关闭个性化时标签调用次数是 0

标签是在打分函数内部按需查询的，不存在「先预加载会员标签再进函数」这种写法。退化分支只读会员隐私开关与认证态就返回，既不构造标签仓库，也不调用任何标签查询。

更进一步，退化分支连报名表（`acad_enrollment`）都不读：关闭个性化的会员只需要 `sort_weight` 与开课日，已学课程属于画像数据。编排层先判断开关，未开启就直接跳过 `completed_courses()`，所以会员上下文里的已完成课程与已学类别都是空集合。`docs/checks/ac1-no-profile.log` 用计数仓库与哨兵仓库两条证据同时证明标签调用 0 次、报名表读取 0 次。

### 反向对照：把防线拆了会怎样

`tests/twin_impl.py` 里放两个刻意做坏的孪生实现，只被测试引用、不进生产路径。`LoopholeService` 在分支判断之前就调用 `tags_for_member()`，会员关了个性化照样查一次标签——`test_preloading_tags_breaks_ac1` 断言它的 `tag_calls >= 1`，而正确实现的读数是 0。`ScoreOnlyRanker` 只按总分降序、不给已完成分区——`test_score_only_ranking_breaks_ac2` 造一门权重 120 的已完成课程，断言它在坏排序下回到第一位。两条用例断言的是「坏实现确实坏了」，正向用例的通过因此才有意义。

## 五、接口

`GET /api/academy/courses`

| 参数 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `member_id` | 是 | — | 当前会员 UUID |
| `sort` | 否 | `recommended` | 只接受 `recommended` / `newest` / `hot` |
| `category_code` | 否 | — | 类别过滤 |
| `page` | 否 | `1` | 从 1 开始 |
| `page_size` | 否 | `20` | 受 `ACADEMY_PAGE_SIZE_MAX` 限制 |

`recommended` 的响应带 `branch`（`personalized` 或 `degraded`）、`tag_calls` 与 `enrollment_reads`，`items[]` 每行带 `total`、`completed` 与 `hits[]`（`rule` / `delta` / `detail`），可直接进排查日志。

接口对状态变化是稳的：`recommend_score()` 里那道「关闭个性化不得打分」的断言只是编排层的内部不变量，正常路径永远不会触发；即便会员在读上下文之后又把开关关掉，路由也会捕获该异常并退化为纯运营排序，返回 200 与 `branch=degraded`，不会冒出 500。

`newest` 与 `hot` 保持原有行为：`newest` 按开课日倒序，`hot` 按 `sort_weight` 倒序。`tests/test_api.py` 里各有一条用例锁住它们。

## 六、证据文件

| 文件 | 内容 |
| --- | --- |
| `docs/checks/ac1-no-profile.log` | 关闭个性化时标签调用 0 次，对照组 3 次 |
| `docs/checks/ac2-completed-last.log` | 已完成课程下标等于末位下标，明细含 −100 |
| `docs/checks/ac3-handcalc.log` | 三门课总分 43 / 23 / −87，顺序 A,B,C |
| `docs/handcalc.md` | 规则表与逐格手算过程 |

重新生成：

```
set ACADEMY_DEMO_DATABASE_URL=postgresql+psycopg://USER@HOST:PORT/clawhunt1923_test
python scripts/make_evidence.py
```

## 七、目录结构

```
app/config.py       环境变量与默认值
app/db.py           引擎与会话工厂
app/models.py       四张业务表，统一审计列与软删除
app/recommend.py    recommend_score() 与五条规则、两条排序
app/repository.py   标签/课程仓库协议与 SQLAlchemy 实现、计数包装
app/service.py      编排：决定分支、组装明细、写日志
app/api.py          课程目录接口
migrations/         Alembic 初始迁移
tests/              53 条用例
docs/               规则手算与机器可读证据
scripts/            证据生成脚本
```

## 八、对接点（接口桩）

| 依赖工单 | 本单如何对接 |
| --- | --- |
| S2-CRM（CRM 核心对象） | 直接读 `crm_tag_link`，只取 `review_status` 为已确认的行；CRM 侧写入不在本单范围内 |
| S2-TAX（字典与标签中心） | 标签维度取四个固定枚举值，未接入字典服务的标签树接口 |
| S3-MINI（会员小程序 v1） | 本单只提供 HTTP 接口，小程序侧调用不在本单范围内 |

## 九、数据说明

仓库内所有会员名、课程名、标签 id 均为虚构数据，不含任何真实个人信息或企业信息；交付物中不出现委托方名称。