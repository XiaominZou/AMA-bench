from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class RuntimeTurnResult:
    assistant_text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int
    raw_command: dict[str, Any]


class IsolatedRuntime:
    def __init__(self, runtime_config: dict[str, Any], run_root: Path) -> None:
        self.runtime_config = runtime_config
        self.run_root = run_root
        self.system_id = str(runtime_config["system_id"])
        self.sandbox_root = Path(str(runtime_config["sandbox_root"]))
        self.runtime_root = run_root / "_runtime" / self.system_id
        self.state_dir = self.runtime_root / "state"
        self.workspace_dir = self.runtime_root / "workspace"
        self.config_path = self.runtime_root / "openclaw.json5"
        self.env = self._prepare_runtime_env()

    def _prepare_runtime_env(self) -> dict[str, str]:
        self._reset_dir(self.state_dir)
        self._reset_dir(self.workspace_dir)

        self._copy_tree(self.sandbox_root / "workspace", self.workspace_dir, ignore={"memory", ".openclaw"})
        self._copy_tree(self.sandbox_root / "state", self.state_dir)

        template = Path(str(self.runtime_config["config_path"])).read_text(encoding="utf-8")
        self.config_path.write_text(self._rewrite_workspace(template, self.workspace_dir), encoding="utf-8")

        env = os.environ.copy()
        env["OPENCLAW_STATE_DIR"] = str(self.state_dir)
        env["OPENCLAW_CONFIG_PATH"] = str(self.config_path)
        env["OPENCLAW_AGENT_DIR"] = str(self.state_dir / "agents" / "main" / "agent")
        env["PI_CODING_AGENT_DIR"] = env["OPENCLAW_AGENT_DIR"]

        for key, value in (self.runtime_config.get("extra_env") or {}).items():
            env[key] = str(value).format(state_dir=self.state_dir, workspace_dir=self.workspace_dir)
        return env

    def _rewrite_workspace(self, config_text: str, workspace_dir: Path) -> str:
        try:
            payload = json.loads(config_text)
        except json.JSONDecodeError:
            workspace_literal = str(workspace_dir).replace("\\", "\\\\")
            patterns = [
                r'("workspace"\s*:\s*)"(?:[^"\\]|\\.)*"',
                r"(workspace\s*:\s*)\"(?:[^\"\\]|\\.)*\"",
            ]
            updated = config_text
            for pattern in patterns:
                updated, count = re.subn(
                    pattern,
                    lambda match: f'{match.group(1)}"{workspace_literal}"',
                    updated,
                    count=1,
                )
                if count:
                    return updated
            raise RuntimeError("Could not rewrite workspace path in runtime config")
        payload.setdefault("agents", {}).setdefault("defaults", {})["workspace"] = str(workspace_dir)
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    def _copy_tree(self, src: Path, dst: Path, ignore: set[str] | None = None) -> None:
        ignore = ignore or set()
        if not src.exists():
            return
        for child in src.iterdir():
            if child.name in ignore:
                continue
            target = dst / child.name
            if child.is_dir():
                shutil.copytree(child, target, dirs_exist_ok=True)
            elif child.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(child, target)

    def _reset_dir(self, path: Path) -> None:
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=True)

    def run_turn(self, session_id: str, message: str, timeout_seconds: int = 600) -> RuntimeTurnResult:
        mode = str(self.runtime_config["mode"])
        if mode == "b2_wrapper":
            argv = [
                "powershell",
                "-NoProfile",
                "-File",
                str(self.runtime_config["invoke_script"]),
                "-SessionId",
                session_id,
                "-Message",
                message,
                "-Timeout",
                str(timeout_seconds),
                "-Json",
            ]
        else:
            argv = [
                "powershell",
                "-NoProfile",
                "-File",
                str(self.runtime_config["launch_script"]),
                "agent",
                "--local",
                "--json",
                "--session-id",
                session_id,
                "--message",
                message,
                "--timeout",
                str(timeout_seconds),
            ]
        completed = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            env=self.env,
            timeout=timeout_seconds,
            check=False,
        )
        command = {
            "argv": argv,
            "exit_code": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }
        if completed.returncode != 0:
            raise RuntimeError(f"{self.system_id} turn failed: {completed.stderr or completed.stdout}")
        return self._parse_turn(command)

    def _parse_turn(self, command: dict[str, Any]) -> RuntimeTurnResult:
        stdout = command["stdout"] or ""
        payload = None
        if self.runtime_config["mode"] == "b2_wrapper":
            payload = self._parse_b2_wrapper(stdout)
            metrics = payload.get("metrics") or {}
            openclaw = payload.get("openclaw") or {}
            meta = openclaw.get("meta") or {}
            usage = (meta.get("agentMeta") or {}).get("lastCallUsage") or {}
            assistant = payload.get("assistant_text") or (meta.get("finalAssistantVisibleText") or "")
            prompt_tokens = int(metrics.get("input_tokens") or usage.get("input") or 0)
            completion_tokens = int(metrics.get("output_tokens") or usage.get("output") or 0)
            total_tokens = prompt_tokens + completion_tokens + int(metrics.get("cache_read_tokens") or 0) + int(metrics.get("cache_write_tokens") or 0)
            latency_ms = int(metrics.get("e2e_latency_ms") or 0)
            return RuntimeTurnResult(assistant, prompt_tokens, completion_tokens, total_tokens, latency_ms, command)

        payload = self._parse_last_json(stdout, command["stderr"])
        meta = payload.get("meta") or {}
        usage = (meta.get("agentMeta") or {}).get("lastCallUsage") or {}
        assistant = meta.get("finalAssistantVisibleText") or self._payload_text(payload)
        return RuntimeTurnResult(
            assistant_text=assistant,
            prompt_tokens=int(usage.get("input") or 0),
            completion_tokens=int(usage.get("output") or 0),
            total_tokens=int(usage.get("total") or 0),
            latency_ms=int(meta.get("durationMs") or 0),
            raw_command=command,
        )

    def _parse_b2_wrapper(self, stdout: str) -> dict[str, Any]:
        start = "===BRIDGE_JSON_START==="
        end = "===BRIDGE_JSON_END==="
        left = stdout.rfind(start)
        right = stdout.find(end, left)
        if left >= 0 and right > left:
            return json.loads(stdout[left + len(start):right].strip())
        return self._parse_last_json(stdout, "")

    def _parse_last_json(self, stdout: str, stderr: str) -> dict[str, Any]:
        text = "\n".join(part for part in (stderr, stdout) if part)
        decoder = json.JSONDecoder()
        last = None
        idx = 0
        while idx < len(text):
            start = text.find("{", idx)
            if start < 0:
                break
            try:
                payload, consumed = decoder.raw_decode(text[start:])
            except json.JSONDecodeError:
                idx = start + 1
                continue
            if isinstance(payload, dict):
                last = payload
            idx = start + consumed
        if not isinstance(last, dict):
            raise RuntimeError("Could not parse JSON payload from runtime output")
        return last

    def _payload_text(self, payload: dict[str, Any]) -> str:
        parts = []
        for item in payload.get("payloads") or []:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
