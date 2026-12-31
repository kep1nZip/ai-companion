from __future__ import annotations

from typing import Iterator, Optional

from google import genai
from google.genai import types

from config.logger import logger


def _build_unrestricted_safety_settings() -> list[types.SafetySetting]:
    categories = (
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
    )
    settings: list[types.SafetySetting] = []
    for cat_name in categories:
        try:
            cat = getattr(types.HarmCategory, cat_name, cat_name)
            thresh = getattr(types.HarmBlockThreshold, "BLOCK_NONE", "BLOCK_NONE")
            settings.append(types.SafetySetting(category=cat, threshold=thresh))
        except Exception:  # noqa: BLE001
            continue
    return settings


class GeminiResponseError(Exception):
    """Terjadi saat Gemini mengembalikan balasan kosong/tidak valid (mis. diblokir
    safety filter, atau tidak ada text part sama sekali)."""


class GeminiClient:
    """Mengirim permintaan ke Gemini API dan mengembalikan respons teks."""

    def __init__(self, api_key: str, model_name: str, system_prompt: str, temperature: Optional[float] = None):
        self._client = genai.Client(api_key=api_key)
        self._model_name = model_name
        self._base_system_prompt = system_prompt
        self._base_temperature = temperature

        config_kwargs: dict = {"system_instruction": system_prompt}
        if temperature is not None:
            config_kwargs["temperature"] = temperature
        self._default_config = types.GenerateContentConfig(**config_kwargs)
        self._config = self._default_config

    def set_nsfw_mode(self, enabled: bool, nsfw_system_prompt: Optional[str] = None) -> None:
        """Hot-swap system_instruction & safety_settings saat toggle NSFW 18+ berubah."""
        if not enabled:
            self._config = self._default_config
            return

        kwargs: dict = {
            "system_instruction": nsfw_system_prompt or self._base_system_prompt,
            "temperature": self._base_temperature if self._base_temperature is not None else 0.95,
        }
        safety = _build_unrestricted_safety_settings()
        if safety:
            kwargs["safety_settings"] = safety
        self._config = types.GenerateContentConfig(**kwargs)

    def send(self, contents: list[types.Content]) -> str:
        response = self._client.models.generate_content(
            model=self._model_name,
            contents=contents,
            config=self._config,
        )

        text = response.text

        if not text:
            finish_reason = None
            try:
                finish_reason = response.candidates[0].finish_reason
            except Exception:
                pass

            logger.error("Gemini mengembalikan balasan kosong. finish_reason={}", finish_reason)
            raise GeminiResponseError(
                f"Gemini tidak memberikan balasan teks (finish_reason={finish_reason})"
            )

        return text

    def send_stream(self, contents: list[types.Content]) -> Iterator[str]:
        produced = False
        last_finish_reason = None
        for chunk in self._client.models.generate_content_stream(
            model=self._model_name,
            contents=contents,
            config=self._config,
        ):
            try:
                last_finish_reason = chunk.candidates[0].finish_reason
            except (AttributeError, IndexError, TypeError):
                pass
            text = chunk.text
            if text:
                produced = True
                yield text

        if not produced:
            logger.error("Gemini stream selesai tanpa teks. finish_reason={}", last_finish_reason)
            raise GeminiResponseError(
                f"Gemini tidak memberikan balasan teks (finish_reason={last_finish_reason})"
            )
