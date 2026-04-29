import os
import time
from typing import Any, Dict, Optional

import yaml


class ModelClient:
    """Unified client for different model providers with token usage tracking."""

    def __init__(self, config_path: str, server_type: str = "api", **kwargs):
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        self.provider = config.get('provider', '').lower()
        self.model = config.get('model', '')
        self.config = config
        self.usage_totals = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }

        if server_type == "vllm":
            self.provider = "vllm"
            kwargs.setdefault('host', config.get('vllm_host') or config.get('host', 'localhost'))
            kwargs.setdefault('port', config.get('vllm_port') or config.get('port', 8000))

        self.client = self._initialize_client(**kwargs)

    def _initialize_client(self, **kwargs):
        if self.provider == "vllm":
            from openai import OpenAI
            base_url = f"http://{kwargs.get('host', 'localhost')}:{kwargs.get('port', 8000)}/v1"
            return OpenAI(base_url=base_url, api_key="EMPTY")

        if self.provider in ["openai", "volcengine", "deepseek", "zhipu"]:
            from openai import OpenAI
            if self.provider == "deepseek":
                api_key = self.config.get("api_key") or os.getenv("DEEPSEEK_API_KEY")
                if not api_key:
                    raise ValueError("DeepSeek API key not found in config or DEEPSEEK_API_KEY environment variable")
                return OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

            if self.provider == "volcengine":
                api_key_env = self.config.get("api_key_env", "VOLCANO_ENGINE_API_KEY")
                api_key = self.config.get("api_key") or os.getenv(api_key_env) or os.getenv("VOLCANO_ENGINE_API_KEY")
                if not api_key:
                    raise ValueError("Volcengine API key not found in config or VOLCANO_ENGINE_API_KEY environment variable")
                base_url = self.config.get("base_url") or "https://ark.cn-beijing.volces.com/api/coding/v3"
                return OpenAI(api_key=api_key, base_url=base_url)

            if self.provider == "zhipu":
                api_key_env = self.config.get("api_key_env", "ZHIPU_API_KEY")
                api_key = self.config.get("api_key") or os.getenv(api_key_env) or os.getenv("ZHIPU_API_KEY")
                if not api_key:
                    raise ValueError("Zhipu API key not found in config or ZHIPU_API_KEY environment variable")
                base_url = self.config.get("base_url") or "https://open.bigmodel.cn/api/coding/paas/v4"
                return OpenAI(api_key=api_key, base_url=base_url)

            api_key_env = self.config.get("api_key_env", "OPENAI_API_KEY")
            api_key = self.config.get("api_key") or os.getenv(api_key_env) or os.getenv("OPENAI_API_KEY")
            base_url = self.config.get("base_url")
            kwargs = {}
            if api_key:
                kwargs["api_key"] = api_key
            if base_url:
                kwargs["base_url"] = base_url
            return OpenAI(**kwargs)

        if self.provider == "gemini":
            import google.generativeai as genai
            api_key = self.config.get("api_key") or os.getenv("GOOGLE_API_KEY")
            if not api_key:
                raise ValueError("Gemini API key not found in config or GOOGLE_API_KEY environment variable")
            genai.configure(api_key=api_key)
            return genai

        if self.provider in ["anthropic", "claude"]:
            from anthropic import Anthropic
            api_key = self.config.get("api_key") or os.getenv("ANTHROPIC_API_KEY")
            if api_key:
                return Anthropic(api_key=api_key)
            return Anthropic()

        raise ValueError(f"Unsupported provider: {self.provider}")

    def query(
        self,
        prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        max_retries: int = 5,
        system: Optional[str] = None,
    ) -> str:
        for attempt in range(max_retries):
            try:
                if self.provider in ["vllm", "deepseek"]:
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": prompt}],
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    self._record_usage(getattr(response, "usage", None))
                    return response.choices[0].message.content.strip()

                if self.provider in ["openai", "volcengine", "zhipu"]:
                    messages = [{"role": "user", "content": prompt}]
                    if system:
                        messages = [{"role": "system", "content": system}] + messages
                    try:
                        response = self.client.chat.completions.create(
                            model=self.model,
                            messages=messages,
                            max_completion_tokens=max_tokens,
                        )
                    except Exception as e:
                        if "max_completion_tokens" not in str(e) and "unsupported_parameter" not in str(e):
                            raise
                        response = self.client.chat.completions.create(
                            model=self.model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                        )
                    self._record_usage(getattr(response, "usage", None))
                    return response.choices[0].message.content.strip()

                if self.provider == "gemini":
                    model = self.client.GenerativeModel(self.model)
                    response = model.generate_content(
                        prompt,
                        generation_config=self.client.types.GenerationConfig(
                            temperature=temperature,
                            max_output_tokens=max_tokens,
                        )
                    )
                    return response.text.strip()

                if self.provider in ["anthropic", "claude"]:
                    request_params = {
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    }
                    if system:
                        request_params["system"] = system
                    response = self.client.messages.create(**request_params)
                    self._record_usage(getattr(response, "usage", None))
                    if not response.content:
                        if hasattr(response, 'stop_reason') and response.stop_reason == 'refusal':
                            raise ValueError(f"Claude refused to respond. Stop reason: {response.stop_reason}")
                        raise ValueError(f"Empty response content from Claude API. Response: {response}")
                    if not hasattr(response.content[0], 'text'):
                        raise ValueError(f"Response content has no text attribute. Content: {response.content[0]}")
                    return response.content[0].text.strip()

                raise ValueError(f"Query not implemented for provider: {self.provider}")

            except Exception as e:
                error_str = str(e)
                if "refused" in error_str.lower() or "refusal" in error_str.lower():
                    raise
                if "rate" in error_str.lower() or "429" in error_str:
                    if attempt < max_retries - 1:
                        wait_time = 2 ** attempt
                        print(f"Rate limit hit, retrying in {wait_time}s... (attempt {attempt + 1}/{max_retries})")
                        time.sleep(wait_time)
                        continue
                if attempt < max_retries - 1:
                    wait_time = min(2 ** attempt, 10)
                    print(f"Error: {error_str}")
                    print(f"Retrying in {wait_time}s... (attempt {attempt + 2}/{max_retries})")
                    time.sleep(wait_time)
                else:
                    raise

        raise RuntimeError(f"Failed after {max_retries} retries")

    def get_usage_snapshot(self) -> Dict[str, int]:
        return dict(self.usage_totals)

    def usage_delta(self, before: Dict[str, int]) -> Dict[str, int]:
        after = self.get_usage_snapshot()
        return {key: int(after.get(key, 0)) - int(before.get(key, 0)) for key in self.usage_totals}

    def _record_usage(self, usage: Any) -> None:
        if usage is None:
            return
        if hasattr(usage, "model_dump"):
            usage = usage.model_dump()
        elif hasattr(usage, "dict"):
            usage = usage.dict()
        if not isinstance(usage, dict):
            return
        self.usage_totals["prompt_tokens"] += int(
            usage.get("prompt_tokens") or usage.get("input_tokens") or usage.get("input") or 0
        )
        self.usage_totals["completion_tokens"] += int(
            usage.get("completion_tokens") or usage.get("output_tokens") or usage.get("output") or 0
        )
        self.usage_totals["total_tokens"] += int(usage.get("total_tokens") or usage.get("total") or 0)
        self.usage_totals["cache_read_tokens"] += int(
            usage.get("cache_read_tokens") or usage.get("cacheReadInputTokens") or 0
        )
        self.usage_totals["cache_write_tokens"] += int(
            usage.get("cache_write_tokens") or usage.get("cacheWriteInputTokens") or 0
        )
