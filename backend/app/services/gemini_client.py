from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class GeminiClientError(Exception):
    """Base exception for Gemini client interactions."""


class GeminiDefiniteError(GeminiClientError):
    """
    Definite provider rejection (e.g. 400 Bad Request, 401/403 Auth, 429 Quota Exhausted).
    Generation definitely did NOT occur; request slots and token budget can safely be refunded.
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GeminiTimeoutError(GeminiClientError):
    """
    Uncertain upstream execution (e.g. timeout, network drop, connection reset).
    Generation status is unknown; requires conservative budget tracking without automatic refund.
    """


@dataclass(frozen=True)
class GeminiUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class GeminiResponse:
    text: str
    usage: GeminiUsage
    model_id: str
    provider_request_id: str | None = None
    finish_reason: str | None = None


class GeminiGatewayClient:
    """
    Production client for Google Gemini API with token counting,
    usageMetadata extraction, strict timeout handling, and failure classification.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.api_key = api_key or settings.gemini_api_key
        self.base_url = (base_url or settings.gemini_api_base_url).rstrip("/")
        self.model = model or settings.gemini_model
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.gemini_timeout_seconds
        )

    def _get_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        return headers

    async def count_tokens(
        self,
        contents: list[dict[str, Any]],
        system_instruction: str | None = None,
        model: str | None = None,
    ) -> int:
        """
        Calls Gemini's Count Tokens API (models/{model}:countTokens)
        to calculate pre-flight prompt token usage accurately.
        Falls back to conservative character heuristic if the endpoint is unreachable.
        """
        target_model = model or self.model
        url = f"{self.base_url}/models/{target_model}:countTokens"

        if system_instruction:
            payload: dict[str, Any] = {
                "generateContentRequest": {
                    "model": f"models/{target_model}",
                    "contents": contents,
                    "systemInstruction": {
                        "parts": [{"text": system_instruction}]
                    },
                }
            }
        else:
            payload = {"contents": contents}

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                res = await client.post(url, json=payload, headers=self._get_headers())
                if res.status_code == 200:
                    data = res.json()
                    return int(data.get("totalTokens", 0))
                logger.warning(
                    "Gemini countTokens returned HTTP %s: %s; using conservative estimate",
                    res.status_code,
                    res.text[:200],
                )
        except Exception as exc:
            logger.warning("Gemini countTokens failed (%s); using conservative estimate", exc)

        # Fallback conservative token estimation (1 token ≈ 3.2 chars + 50 overhead)
        total_chars = 0
        if system_instruction:
            total_chars += len(system_instruction)
        for c in contents:
            for p in c.get("parts", []):
                total_chars += len(p.get("text", ""))
        return max(50, total_chars // 3 + 50)

    async def generate_content(
        self,
        contents: list[dict[str, Any]],
        system_instruction: str | None = None,
        max_output_tokens: int = 200,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> GeminiResponse:
        """
        Executes generateContent against Gemini with structured system_instruction,
        usageMetadata extraction, and failure taxonomy enforcement.
        """
        target_model = model or self.model
        url = f"{self.base_url}/models/{target_model}:generateContent"

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }
        if system_instruction:
            payload["system_instruction"] = {
                "parts": [{"text": system_instruction}]
            }

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                res = await client.post(url, json=payload, headers=self._get_headers())
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.error("Gemini upstream call timed out or network dropped: %s", exc)
            raise GeminiTimeoutError(
                f"Upstream provider connection timed out after {self.timeout_seconds}s"
            ) from exc
        except Exception as exc:
            logger.error("Unexpected client error contacting Gemini: %s", exc)
            raise GeminiTimeoutError(f"Unexpected transport failure: {exc}") from exc

        provider_request_id = res.headers.get("x-goog-request-id") or res.headers.get("request-id")

        if res.status_code == 200:
            data = res.json()

            # Parse usageMetadata
            usage_data = data.get("usageMetadata", {})
            prompt_tokens = usage_data.get("promptTokenCount", 0)
            completion_tokens = usage_data.get("candidatesTokenCount", 0)
            total_tokens = usage_data.get("totalTokenCount", prompt_tokens + completion_tokens)
            usage = GeminiUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )

            # Parse candidate text and finish reason
            candidates = data.get("candidates", [])
            if not candidates:
                raise GeminiDefiniteError("Provider returned 200 OK but with zero candidates", status_code=200)

            first_candidate = candidates[0]
            finish_reason = first_candidate.get("finishReason", "STOP")
            parts = first_candidate.get("content", {}).get("parts", [])
            output_text = "".join(p.get("text", "") for p in parts if "text" in p)

            return GeminiResponse(
                text=output_text,
                usage=usage,
                model_id=target_model,
                provider_request_id=provider_request_id,
                finish_reason=finish_reason,
            )

        # Provider errors (4xx / 5xx)
        error_msg = f"Gemini API returned status {res.status_code}: {res.text[:300]}"
        logger.error(error_msg)
        raise GeminiDefiniteError(error_msg, status_code=res.status_code)
