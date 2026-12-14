import json
from typing import Protocol

import httpx

from app.core.config import Settings
from app.modules.ai_agent.schemas import StructuredDiagnosisOutput


class AIProviderError(Exception):
    """Base error for AI provider interactions."""


class AIProviderUnavailableError(AIProviderError):
    """Raised when no AI provider is configured."""


class AIProviderTimeoutError(AIProviderError):
    """Raised when an AI provider call times out."""


class AIProvider(Protocol):
    """Provider-independent interface for structured DevOps diagnosis."""

    provider_name: str
    model_name: str

    async def analyze(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> StructuredDiagnosisOutput: ...


def _extract_json_block(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    return dict(json.loads(cleaned))


class OpenAICompatibleProvider:
    """OpenAI / OpenAI-compatible chat completions adapter."""

    def __init__(
        self,
        *,
        provider_name: str,
        model_name: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        connect_timeout: float = 5.0,
        request_timeout: float = 30.0,
        max_output_tokens: int = 2000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model_name
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(request_timeout, connect=connect_timeout)
        self._max_tokens = max_output_tokens
        self._transport = transport

    async def analyze(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> StructuredDiagnosisOutput:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                res = await client.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "model": self.model_name,
                        "temperature": 0.1,
                        "max_tokens": self._max_tokens,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("AI provider request timed out.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"AI provider connection failed: {exc.__class__.__name__}"
            ) from exc

        if res.status_code != 200:
            raise AIProviderError(f"AI provider returned HTTP {res.status_code}.")

        try:
            content = res.json()["choices"][0]["message"]["content"]
            parsed = _extract_json_block(content)
            return StructuredDiagnosisOutput.model_validate(parsed)
        except Exception as exc:
            raise AIProviderError("AI provider returned invalid structured output.") from exc


class AnthropicProvider:
    """Anthropic Messages API adapter."""

    def __init__(
        self,
        *,
        model_name: str,
        api_key: str,
        connect_timeout: float = 5.0,
        request_timeout: float = 30.0,
        max_output_tokens: int = 2000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_name = "anthropic"
        self.model_name = model_name
        self._api_key = api_key
        self._timeout = httpx.Timeout(request_timeout, connect=connect_timeout)
        self._max_tokens = max_output_tokens
        self._transport = transport

    async def analyze(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> StructuredDiagnosisOutput:
        try:
            async with httpx.AsyncClient(
                base_url="https://api.anthropic.com",
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                res = await client.post(
                    "/v1/messages",
                    headers={
                        "x-api-key": self._api_key,
                        "anthropic-version": "2023-06-01",
                    },
                    json={
                        "model": self.model_name,
                        "max_tokens": self._max_tokens,
                        "temperature": 0.1,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    },
                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("AI provider request timed out.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"AI provider connection failed: {exc.__class__.__name__}"
            ) from exc

        if res.status_code != 200:
            raise AIProviderError(f"AI provider returned HTTP {res.status_code}.")

        try:
            content = res.json()["content"][0]["text"]
            return StructuredDiagnosisOutput.model_validate(_extract_json_block(content))
        except Exception as exc:
            raise AIProviderError("AI provider returned invalid structured output.") from exc


class GeminiProvider:
    """Google Gemini generateContent REST adapter."""

    def __init__(
        self,
        *,
        model_name: str,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com",
        connect_timeout: float = 5.0,
        request_timeout: float = 30.0,
        max_output_tokens: int = 2000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_name = "gemini"
        self.model_name = model_name
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(request_timeout, connect=connect_timeout)
        self._max_tokens = max_output_tokens
        self._transport = transport

    async def analyze(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> StructuredDiagnosisOutput:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                res = await client.post(
                    f"/v1beta/models/{self.model_name}:generateContent",
                    headers={"x-goog-api-key": self._api_key},
                    json={
                        "system_instruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "temperature": 0.1,
                            "maxOutputTokens": self._max_tokens,
                            "responseMimeType": "application/json",
                        },
                    },
                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("AI provider request timed out.") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"AI provider connection failed: {exc.__class__.__name__}"
            ) from exc

        if res.status_code != 200:
            raise AIProviderError(f"AI provider returned HTTP {res.status_code}.")

        try:
            content = res.json()["candidates"][0]["content"]["parts"][0]["text"]
            return StructuredDiagnosisOutput.model_validate(_extract_json_block(content))
        except Exception as exc:
            raise AIProviderError("AI provider returned invalid structured output.") from exc


def get_configured_provider(settings: Settings) -> AIProvider | None:
    """Return configured AIProvider from env settings, or None if configured with placeholder."""
    provider = settings.ai_provider.strip().lower()
    api_key = settings.ai_api_key.strip()
    model = settings.ai_model.strip()

    if not provider or not api_key or api_key.startswith("CHANGE_ME"):
        return None

    if provider in {"openai", "openai_compatible"}:
        return OpenAICompatibleProvider(
            provider_name=provider,
            model_name=model or "gpt-4o-mini",
            api_key=api_key,
            base_url=settings.ai_base_url.strip() or "https://api.openai.com/v1",
            connect_timeout=settings.ai_connect_timeout_seconds,
            request_timeout=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
        )

    if provider == "anthropic":
        return AnthropicProvider(
            model_name=model or "claude-3-5-sonnet-latest",
            api_key=api_key,
            connect_timeout=settings.ai_connect_timeout_seconds,
            request_timeout=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
        )

    if provider == "gemini":
        return GeminiProvider(
            model_name=model or "gemini-2.5-flash",
            api_key=api_key,
            base_url=settings.ai_base_url.strip() or "https://generativelanguage.googleapis.com",
            connect_timeout=settings.ai_connect_timeout_seconds,
            request_timeout=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
        )

    return None
