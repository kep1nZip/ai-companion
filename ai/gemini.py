from __future__ import annotations

from typing import Iterator, Optional

from google import genai
from google.genai import types

from config.logger import logger


class GeminiResponseError(Exception):
    """Terjadi saat Gemini mengembalikan balasan kosong/tidak valid (mis. diblokir
    safety filter, atau tidak ada text part sama sekali)."""


class GeminiClient:
    """Mengirim permintaan ke Gemini API dan mengembalikan respons teks.
    Class ini mengelola konfigurasi model serta menerjemahkan respons
    kosong dari Gemini menjadi `GeminiResponseError`.
    """

    def __init__(self, api_key: str, model_name: str, system_prompt: str, temperature: Optional[float] = None):
        self._client = genai.Client(api_key=api_key)
        self._model_name = model_name
        # v2.2 §9/§10: `temperature` OPSIONAL (default None) — dipakai supaya
        # GeminiClient/GeminiProvider bisa di-reuse untuk Memory Extraction
        # (yang butuh temperature=0.0, deterministic, lihat v2.2 §13
        # "factuality + conservative extraction") TANPA mengubah perilaku
        # chat utama sama sekali. Kalau None (default, dipakai chat utama
        # apa adanya), `types.GenerateContentConfig` dibangun TANPA field
        # temperature — BYTE-IDENTICAL dengan konstruksi sebelum v2.2.
        config_kwargs = {"system_instruction": system_prompt}
        if temperature is not None:
            config_kwargs["temperature"] = temperature
        self._config = types.GenerateContentConfig(**config_kwargs)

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
        """v4.0 — versi streaming `send()`: menghasilkan potongan teks tak
        kosong dari `generate_content_stream`. Config/model/system prompt
        SAMA persis dengan `send()`. Bila stream selesai tanpa teks sama
        sekali -> GeminiResponseError (kontrak sama dengan `send()`)."""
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