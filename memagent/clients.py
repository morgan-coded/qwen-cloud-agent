from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Mapping, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ChatCompletion:
    content: str
    raw: dict[str, object]


class ChatClient(Protocol):
    def complete(self, messages: list[ChatMessage], temperature: float = 0.0) -> ChatCompletion:
        ...


@dataclass(frozen=True)
class QwenClientConfig:
    mock: bool
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "QwenClientConfig":
        source = env or os.environ
        mock = source.get("QWEN_MOCK", "0").strip().lower() in {"1", "true", "yes", "on"}
        model = source.get("QWEN_MODEL", "").strip()
        if mock:
            return cls(
                mock=True,
                base_url=source.get("QWEN_BASE_URL", "mock://qwen").strip() or "mock://qwen",
                api_key=source.get("QWEN_API_KEY", "mock-key").strip() or "mock-key",
                model=model or "mock-qwen-chat",
            )

        base_url = source.get("QWEN_BASE_URL", "").strip()
        api_key = source.get("QWEN_API_KEY", "").strip()
        missing = [
            name
            for name, value in {
                "QWEN_BASE_URL": base_url,
                "QWEN_API_KEY": api_key,
                "QWEN_MODEL": model,
            }.items()
            if not value
        ]
        if missing:
            raise ValueError(f"Missing required Qwen env vars for real transport: {', '.join(missing)}")
        return cls(mock=False, base_url=base_url, api_key=api_key, model=model)


class QwenChatClient:
    """PLUG REVEALED MODEL HERE: env-backed Qwen/OpenAI-compatible chat seam."""

    def __init__(self, config: QwenClientConfig, transport: ChatClient | None = None) -> None:
        self.config = config
        if transport is not None:
            self._transport = transport
        elif config.mock:
            self._transport = MockQwenChatTransport(config)
        else:
            self._transport = OpenAICompatibleChatTransport(config)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "QwenChatClient":
        return cls(QwenClientConfig.from_env(env))

    def complete(self, messages: list[ChatMessage], temperature: float = 0.0) -> ChatCompletion:
        return self._transport.complete(messages, temperature=temperature)


class MockQwenChatTransport:
    def __init__(self, config: QwenClientConfig) -> None:
        self.config = config

    def complete(self, messages: list[ChatMessage], temperature: float = 0.0) -> ChatCompletion:
        user_text = _latest_user_text(messages).lower()
        context = "\n".join(message.content for message in messages if message.role == "system").lower()

        if "tamari almonds" in context and any(term in user_text for term in ("snack", "recall", "remember")):
            content = "I remember your launch snack preference: tamari almonds."
        elif "matcha" in context and any(term in user_text for term in ("drink", "preference", "build")):
            content = "I remember the relevant preference: matcha."
        elif "remember" in user_text:
            content = "Stored that memory."
        elif "forget" in user_text:
            content = "I will stop using that memory."
        else:
            content = "I do not have a stored memory for that yet."

        return ChatCompletion(
            content=content,
            raw={
                "mock": True,
                "model": self.config.model,
                "choices": [{"message": {"role": "assistant", "content": content}}],
            },
        )


class OpenAICompatibleChatTransport:
    def __init__(self, config: QwenClientConfig) -> None:
        self.config = config

    def complete(self, messages: list[ChatMessage], temperature: float = 0.0) -> ChatCompletion:
        endpoint = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": [{"role": message.role, "content": message.content} for message in messages],
            "temperature": temperature,
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            endpoint,
            data=data,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw_body = response.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Qwen-compatible endpoint returned HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Qwen-compatible endpoint request failed: {exc}") from exc

        try:
            raw = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Qwen-compatible endpoint returned non-JSON response") from exc

        try:
            content = raw["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected OpenAI-compatible response shape: {raw!r}") from exc
        return ChatCompletion(content=str(content), raw=raw)


def _latest_user_text(messages: list[ChatMessage]) -> str:
    for message in reversed(messages):
        if message.role == "user":
            return message.content
    return ""
