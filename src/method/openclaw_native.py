from __future__ import annotations

import uuid

from .base_method import BaseMethod, MemoryObject


class OpenClawNativeMethod(BaseMethod):
    method_name = "openclaw_native"

    def memory_construction(self, traj_text: str, task: str = "") -> dict:
        session_id = f"ama-b0-{uuid.uuid4().hex[:12]}"
        prompt = (
            "This is AMA-Bench memory construction.\n"
            "Do not use tools. Do not edit files.\n"
            "Read the trajectory below and retain it for a later question.\n"
            "Reply exactly with OK.\n\n"
            f"Task: {task or 'N/A'}\n"
            f"Trajectory:\n{traj_text}"
        )
        turn = self.runtime.run_turn(session_id, prompt)
        return {
            "memory": MemoryObject(session_id=session_id, task=task, metadata={}),
            "construction": turn,
        }

    def memory_retrieve(self, memory: MemoryObject, question: str) -> dict:
        prompt = (
            "This is AMA-Bench memory retrieval.\n"
            "Do not answer the question directly.\n"
            "Return only the most relevant context needed to answer it.\n"
            "Use compact JSON with keys: context, evidence.\n\n"
            f"Question: {question}"
        )
        turn = self.runtime.run_turn(memory.session_id, prompt)
        return {
            "context": turn.assistant_text,
            "retrieval": turn,
        }

