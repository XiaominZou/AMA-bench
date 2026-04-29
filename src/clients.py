from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    raw: dict[str, Any]


class OpenAICompatibleClient:
    def __init__(self, config: dict[str, Any]) -> None:
        api_key_env = str(config["api_key_env"])
        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(f"{api_key_env} is not set")

        self.base_url = str(config["base_url"]).rstrip("/")
        self.model = str(config["model"])
        self.temperature = float(config.get("temperature", 0))
        self.max_tokens = int(config.get("max_tokens", 2048))
        self.timeout_seconds = int(config.get("timeout_seconds", 180))
        self.api_key = api_key

    def complete(self, system_prompt: str, user_prompt: str) -> LLMResult:
        body = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM request failed: {exc.code} {detail}") from exc

        choice = ((payload.get("choices") or [{}])[0] or {})
        message = choice.get("message") or {}
        usage = payload.get("usage") or {}
        text = message.get("content") or ""
        return LLMResult(
            text=text if isinstance(text, str) else json.dumps(text, ensure_ascii=False),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=int(usage.get("total_tokens") or 0),
            raw=payload,
        )

