from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import yaml


@dataclass
class RuntimeTurnResult:
    assistant_text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int
    raw_payload: Dict[str, Any]


class OpenClawIsolatedRuntime:
    def __init__(self, config_path: str):
        config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        self.config = config
        self.system_id = str(config["system_id"])
        self.mode = str(config["mode"])
        self.sandbox_root = Path(str(config["sandbox_root"]))
        self.launch_script = config.get("launch_script")
        self.invoke_script = config.get("invoke_script")
        self.template_config_path = Path(str(config["config_path"]))
        self.run_root = Path(config.get("run_root") or (Path.cwd() / "runtime_runs")) / f"{self.system_id}-{uuid.uuid4().hex[:8]}"
        self.state_dir = self.run_root / "state"
        self.workspace_dir = self.run_root / "workspace"
        self.runtime_config_path = self.run_root / "openclaw.json5"
        self.openclaw_root = Path(str(config.get("openclaw_root") or r"E:\vibecoding\benchmark\sources\openclaw"))
        self.acp_bridge_script = Path(str(config.get("acp_bridge_script") or (Path(__file__).resolve().parents[1] / "scripts" / "openclaw_acp_bridge.mjs")))
        self.default_turn_timeout_seconds = int(config.get("turn_timeout_seconds", 600))
        self.build_turn_timeout_seconds = int(config.get("build_turn_timeout_seconds", self.default_turn_timeout_seconds))
        self.retrieve_turn_timeout_seconds = int(config.get("retrieve_turn_timeout_seconds", self.default_turn_timeout_seconds))
        self.env = self._prepare()

    def _prepare(self) -> Dict[str, str]:
        self._reset_dir(self.state_dir)
        self._reset_dir(self.workspace_dir)
        self._copy_tree(self.sandbox_root / "workspace", self.workspace_dir, ignore_names={".openclaw", "memory"})
        self._copy_tree(
            self.sandbox_root / "state",
            self.state_dir,
            ignore_names={
                "extensions",
                "memory",
                "tasks",
                "logs",
                "lcm.db",
                "lcm.db-shm",
                "lcm.db-wal",
            },
        )
        self._clear_session_state()
        (self.state_dir / "extensions").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "memory").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "logs").mkdir(parents=True, exist_ok=True)
        self._link_shared_extensions()

        template = self.template_config_path.read_text(encoding="utf-8")
        self.runtime_config_path.write_text(self._rewrite_workspace(template), encoding="utf-8")

        env = os.environ.copy()
        env["OPENCLAW_STATE_DIR"] = str(self.state_dir)
        env["OPENCLAW_CONFIG_PATH"] = str(self.runtime_config_path)
        env["OPENCLAW_AGENT_DIR"] = str(self.state_dir / "agents" / "main" / "agent")
        env["PI_CODING_AGENT_DIR"] = env["OPENCLAW_AGENT_DIR"]
        env.setdefault("OPENCLAW_TEST_ONLY_PROVIDER_PLUGIN_IDS", "volcengine")
        env["CODEX_HOME"] = str(self.run_root / "codex-home")
        Path(env["CODEX_HOME"]).mkdir(parents=True, exist_ok=True)
        for key, value in (self.config.get("extra_env") or {}).items():
            env[key] = str(value).format(state_dir=self.state_dir, workspace_dir=self.workspace_dir)
        return env

    def _clear_session_state(self) -> None:
        sessions_dir = self.state_dir / "agents" / "main" / "sessions"
        if sessions_dir.exists():
            shutil.rmtree(sessions_dir)
        sessions_dir.mkdir(parents=True, exist_ok=True)
        (sessions_dir / "sessions.json").write_text("{}\n", encoding="utf-8")

        tasks_dir = self.state_dir / "tasks"
        if tasks_dir.exists():
            shutil.rmtree(tasks_dir)
        tasks_dir.mkdir(parents=True, exist_ok=True)

    def _link_shared_extensions(self) -> None:
        source_extensions = self.sandbox_root / "state" / "extensions"
        target_extensions = self.state_dir / "extensions"
        if not source_extensions.exists():
            return
        for child in source_extensions.iterdir():
            target = target_extensions / child.name
            if target.exists():
                continue
            if child.is_dir() and (
                (child / "openclaw.plugin.json").exists() or (child / "package.json").exists()
            ):
                target.mkdir(parents=True, exist_ok=True)
                for grandchild in child.iterdir():
                    grand_target = target / grandchild.name
                    if grand_target.exists():
                        continue
                    if grandchild.name in {"dist", "skills", "docs"} and grandchild.is_dir():
                        shutil.copytree(grandchild, grand_target, dirs_exist_ok=True)
                    elif grandchild.name in {
                        "openclaw.plugin.json",
                        "package.json",
                        "package-lock.json",
                        "README.md",
                        "LICENSE",
                    } and grandchild.is_file():
                        grand_target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(grandchild, grand_target)
                    else:
                        self._link_or_copy(grandchild, grand_target)
            else:
                self._link_or_copy(child, target)

    def _link_or_copy(self, src: Path, dst: Path) -> None:
        try:
            os.symlink(src, dst, target_is_directory=src.is_dir())
            return
        except OSError:
            pass
        if os.name == "nt" and src.is_dir():
            completed = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if completed.returncode == 0:
                return
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def _rewrite_workspace(self, config_text: str) -> str:
        try:
            payload = json.loads(config_text)
            payload.setdefault("agents", {}).setdefault("defaults", {})["workspace"] = str(self.workspace_dir)
            return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        except json.JSONDecodeError:
            workspace_literal = str(self.workspace_dir).replace("\\", "\\\\")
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
            raise RuntimeError("Could not rewrite workspace in sandbox config")

    def _copy_tree(self, src: Path, dst: Path, ignore_names: Optional[set[str]] = None) -> None:
        ignore_names = ignore_names or set()
        if not src.exists():
            return
        for child in src.iterdir():
            if child.name in ignore_names:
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

    def run_turn(self, session_id: str, message: str, timeout_seconds: Optional[int] = None) -> RuntimeTurnResult:
        timeout_seconds = int(timeout_seconds or self.default_turn_timeout_seconds)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as handle:
            handle.write(message)
            message_file = handle.name
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            out_file = handle.name
        try:
            if self.mode == "b2_wrapper":
                command = (
                    f"$msg = Get-Content -LiteralPath '{message_file}' -Raw; "
                    f"& '{self.invoke_script}' -SessionId '{session_id}' -Message $msg -Timeout {timeout_seconds} -Json"
                )
                completed = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", command],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=self.env,
                    timeout=timeout_seconds,
                    check=False,
                )
                if completed.returncode != 0:
                    raise RuntimeError(f"{self.system_id} runtime failed: {completed.stderr or completed.stdout}")
                return self._parse(completed.stdout, completed.stderr)

            completed = subprocess.run(
                [
                    "node",
                    str(self.acp_bridge_script),
                    "--openclaw-root", str(self.openclaw_root),
                    "--cwd", str(self.workspace_dir),
                    "--session-id", session_id,
                    "--prompt-file", message_file,
                    "--out-file", out_file,
                    "--timeout", str(timeout_seconds),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self.env,
                timeout=timeout_seconds,
                check=False,
            )
            if completed.returncode != 0:
                raise RuntimeError(f"{self.system_id} ACP runtime failed: {completed.stderr or completed.stdout}")
            payload = json.loads(Path(out_file).read_text(encoding="utf-8"))
            result = payload.get("result") or {}
            meta = result.get("meta") or {}
            agent_meta = meta.get("agentMeta") or {}
            usage = agent_meta.get("lastCallUsage") or {}
            assistant_text = self._extract_acp_text(payload)
            prompt_tokens = int(usage.get("input") or 0)
            completion_tokens = int(usage.get("output") or 0)
            total_tokens = int(usage.get("total") or 0)
            if total_tokens == 0:
                estimate = self._estimate_usage(meta, message, assistant_text)
                prompt_tokens = estimate["prompt_tokens"]
                completion_tokens = estimate["completion_tokens"]
                total_tokens = estimate["total_tokens"]
            return RuntimeTurnResult(
                assistant_text=assistant_text,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=int(meta.get("durationMs") or 0),
                raw_payload=payload,
            )
        finally:
            try:
                os.remove(message_file)
            except OSError:
                pass
            try:
                os.remove(out_file)
            except OSError:
                pass

    def _parse(self, stdout: str, stderr: str) -> RuntimeTurnResult:
        if self.mode == "b2_wrapper":
            payload = self._parse_b2(stdout)
            metrics = payload.get("metrics") or {}
            openclaw = payload.get("openclaw") or {}
            meta = openclaw.get("meta") or {}
            usage = (meta.get("agentMeta") or {}).get("lastCallUsage") or {}
            return RuntimeTurnResult(
                assistant_text=str(payload.get("assistant_text") or meta.get("finalAssistantVisibleText") or ""),
                prompt_tokens=int(metrics.get("input_tokens") or usage.get("input") or 0),
                completion_tokens=int(metrics.get("output_tokens") or usage.get("output") or 0),
                total_tokens=int(metrics.get("input_tokens") or 0) + int(metrics.get("output_tokens") or 0),
                latency_ms=int(metrics.get("e2e_latency_ms") or 0),
                raw_payload=payload,
            )

        payload = self._parse_last_json(stderr + "\n" + stdout)
        meta = payload.get("meta") or {}
        usage = (meta.get("agentMeta") or {}).get("lastCallUsage") or {}
        assistant_text = str(meta.get("finalAssistantVisibleText") or self._payload_text(payload))
        return RuntimeTurnResult(
            assistant_text=assistant_text,
            prompt_tokens=int(usage.get("input") or 0),
            completion_tokens=int(usage.get("output") or 0),
            total_tokens=int(usage.get("total") or 0),
            latency_ms=int(meta.get("durationMs") or 0),
            raw_payload=payload,
        )

    def _parse_b2(self, stdout: str) -> Dict[str, Any]:
        start = "===BRIDGE_JSON_START==="
        end = "===BRIDGE_JSON_END==="
        left = stdout.rfind(start)
        right = stdout.find(end, left)
        if left >= 0 and right > left:
            return json.loads(stdout[left + len(start):right].strip())
        return self._parse_last_json(stdout)

    def _parse_last_json(self, text: str) -> Dict[str, Any]:
        decoder = json.JSONDecoder()
        idx = 0
        last = None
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
            raise RuntimeError("Could not parse runtime JSON payload")
        return last

    def _payload_text(self, payload: Dict[str, Any]) -> str:
        parts = []
        for item in payload.get("payloads") or []:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()

    def _extract_acp_text(self, payload: Dict[str, Any]) -> str:
        result = payload.get("result") or {}
        if isinstance(result, dict):
            texts = []
            for item in result.get("payloads") or []:
                if isinstance(item, dict) and item.get("text"):
                    texts.append(str(item["text"]))
            if texts:
                return "\n".join(texts).strip()
            meta = result.get("meta") or {}
            agent_meta = meta.get("agentMeta") or {}
            if agent_meta.get("finalAssistantVisibleText"):
                return str(agent_meta["finalAssistantVisibleText"]).strip()
        return json.dumps(payload, ensure_ascii=False)

    def _estimate_usage(self, meta: Dict[str, Any], message: str, assistant_text: str) -> Dict[str, int]:
        report = meta.get("systemPromptReport") or {}
        system_prompt_chars = int(((report.get("systemPrompt") or {}).get("chars")) or 0)
        prompt_chars = system_prompt_chars + len(message or "")
        completion_chars = len(assistant_text or "")
        prompt_tokens = max(1, math.ceil(prompt_chars / 4)) if prompt_chars else 0
        completion_tokens = max(1, math.ceil(completion_chars / 4)) if completion_chars else 0
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }
