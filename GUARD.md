# 断联时的保证返听

原有接口和普通场响应沿用 README.md。本页约定启用保证返听的请求、听件和联动样例。所有业务请求仍使用 JSON POST。

## 开练与首录

| 接收端 | 路径 | 请求正文 | 200 结果 |
| --- | --- | --- | --- |
| 中心 | `/guard_start` | `session_id`、`seat`、`source`、`frame`、`lower`、`upper` | `status: confirmed` 及这六个原字段 |
| 中心 | `/guard_change` | `session_id`、`request_id`、`lower`、`upper` | `status: confirmed` 及这四个原字段 |
| 中心 | `/guard_sync` | `session_id` | 便携首录的 `sealed` 应答 |
| 便携台 | `/capture` | `session_id`、`source`、`frame`、`value` | 与原 `/send` 的 `sealed` 应答同形，`conclusion` 为 `{"kind":"sample","value":数值}` |

启用用于已开练的场次。目标帧须在固定谱内，`source` 须在 `seat` 的固定来源清单内，且这个源帧尚无正式结论。每场只选一组。启用同参重发以场次识别原请求，已确认后可领原确认，改参返回 409。收到便携台确实执行初始范围的证据后才返回启用成功。启用待核或已确认时，中心 `/send` 对这一源帧返回 409，其余源帧照常。

区间端点、帧号和样值使用 JSON 整数，闭区间允许两端相等。便携台对这一源帧执行当时生效的范围。越界返回 409，且不会成为首录。同一源帧成功录入后，同值复领原应答，改值返回 409。中心失联不影响便携台兑现已确认的取值权。`/guard_sync` 核回同一场、源、帧的首录，在场次仍开练时把它交给原正式送声链。无首录或暂时核不回时返回 202。反复同步不触发录制或领听。

## 领听与放宽

只在指定席按原前沿领指定帧时，可在缺便携实录的情形下提前交付。该席其余来源须已有正式结论。对中心能够确证的事实，凡仍能合法录得或已经封定但尚未回传的便携样值，按原规则相加并在末尾限幅后都须得到同一个值。满足时须交付。放宽结果待核时仍用这条规则，未决状态本身不会挂起一个已能确定结果的席位。事实不足时返回 202，可沿用原等待应答，无 `receipt_id`，也不推进席位前沿。其他席仍需等齐正式结论。

提前首领的 `/listen` 应答沿用原听件形状和来源顺序。将便携来源标为 `{"source":"B","kind":"range","lower":60,"upper":90}`，上下界是首次实交所凭的保证范围，须覆盖当时所有尚可能成立的样值。已同步的确切首录仍用原 `sample` 出处。补回实录或放宽后，按原身份复领的听件及收场复盘都保留首次实交值和出处。已齐未领仍不计入覆盖。普通收场冻结当时的实交，关闭后中心停止新启用、新放宽和首领，已有请求可核回原结局。便携台已取得的取值权可继续离线兑现，迟回首录不会改变已关闭场次的听件和复盘。

放宽须真包含当前生效闭区间，即不移除已允许的值且至少新允许一个值。成功次数以场为单位，最多一次。若便携台已先封首录，或者新允许的任何值会改变已交的保证听件，这次放宽返回 409。在中心尚未查到首录时，便携台已经封成的首录也算在先。待核时返回 202，按原号同参重发可续办或领原结局。已办成的放宽失答后重发仍是原结局。被拒的申请不占成功次数。`request_id` 是非空字符串，在本场绑定原参数，改参返回 409。HTTP 400、404 和 409 的 JSON 错误形状沿用原接口。

## 请求样例

用 `samples/rehearsal.json` 的 `score` 发布谱稿。将下列字段和返回的 `score_id` 一起提交给 `/listen_plan`，再对 `evening` 调用 `/open`。

```json
{"session_id":"evening","seating":{"X":"lead","B":"harmony","C":"pulse","Y":"pulse"},"sources":{"X":["B","C"],"B":[],"C":[],"Y":["B"]}}
```

向中心 `/send` 交 `{"session_id":"evening","source":"C","frame":10,"conclusion":{"kind":"sample","value":70}}`。向 `/guard_start` 交 `{"session_id":"evening","seat":"X","source":"B","frame":10,"lower":60,"upper":90}`。首领用 `/listen` 的 `{"session_id":"evening","seat":"X","frame":10}`。放宽用 `/guard_change` 的 `{"session_id":"evening","request_id":"w50","lower":50,"upper":90}`。便携首录样例为 `{"session_id":"evening","source":"B","frame":10,"value":50}`。同步向 `/guard_sync` 发送 `{"session_id":"evening"}`。

- 启用确认后断开两端交接。X 首领 127，来源 B 为 `[60,90]` 范围依据，Y 仍等 B。便携台可直接首录 60。复联同步后 Y 可领到 60，X 的听件照原样复领，收场复盘里的 X 也还是这件听件。
- 在尚未首录的另一场，X 先领 127，申请 `w50` 应被拒，便携台直接录 50 也被拒。另号申请放宽到 `[57,90]` 应成功，便携台可录恰好 57，X 的原件保持不变。若改为便携台先录 60、中心尚未收到，再申请 `[57,90]` 应被拒。
- 在未领未录的新场先办成 `w50`。在便携台确认生效后丢掉回包，并断链使中心暂时无法核回。此时中心重开后 X 请求首领应得到无收据的 202。便携台可以录 50，复联用 `w50` 同参续办可核回原放宽结果。同步后 X 首领 120，B 出处为正式样值 50。换参重发仍冲突。

## 启动与重跑

V1 的启动命令不带新选项时仍正常服务普通场。保证返听的便携台启动参数为 `python3 -B -m rehearsal.http_api --db portable.sqlite --port 0 --portable`。中心用 `python3 -B -m rehearsal.http_api --db center.sqlite --port 0 --portable-url URL`，`URL` 为便携台或测试转发器的环回地址。启动后 stdout 首行为实际环回地址。两进程只访问各自传入的数据库，中心配置的 URL 可在同库重开时重新指定。两端间用于核回状态和交接的 HTTP 路径可由实现选择。

`guard_lab.py` 提供 `running_api(database, *options)` 和 `relaying()`。把转发器的 `link.url` 交给中心，`link.route_to(portable)` 接通，`link.route_to(None)` 切断。测试可以用 `link.arm('before', predicate)` 暂停一次匹配请求，或用 `link.arm('after', predicate, lose=True)` 让上游处理完成后丢失一次回包。筛选函数接收 `(method, path, request_bytes, reply)`，回复在转发后为 `(status, content_type, response_bytes)`，转发前为 `None`。`gate.wait()` 返回命中的交换，检查后用 `gate.resume()` 释放，清理时也应释放。换掉进程后可重新连接同一转发地址。直接 `python3 -B guard_lab.py` 用原发布和查稿请求自检转发、独立库、失答和重开。

扩展原运行清单的核验和演示入口，使其能重跑上述实际 HTTP 业务。核验继续执行原完整回归，断言不成立时退出非零。演示显示断联首领及重连后查询到的真实听件和复盘。