from __future__ import annotations

import time
from typing import Iterator, Optional

from google.genai import types
from google.genai.errors import ClientError, ServerError

from ai.gemini import GeminiClient, GeminiResponseError
from ai.providers.base import LanguageModelProvider, ProviderError, ProviderRateLimitError, ProviderResponseError
from config.logger import logger

_TRANSIENT_RETRY_ATTEMPTS = 2
_TRANSIENT_RETRY_BACKOFF_SECONDS = 1.5


class GeminiProvider(LanguageModelProvider):
    """Adapter di atas GeminiClient dengan penerjemahan exception provider-agnostic."""

    def __init__(self, api_key: str, model_name: str, system_prompt: str, temperature: Optional[float] = None):
        self._client = GeminiClient(
            api_key=api_key, model_name=model_name, system_prompt=system_prompt, temperature=temperature
        )

    def set_nsfw_mode(self, enabled: bool, nsfw_system_prompt: Optional[str] = None) -> None:
        self._client.set_nsfw_mode(enabled, nsfw_system_prompt=nsfw_system_prompt)

    def generate(self, contents: list[types.Content]) -> str:
        for attempt in range(1, _TRANSIENT_RETRY_ATTEMPTS + 1):
            try:
                return self._client.send(contents)
            except GeminiResponseError as e:
                raise ProviderResponseError(str(e)) from e
            except ClientError as e:
                if "429" in str(e):
                    raise ProviderRateLimitError(str(e)) from e
                raise ProviderError(str(e)) from e
            except ServerError as e:
                if attempt < _TRANSIENT_RETRY_ATTEMPTS:
                    wait_seconds = _TRANSIENT_RETRY_BACKOFF_SECONDS * attempt
                    logger.warning(
                        "Gemini ServerError (percobaan {}/{}), retry dalam {}s: {}",
                        attempt, _TRANSIENT_RETRY_ATTEMPTS, wait_seconds, e,
                    )
                    time.sleep(wait_seconds)
                    continue
                logger.error("Gemini ServerError setelah {} percobaan, menyerah: {}", _TRANSIENT_RETRY_ATTEMPTS, e)
                raise ProviderError(f"Gemini sedang mengalami gangguan sementara (server error): {e}") from e

    def stream(self, contents: list[types.Content]) -> Iterator[str]:
        for attempt in range(1, _TRANSIENT_RETRY_ATTEMPTS + 1):
            produced = False
            try:
                for delta in self._client.send_stream(contents):
                    produced = True
                    yield delta
                return
            except GeminiResponseError as e:
                raise ProviderResponseError(str(e)) from e
            except ClientError as e:
                if "429" in str(e):
                    raise ProviderRateLimitError(str(e)) from e
                raise ProviderError(str(e)) from e
            except ServerError as e:
                if produced:
                    logger.error("Gemini ServerError di tengah stream: {}", e)
                    raise ProviderError(f"Koneksi Gemini terputus di tengah balasan (server error): {e}") from e
                if attempt < _TRANSIENT_RETRY_ATTEMPTS:
                    wait_seconds = _TRANSIENT_RETRY_BACKOFF_SECONDS * attempt
                    logger.warning(
                        "Gemini ServerError saat membuka stream (percobaan {}/{}), retry dalam {}s: {}",
                        attempt, _TRANSIENT_RETRY_ATTEMPTS, wait_seconds, e,
                    )
                    time.sleep(wait_seconds)
                    continue
                logger.error("Gemini ServerError setelah {} percobaan, menyerah: {}", _TRANSIENT_RETRY_ATTEMPTS, e)
                raise ProviderError(f"Gemini sedang mengalami gangguan sementara (server error): {e}") from e
