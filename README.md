# AMA-Bench For OpenClaw

This directory is a clean, independent AMA-Bench-style harness for comparing:

- `openclaw_native`
- `openclaw_lossless_claw`
- `openclaw_openviking`

It does not reuse the old custom benchmark runner. It only reuses the existing
isolated runtime sandboxes under `E:\vibecoding\benchmark\sandbox` as the system
under test.

## Goals

1. Keep the execution flow aligned with AMA-Bench's two-stage method interface:
   - `memory_construction(traj_text, task="")`
   - `memory_retrieve(memory, question)`
2. Keep `B0`, `B1`, and `B2` isolated so their state never mixes.
3. Record method token usage separately from judge token usage.
4. Use Volcengine Coding Plan Kimi 2.5 for both answer generation and judging.

## What This Harness Does

- builds an isolated runtime copy per run and per method
- ingests AMA-Bench trajectory text into the chosen runtime
- asks the runtime to retrieve evidence/context only
- uses a separate answer model call to produce the final answer
- uses a separate judge model call to score the answer
- emits per-example metrics and a run summary

## Important Scope Note

This is an independent harness built around the official AMA-Bench method
contract and file layout assumptions. It is not a verbatim copy of the official
repository, because direct GitHub checkout was not available from this machine
while scaffolding.

## Setup

1. Install dependencies:

```powershell
python -m pip install -e .
```

2. Set the Volcengine API key in your shell:

```powershell
$env:VOLCANO_ENGINE_API_KEY = "your-api-key"
```

3. Make sure these existing runtimes are valid:

- `E:\vibecoding\benchmark\sandbox\B0-native`
- `E:\vibecoding\benchmark\sandbox\B1-lossless`
- `E:\vibecoding\benchmark\sandbox\B2-openviking`

4. Put the AMA-Bench test file at:

```text
dataset/test/open_end_qa_set.jsonl
```

## Run

```powershell
python src/run.py `
  --subset openend `
  --method openclaw_native `
  --test-dir dataset/test `
  --llm-config configs/agent_kimi_k25.yaml `
  --judge-config configs/judge_kimi_k25.yaml `
  --runtime-config configs/runtimes/b0_native.yaml
```

Swap `--method` and `--runtime-config` for the other systems:

- `openclaw_lossless_claw` + `configs/runtimes/b1_lossless.yaml`
- `openclaw_openviking` + `configs/runtimes/b2_openviking.yaml`

## Output

Results are written to `results/<timestamp>-<method>/`:

- `predictions.jsonl`
- `summary.json`
- `summary.csv`

## Token Accounting

The harness reports these token buckets:

- `build_prompt_tokens`
- `build_completion_tokens`
- `retrieve_prompt_tokens`
- `retrieve_completion_tokens`
- `answer_prompt_tokens`
- `answer_completion_tokens`
- `judge_prompt_tokens`
- `judge_completion_tokens`

`total_method_tokens` includes build + retrieve + answer. Judge cost is kept
separate.

