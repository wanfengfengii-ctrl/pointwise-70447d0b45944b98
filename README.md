# 榆桥合奏返听

榆桥社区文化站的合奏教师用固定谱稿安排分席，演奏员送出带原帧号的整数样值或正式静音。每席按自己的清单领听。教师收场后按席复核实际听件、原出处和未交范围。

## 运行

需要 Python 3.11 标准库。在项目根目录运行以下命令。服务只监听 `127.0.0.1`，数据库路径由调用者选择，启动时不会灌入样例。使用原数据库路径重启即可复领原听件和复盘。

```sh
python3 -B -m rehearsal.http_api --db /tmp/yuqiao-rehearsal.sqlite --port 8765
```

正常回归运行 `python3 -B check_project.py`。平台在导出工程时提供这个标准入口，完整测试位于 `tests` 包。`python3 -B demo.py` 使用自己的临时数据库和空闲本机端口，显式提交 `samples/rehearsal.json` 中的输入。演示的业务断言失败以 1 退出，启动、传输或样例读取失败以 2 退出。

## HTTP API

所有操作使用 `POST` 和 `Content-Type: application/json`。正文为 JSON 对象。

| 路径 | 请求字段 | 成功结果 |
| --- | --- | --- |
| `/publish` | `parts` 为 `[{"id":"lead","name":"主奏"}]` 一类的声部名册，`first_frame`、`last_frame` 为闭区间端点 | `score_id`、原声部顺序及帧区间 |
| `/listen_plan` | `session_id`、`score_id`、`seating`（席位到声部标识）、`sources`（席位到来源席数组） | 准备态配置、帧区间和 `soundcheck` |
| `/open` | `session_id` | 排练态、固定稿和固定配置 |
| `/send` | `session_id`、`source`、`frame`、`conclusion`，后者为 `{"kind":"sample","value":80}` 或 `{"kind":"silence"}` | 带原身份与结论的 `sealed` 应答 |
| `/listen` | `session_id`、`seat`、`frame` | `delivered` 应答，含原帧、`value`、带类型的 `sources` 和 `receipt_id` |
| `/finish` | `session_id` | `closed` 应答及 `closeout_id` |
| `/report` | `closeout_id`，可选 `seat` | 固定稿帧区间，以及 `seats` 中每个被选席的实际 `deliveries` 和 `coverage` |

首帧校听按席位标识排序使用整数 1、2、3 等临时贡献。每席只能听本场其他席位。同一来源重复列出时按首次位置保留一项。空清单可按帧领零。业务混音先精确求和，再截到闭区间 `[-128,127]`。静音在出处中保留 `kind`，正式零样值保留 `kind` 和 `value: 0`。

新领取只能延伸本席实际交付的连续前缀。HTTP 202 带 `status: waiting` 和首个未交 `frame`。`reason: missing_sources` 带 `missing` 来源清单，`reason: earlier_frame` 表示须先请求返回的帧。两种待齐都没有收据。复领命中原件时返回相同的值、出处和收据。收场后停止新送声与新领取，旧件继续可领。

HTTP 400 表示输入无效，404 表示操作、稿号、场次、席位或收场号不存在，409 表示阶段或正式结论冲突。没有已校听方案而尝试开练，或未开练而尝试收场，返回 409。错误应答包括 `status`、`error` 和 `message`。数据库写事务决定并发操作的先后，复盘只含关闭前实际提交的交付。

`coverage` 的 `delivered_count` 统计实际交付，`delivered_through` 是已交连续前缀的末帧（无前缀时为 `null`），`remaining` 是尚未交付的闭区间数组。已送或已齐但没有实际领取的帧仍属于未交范围。

## 保证返听补充

`GUARD.md` 描述的部分接入后：中心以 `/guard_start`、`/guard_change`、`/guard_sync` 管保证，便携台以 `/capture` 离线首录；两端之间另用 `/guard_range`（中心下发生效范围）和 `/guard_state`（中心读取便携台已封首录与范围）交接，均由实现选择，不属于固定业务接口。`python3 -B guard_lab.py --business` 可单独重跑两进程的真实业务；`check_project.py` 先跑完整回归再跑这部分。
