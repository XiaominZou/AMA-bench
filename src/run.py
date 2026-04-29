from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ama_common import average, now_stamp, read_yaml, write_csv, write_json, write_jsonl
from clients import OpenAICompatibleClient
from method import (
    OpenClawLosslessMethod,
    OpenClawNativeMethod,
    OpenClawOpenVikingMethod,
)
from method.base_method import MemoryObject


METHODS = {
    "openclaw_native": OpenClawNativeMethod,
    "openclaw_lossless_claw": OpenClawLosslessMethod,
    "openclaw_openviking": OpenClawOpenVikingMethod,
}


def load_examples(test_dir: Path, subset: str) -> list[dict[str, Any]]:
    if subset != "openend":
        raise ValueError(f"Only openend is supported right now, got {subset}")
    path = test_dir / "open_end_qa_set.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"Missing dataset file: {path}")

    examples: list[dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        payload = json.loads(line)
        examples.extend(flatten_example(payload, idx))
    return examples


def flatten_example(payload: dict[str, Any], row_idx: int) -> list[dict[str, Any]]:
    episode_id = str(payload.get("episode_id") or payload.get("id") or f"row-{row_idx}")
    task = str(payload.get("task") or payload.get("instruction") or "")
    traj_text = (
        payload.get("traj_text")
        or payload.get("trajectory")
        or payload.get("trajectory_text")
        or payload.get("conversation")
        or payload.get("history")
    )
    if isinstance(traj_text, list):
        traj_text = "\n".join(str(item) for item in traj_text)
    traj_text = str(traj_text or "")

    if payload.get("question"):
        return [{
            "episode_id": episode_id,
            "question_id": str(payload.get("question_id") or f"{episode_id}-q1"),
            "task": task,
            "traj_text": traj_text,
            "question": str(payload["question"]),
            "gold_answer": payload.get("answer") or payload.get("gold_answer"),
        }]

    question_sets = payload.get("questions") or payload.get("qa_pairs") or payload.get("answer_list") or []
    rows = []
    for idx, item in enumerate(question_sets, start=1):
        if not isinstance(item, dict):
            continue
        rows.append({
            "episode_id": episode_id,
            "question_id": str(item.get("question_id") or f"{episode_id}-q{idx}"),
            "task": task,
            "traj_text": traj_text,
            "question": str(item.get("question") or item.get("query") or ""),
            "gold_answer": item.get("answer") or item.get("gold_answer"),
        })
    return rows


def answer_question(client: OpenAICompatibleClient, question: str, context: str) -> dict[str, Any]:
    result = client.complete(
        system_prompt="You answer AMA-Bench questions using only the retrieved context.",
        user_prompt=(
            "Use the retrieved context below to answer the question.\n"
            "If the context is insufficient, say so briefly.\n\n"
            f"Retrieved context:\n{context}\n\n"
            f"Question: {question}"
        ),
    )
    return {
        "text": result.text.strip(),
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "total_tokens": result.total_tokens,
    }


def judge_answer(client: OpenAICompatibleClient, question: str, prediction: str, gold_answer: Any) -> dict[str, Any]:
    gold = "" if gold_answer is None else str(gold_answer)
    result = client.complete(
        system_prompt="You are a strict AMA-Bench judge. Return compact JSON only.",
        user_prompt=(
            "Decide whether the predicted answer is correct.\n"
            "Return JSON with keys: correct, score, rationale.\n\n"
            f"Question: {question}\n"
            f"Gold answer: {gold}\n"
            f"Predicted answer: {prediction}"
        ),
    )
    parsed = None
    try:
        parsed = json.loads(result.text)
    except json.JSONDecodeError:
        parsed = {
            "correct": False,
            "score": 0,
            "rationale": result.text.strip(),
        }
    return {
        "judge": parsed,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "total_tokens": result.total_tokens,
        "raw_text": result.text,
    }


def build_summary(rows: list[dict[str, Any]], args: argparse.Namespace) -> dict[str, Any]:
    acc = [1.0 if row["correct"] else 0.0 for row in rows]
    return {
        "run_id": args.run_id,
        "method": args.method,
        "subset": args.subset,
        "example_count": len(rows),
        "accuracy": average(acc),
        "avg_build_prompt_tokens": average([row["build_prompt_tokens"] for row in rows]),
        "avg_build_completion_tokens": average([row["build_completion_tokens"] for row in rows]),
        "avg_retrieve_prompt_tokens": average([row["retrieve_prompt_tokens"] for row in rows]),
        "avg_retrieve_completion_tokens": average([row["retrieve_completion_tokens"] for row in rows]),
        "avg_answer_prompt_tokens": average([row["answer_prompt_tokens"] for row in rows]),
        "avg_answer_completion_tokens": average([row["answer_completion_tokens"] for row in rows]),
        "avg_judge_prompt_tokens": average([row["judge_prompt_tokens"] for row in rows]),
        "avg_judge_completion_tokens": average([row["judge_completion_tokens"] for row in rows]),
        "avg_total_method_tokens": average([row["total_method_tokens"] for row in rows]),
        "avg_total_judge_tokens": average([row["total_judge_tokens"] for row in rows]),
    }


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Independent AMA-Bench harness for OpenClaw systems")
    parser.add_argument("--llm-server", default="openai_compatible")
    parser.add_argument("--llm-config", required=True)
    parser.add_argument("--judge-config", required=True)
    parser.add_argument("--runtime-config", required=True)
    parser.add_argument("--subset", default="openend")
    parser.add_argument("--method", required=True, choices=sorted(METHODS))
    parser.add_argument("--test-dir", required=True)
    parser.add_argument("--output-dir", default="results")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--run-id", default="")
    return parser


def main() -> None:
    args = make_parser().parse_args()
    args.run_id = args.run_id or f"{now_stamp()}-{args.method}"
    run_root = Path(args.output_dir) / args.run_id
    run_root.mkdir(parents=True, exist_ok=True)

    llm_client = OpenAICompatibleClient(read_yaml(args.llm_config))
    judge_client = OpenAICompatibleClient(read_yaml(args.judge_config))
    runtime_config = read_yaml(args.runtime_config)
    method = METHODS[args.method](runtime_config, run_root)

    examples = load_examples(Path(args.test_dir), args.subset)
    if args.limit > 0:
        examples = examples[: args.limit]

    rows: list[dict[str, Any]] = []
    for example in examples:
        construction = method.memory_construction(example["traj_text"], example.get("task") or "")
        memory: MemoryObject = construction["memory"]
        retrieval = method.memory_retrieve(memory, example["question"])
        answer = answer_question(llm_client, example["question"], retrieval["context"])
        judged = judge_answer(judge_client, example["question"], answer["text"], example.get("gold_answer"))
        judge_payload = judged["judge"] or {}
        row = {
            "episode_id": example["episode_id"],
            "question_id": example["question_id"],
            "question": example["question"],
            "gold_answer": example.get("gold_answer"),
            "retrieved_context": retrieval["context"],
            "prediction": answer["text"],
            "judge": judge_payload,
            "correct": bool(judge_payload.get("correct", False)),
            "score": judge_payload.get("score", 0),
            "build_prompt_tokens": construction["construction"].prompt_tokens,
            "build_completion_tokens": construction["construction"].completion_tokens,
            "retrieve_prompt_tokens": retrieval["retrieval"].prompt_tokens,
            "retrieve_completion_tokens": retrieval["retrieval"].completion_tokens,
            "answer_prompt_tokens": answer["prompt_tokens"],
            "answer_completion_tokens": answer["completion_tokens"],
            "judge_prompt_tokens": judged["prompt_tokens"],
            "judge_completion_tokens": judged["completion_tokens"],
        }
        row["total_method_tokens"] = (
            row["build_prompt_tokens"]
            + row["build_completion_tokens"]
            + row["retrieve_prompt_tokens"]
            + row["retrieve_completion_tokens"]
            + row["answer_prompt_tokens"]
            + row["answer_completion_tokens"]
        )
        row["total_judge_tokens"] = row["judge_prompt_tokens"] + row["judge_completion_tokens"]
        rows.append(row)

    summary = build_summary(rows, args)
    write_jsonl(run_root / "predictions.jsonl", rows)
    write_json(run_root / "summary.json", summary)
    write_csv(
        run_root / "summary.csv",
        rows,
        [
            "episode_id",
            "question_id",
            "correct",
            "score",
            "build_prompt_tokens",
            "build_completion_tokens",
            "retrieve_prompt_tokens",
            "retrieve_completion_tokens",
            "answer_prompt_tokens",
            "answer_completion_tokens",
            "judge_prompt_tokens",
            "judge_completion_tokens",
            "total_method_tokens",
            "total_judge_tokens",
        ],
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
