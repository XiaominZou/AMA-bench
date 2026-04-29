from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from runtime import IsolatedRuntime


@dataclass
class MemoryObject:
    session_id: str
    task: str
    metadata: dict[str, Any]


class BaseMethod:
    method_name = "base"

    def __init__(self, runtime_config: dict[str, Any], run_root: Path) -> None:
        self.runtime = IsolatedRuntime(runtime_config, run_root)

    def memory_construction(self, traj_text: str, task: str = "") -> dict[str, Any]:
        raise NotImplementedError

    def memory_retrieve(self, memory: MemoryObject, question: str) -> dict[str, Any]:
        raise NotImplementedError

