# 签收核对回执（sign-off receipt）

节目协调员继续使用原有 `POST /api/ask-recording`（以及 CLI `ask-recording`、
批量 `/api/ask-recording/batch`）为乐手查询录音返还约定。查询链路仍是
词典改写 → 多路检索（词项似然 + 字符召回 + 场次域）→ 业务裁决；本模块在
裁决之后增加**预算化签收核对**，产出可对账的签收回执。

实现：`src/ensemblecopy/copy_advice/signoff.py`
（兼容导入路径 `ensemblecopy.signoff`、`ensemblecopy.signing`、
`ensemblecopy.signing.service`）。回归测试：`tests/test_signoff_rules.py`。

## 核对预算

每个候选进入签收核对消耗 1 个预算单位。预算可在请求中给出，按优先级读取：

- 顶层字段：`check_budget`（规范名），以及 `verification_budget`、
  `verify_budget`、`signoff_budget`、`review_budget`、`max_checks`、
  `check_limit` 等别名；
- `facts` 内的同名键；任何名称含 `budget` 或以 `_quota` 结尾的整数控制也会
  被接受（仍受 `1..4102444800` 整数校验）。

未提供时默认 `max(16, limit*4)`，与检索秩融合的每路截断预算一致，保证
既有台账与小样例不会被意外截断。

## 扫描与补位规则

1. 候选按融合秩（`1/(28+rank)` 秩融合后的顺序）逐个核对，字符路径命中的
   条款与词项路径命中的条款同为队列成员；`retrieval.hits[*].routes` 保留
   命中路径。
2. 强匹配条款若因签收权限不符（乐手声部不在 `roster`、保管人不符、场次代号
   `edition_tag` 不符、取带 `take` 不符、`internal` 模式、未到发布时刻或
   半开时间窗）被拒，扫描不停止；预算有余量时继续核对后排候选，可签条款
   补入交付槽位，并在台账中标记 `backfilled`。
3. 扫描在队列耗尽、交付槽位（请求 `limit`）已满或预算耗尽时停止。
4. 字符召回新增场次代号字符二元组匹配：`fields.edition_tag` 不进入词项
   倒排，词项路漏掉 `concert-3` 这类代号时，字符路仍可命中并进入签收核对。

## 回执状态

响应新增 `signoff`（以及同义镜像 `signing`）块：

| `signoff.status` | 中文标签 | 含义 |
|---|---|---|
| `signed` | 可签收 | 至少找到一条可签条款，`rows` 即补位/交付结果 |
| `pending_verification` | 待核 | 预算耗尽且仍有候选被截断（`truncated=true`、`remaining>0`），未找到可签条款 |
| `no_signable` | 无可签收条款 | 队列已全部核对且无一条可签（确定性空结果） |
| `no_candidates` | 无候选 | 没有任何检索证据（等同既有 `insufficient_evidence`） |

顶层 `status` 在待核情形取 `pending_verification`，其余保持
`matched` / `insufficient_evidence`；同时提供 `signoff_status`、
`receipt_state`（UPPER 结果码）与 `outcome_label`（中文标签）镜像。
待核回执与普通回执一样写入 `served_requests`，`GET /api/state` 的
`traffic.outcomes` 会计入 `pending_verification`。

台账字段：`budget`、`checked`、`remaining`、`budget_exhausted`、
`truncated`、`stop_reason`（`queue_exhausted` / `budget_exhausted` /
`slots_filled`）、`signable_keys`、`delivered_keys`、`backfilled`、
`verdicts[]`（含 `rank`、`key`、`revision`、`routes`、`score`、
`signable`、精确拒绝原因 `reason`、业务裁决原因 `policy_reason`、
`citation_count`、`backfilled`）。

既有不变量保持不变：`metrics.considered == eligible + withheld`；
`versions` 仍只有 `terms/index/policy/receipt` 四个版号；48 个既有测试
与新增 11 个签收规则测试全部通过。
