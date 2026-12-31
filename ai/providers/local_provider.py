from __future__ import annotations

import json
from typing import Iterator, Optional

import httpx
import requests

from google.genai import types

from ai.providers.base import LanguageModelProvider, ProviderError, ProviderRateLimitError, ProviderResponseError
from config.constants import (
    LOCAL_STREAM_CONNECT_TIMEOUT_SECONDS,
    LOCAL_STREAM_POOL_TIMEOUT_SECONDS,
    LOCAL_STREAM_WRITE_TIMEOUT_SECONDS,
)
from config.logger import logger


def parse_sse_line(line: str) -> tuple[bool, str]:
    line = line.strip()
    if not line.startswith("data:"):
        return False, ""
    data = line[5:].strip()
    if not data:
        return False, ""
    if data == "[DONE]":
        return True, ""
    try:
        obj = json.loads(data)
    except ValueError:
        logger.debug("Local stream: baris SSE bukan JSON, dilewati.")
        return False, ""
    if not isinstance(obj, dict):
        return False, ""
    if obj.get("error"):
        raise ProviderError(f"Local model server error di tengah stream: {obj['error']}")
    try:
        content = obj["choices"][0]["delta"].get("content")
    except (KeyError, IndexError, TypeError, AttributeError):
        return False, ""
    return False, content if isinstance(content, str) else ""


class LocalProvider(LanguageModelProvider):
    """Provider untuk local LLM server bergaya OpenAI Chat Completions (LM Studio, dll)."""

    def __init__(
        self,
        system_prompt: str,
        model_name: str,
        base_url: str = "http://localhost:1234/v1",
        timeout: float = 120.0,
        temperature: float = 0.85,
        frequency_penalty: float = 0.4,
        presence_penalty: float = 0.4,
        max_tokens: Optional[int] = None,
    ):
        self._base_system_prompt = system_prompt
        self._system_prompt = system_prompt
        self._model_name = model_name
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._base_temperature = temperature
        self._temperature = temperature
        self._frequency_penalty = frequency_penalty
        self._presence_penalty = presence_penalty
        self._max_tokens = max_tokens if (max_tokens and max_tokens > 0) else None

    def set_nsfw_mode(self, enabled: bool, nsfw_system_prompt: Optional[str] = None) -> None:
        """Hot-swap system prompt & temperature pada Local LLM saat toggle NSFW 18+ berubah."""
        if enabled and nsfw_system_prompt:
            self._system_prompt = nsfw_system_prompt
            self._temperature = max(self._base_temperature, 0.92)
        else:
            self._system_prompt = self._base_system_prompt
            self._temperature = self._base_temperature

    def _build_payload(self, contents: list[types.Content]) -> dict:
        messages = [{"role": "system", "content": self._system_prompt}]
        for content in contents:
            role = "assistant" if content.role == "model" else "user"
            text = content.parts[0].text if content.parts else ""
            messages.append({"role": role, "content": text})

        payload = {
            "model": self._model_name,
            "messages": messages,
            "temperature": self._temperature,
            "frequency_penalty": self._frequency_penalty,
            "presence_penalty": self._presence_penalty,
        }
        if self._max_tokens is not None:
            payload["max_tokens"] = self._max_tokens
        return payload

    def generate(self, contents: list[types.Content]) -> str:
        payload = self._build_payload(contents)

        try:
            response = requests.post(
                f"{self._base_url}/chat/completions",
                json=payload,
                timeout=self._timeout,
            )
        except requests.exceptions.ConnectionError as e:
            raise ProviderError(
                "Tidak bisa terhubung ke local model server. Pastikan LM Studio "
                "(atau server lokal lain) sedang berjalan dan server-nya sudah "
                "di-start."
            ) from e
        except requests.exceptions.Timeout as e:
            raise ProviderError("Local model server tidak merespons (timeout).") from e
        except requests.exceptions.RequestException as e:
            raise ProviderError(str(e)) from e

        if response.status_code == 429:
            raise ProviderRateLimitError(f"Local model server rate limit: {response.text}")
        if response.status_code >= 400:
            raise ProviderError(f"Local model server error {response.status_code}: {response.text}")

        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as e:
            logger.warning("Local provider: format respons tak terduga: {}", e)
            raise ProviderResponseError(f"Local model server mengembalikan format tak terduga: {e}") from e

        if not text:
            raise ProviderResponseError("Local model server mengembalikan balasan kosong.")

        return text

    def stream_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            connect=LOCAL_STREAM_CONNECT_TIMEOUT_SECONDS,
            read=self._timeout,
            write=LOCAL_STREAM_WRITE_TIMEOUT_SECONDS,
            pool=LOCAL_STREAM_POOL_TIMEOUT_SECONDS,
        )

    def stream(self, contents: list[types.Content]) -> Iterator[str]:
        payload = self._build_payload(contents)
        payload["stream"] = True
        produced = False

        try:
            with httpx.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                json=payload,
                timeout=self.stream_timeout(),
            ) as response:
                if response.status_code == 429:
                    body = response.read().decode("utf-8", errors="replace")
                    raise ProviderRateLimitError(f"Local model server rate limit: {body}")
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", errors="replace")
                    raise ProviderError(f"Local model server error {response.status_code}: {body}")

                for line in response.iter_lines():
                    done, delta = parse_sse_line(line)
                    if done:
                        break
                    if delta:
                        produced = True
                        yield delta
        except httpx.ConnectError as e:
            raise ProviderError(
                "Tidak bisa terhubung ke local model server. Pastikan LM Studio "
                "(atau server lokal lain) sedang berjalan dan server-nya sudah "
                "di-start."
            ) from e
        except httpx.TimeoutException as e:
            if produced:
                raise ProviderError(
                    "Local model server berhenti mengirim data di tengah balasan (idle timeout)."
                ) from e
            raise ProviderError("Local model server tidak merespons (timeout).") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"Koneksi ke local model server terputus: {e}") from e

        if not produced:
            raise ProviderResponseError("Local model server mengembalikan balasan kosong.")
