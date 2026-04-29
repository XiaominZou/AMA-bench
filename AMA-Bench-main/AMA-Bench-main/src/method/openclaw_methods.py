from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict

from src.method.base_method import BaseMethod
from src.openclaw_runtime import OpenClawIsolatedRuntime


@dataclass
class OpenClawMemory:
    session_id: str
    task: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class _OpenClawBaseMethod(BaseMethod):
    method_name = "openclaw_base"

    def __init__(self, config_path: str = None, client: Any = None, embedding_engine: Any = None):
        if not config_path:
            raise ValueError(f"{self.method_name} requires --method-config")
        self.config = self._load_config(config_path)
        self.runtime = OpenClawIsolatedRuntime(config_path)
        self.client = client
        self.embedding_engine = embedding_engine
        self.last_construction_stats: Dict[str, Any] = {}
        self.last_retrieval_stats: Dict[str, Any] = {}
        self.chunk_chars = int(self.config.get("chunk_chars", 12000))
        self.build_turn_timeout_seconds = int(self.config.get("build_turn_timeout_seconds", self.runtime.build_turn_timeout_seconds))
        self.retrieve_turn_timeout_seconds = int(self.config.get("retrieve_turn_timeout_seconds", self.runtime.retrieve_turn_timeout_seconds))

    def _split_chunks(self, traj_text: str) -> list[str]:
        text = traj_text.strip()
        if not text:
            return [""]
        return [text[i : i + self.chunk_chars] for i in range(0, len(text), self.chunk_chars)]

    def memory_construction(self, traj_text: str, task: str = "") -> OpenClawMemory:
        session_id = f"{self.config.get('system_id', 'oc').lower()}-{uuid.uuid4().hex[:12]}"
        chunks = self._split_chunks(traj_text)
        build_prompt_tokens = 0
        build_completion_tokens = 0
        build_total_tokens = 0
        build_latency_ms = 0
        turn = None
        for idx, chunk in enumerate(chunks, start=1):
            prompt = (
                "This is AMA-Bench memory construction.\n"
                "Do not use tools. Do not edit files.\n"
                "Read and retain this trajectory chunk for later QA.\n"
                "Reply with exactly: OK\n\n"
                f"Task: {task or 'N/A'}\n"
                f"Chunk: {idx}/{len(chunks)}\n"
                f"Trajectory chunk:\n{chunk}"
            )
            turn = self.runtime.run_turn(session_id, prompt, timeout_seconds=self.build_turn_timeout_seconds)
            build_prompt_tokens += turn.prompt_tokens
            build_completion_tokens += turn.completion_tokens
            build_total_tokens += turn.total_tokens
            build_latency_ms += turn.latency_ms
        self.last_construction_stats = {
            "build_prompt_tokens": build_prompt_tokens,
            "build_completion_tokens": build_completion_tokens,
            "build_total_tokens": build_total_tokens,
            "build_latency_ms": build_latency_ms,
        }
        return OpenClawMemory(session_id=session_id, task=task, metadata={"construction_reply": turn.assistant_text if turn else ""})

    def memory_retrieve(self, memory: OpenClawMemory, question: str) -> str:
        prompt = (
            "This is AMA-Bench memory retrieval.\n"
            "Do not answer the question directly.\n"
            "Return only the minimum memory evidence/context needed for the question.\n"
            "No chain-of-thought. No long explanation. Keep it under 120 words.\n"
            "Return strict JSON with exactly these keys: context, evidence.\n"
            "The context field should be concise evidence snippets only.\n\n"
            f"Question: {question}"
        )
        turn = self.runtime.run_turn(memory.session_id, prompt, timeout_seconds=self.retrieve_turn_timeout_seconds)
        self.last_retrieval_stats = {
            "retrieve_prompt_tokens": turn.prompt_tokens,
            "retrieve_completion_tokens": turn.completion_tokens,
            "retrieve_total_tokens": turn.total_tokens,
            "retrieve_latency_ms": turn.latency_ms,
        }
        return self._normalize_retrieved_context(turn.assistant_text)

    def _normalize_retrieved_context(self, text: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return ""

        fenced_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL | re.IGNORECASE)
        if fenced_match:
            raw = fenced_match.group(1).strip()

        for candidate in self._json_candidates(raw):
            try:
                payload = json.loads(candidate)
                if isinstance(payload, dict):
                    context = str(payload.get("context") or "").strip()
                    evidence = str(payload.get("evidence") or "").strip()
                    merged = "\n".join(part for part in [context, evidence] if part)
                    if merged:
                        return merged[:1200]
            except json.JSONDecodeError:
                continue

        lines = []
        for line in raw.splitlines():
            stripped = line.strip().strip("`")
            if not stripped:
                continue
            if stripped.startswith("{") and stripped.endswith("}"):
                continue
            if stripped.lower().startswith(("context:", "evidence:")):
                stripped = stripped.split(":", 1)[1].strip()
            lines.append(stripped)
        return "\n".join(lines)[:1200]

    def _json_candidates(self, text: str) -> list[str]:
        candidates = []
        stripped = text.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            candidates.append(stripped)
        for match in re.finditer(r"\{.*?\}", text, re.DOTALL):
            candidates.append(match.group(0))
        return candidates


class OpenClawNativeMethod(_OpenClawBaseMethod):
    method_name = "openclaw_native"


class OpenClawLosslessClawMethod(_OpenClawBaseMethod):
    method_name = "openclaw_lossless_claw"


class OpenClawOpenVikingMethod(_OpenClawBaseMethod):
    method_name = "openclaw_openviking"
