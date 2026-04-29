# AMA-Bench OpenClaw Test Results Summary

整理时间：2026-04-28

## 测试范围

- 数据集：`open_end_qa_set.head1.jsonl`
- 样本量：1 个 episode，12 个问题
- 任务/领域：`babaisai` / `Game`
- 被测方法：
  - `openclaw_native`
  - `openclaw_lossless_claw`
  - `openclaw_openviking`
- 裁判：`volcengine / kimi-k2.5`

## 原始结果文件

| 方法 | Answer 文件 | Evaluation 文件 |
| --- | --- | --- |
| openclaw_native | `results_smoke_official/answers_kimi-k2.5_openend_openclaw_native_20260416_212315.jsonl` | `results_smoke_official/evaluation_openclaw_native_head1.json` |
| openclaw_lossless_claw | `results_smoke_official/answers_kimi-k2.5_openend_openclaw_lossless_claw_20260417_144758.jsonl` | `results_smoke_official/evaluation_openclaw_lossless_claw_head1.json` |
| openclaw_openviking | `results_smoke_official/answers_kimi-k2.5_openend_openclaw_openviking_20260419_235620.jsonl` | `results_smoke_official/evaluation_openclaw_openviking_head1.json` |

## 总体结果

| 方法 | 题数 | 正确数 | Accuracy / Avg Score | Method Tokens | Judge Tokens | 空答案数 | 空 Judge Response 数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| openclaw_native | 12 | 5 | 41.7% | 165,843 | 27,987 | 0 | 2 |
| openclaw_lossless_claw | 12 | 0 | 0.0% | 169,709 | 4,410 | 1 | 12 |
| openclaw_openviking | 12 | 0 | 0.0% | 17,248 | 4,414 | 1 | 12 |

## 按题型结果

| 方法 | A 类 | B 类 | C 类 | D 类 |
| --- | ---: | ---: | ---: | ---: |
| openclaw_native | 1/4, 25.0% | 0/3, 0.0% | 2/3, 66.7% | 2/2, 100.0% |
| openclaw_lossless_claw | 0/4, 0.0% | 0/3, 0.0% | 0/3, 0.0% | 0/2, 0.0% |
| openclaw_openviking | 0/4, 0.0% | 0/3, 0.0% | 0/3, 0.0% | 0/2, 0.0% |

## Native 逐题表现

| QA Index | 类型 | 分数 | Judge | 简要主题 |
| ---: | --- | ---: | --- | --- |
| 0 | A | 0 | 空 | Step 7/8 下上抵消、状态回退 |
| 1 | A | 1 | yes | Step 47 若向右，DOOR 相对位置变远 |
| 2 | A | 0 | no | Step 42 与 ball 共格及后续战略意义 |
| 3 | B | 0 | 空 | Step 23 down 打破水平循环 |
| 4 | B | 0 | no | Step 8 应改走 left 以靠近规则块 |
| 5 | C | 1 | yes | action right 实际左移，揭示水平控制反转 |
| 6 | C | 1 | yes | Step 7-10 上下震荡、零进展 |
| 7 | C | 0 | no | Step 39-42 绕过不可推动 ball |
| 8 | D | 1 | yes | Step 23 down 是关键进展动作 |
| 9 | D | 1 | yes | 震荡期间没有交互规则文字块 |
| 10 | A | 0 | no | Step 24 down 相比此前左右移动的重要性 |
| 11 | B | 0 | no | Step 23 left 导致 ball 出现 |

## 生成耗时

从 `run_logs` 看：

- `openclaw_lossless_claw` 生成 1 个 episode / 12 题约 2:52:01。
- `openclaw_openviking` 生成 1 个 episode / 12 题约 1:38:41。
- `openclaw_native` 当前目录未看到对应 generate 日志，只看到 answer/evaluation 文件。

## 关键观察

1. 当前可直接采信的最高分是 `openclaw_native`：5/12，41.7%。
2. `openclaw_native` 在 C/D 类问题上明显更好：C 类 66.7%，D 类 100%。A/B 类较弱，尤其 B 类全错。
3. `lossless_claw` 和 `openviking` 的 0 分需要谨慎解释：两者所有题的 `judge_response` 都为空，且每题 judge completion 都固定为 32 tokens，像是裁判输出解析或评测流程异常，而不一定代表答案全部无效。
4. `lossless_claw` 和 `openviking` 中有若干预测答案肉眼看起来接近 golden answer，但仍被记为 0，建议先修复/复查 judge 解析，再做最终结论。
5. `openviking` 的 method token 数显著低于另两组，说明它可能没有执行 build/retrieve 阶段或记录方式不同；这也需要和 runtime 配置一起核对。

## 建议结论

本轮 head1 smoke test 下，`openclaw_native` 是唯一得到有效正分的配置，准确率 41.7%。但 `lossless_claw` 与 `openviking` 的评测结果疑似受 judge response 为空影响，建议不要直接用 0% 作为最终模型能力结论；应先复跑 evaluation 或检查 judge 输出解析逻辑。

