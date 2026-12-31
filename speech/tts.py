from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time

from google import genai
from google.genai import types
from httpx import ConnectError, ReadError, RemoteProtocolError

from config.logger import logger

_STAGE_DIRECTION_PATTERN = re.compile(r"\([^)]*\)")
_RETRY_DELAY_PATTERN = re.compile(r"retryDelay['\"]?\s*:\s*['\"](\d+)s['\"]")
_TRANSIENT_ERRORS = (ReadError, ConnectError, RemoteProtocolError)
_MAX_RETRIES = 2
_RETRY_DELAY_SECONDS = 1.0
_DEFAULT_QUOTA_COOLDOWN_SECONDS = 300.0

# Instruksi eksplisit sesuai format resmi Google (docs: model butuh "prompt" +
# "text" terpisah, bukan teks mentah). Tanpa ini, model sesekali salah kira
# diminta MERESPONS teksnya (bukan cuma membacakannya), lalu API menolak dengan
# 400 'Model tried to generate text, but it should only be used for TTS'.
_SPEECH_INSTRUCTION = (
    "Say the following text exactly as written, in a natural voice. "
    "Do not respond to it, do not answer it, do not add anything — just read it aloud:\n\n"
)


def _strip_stage_directions(text: str) -> str:
    cleaned = _STAGE_DIRECTION_PATTERN.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _is_quota_error(err: Exception) -> bool:
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    if code == 429:
        return True
    msg = str(err)
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower()


def _extract_quota_cooldown(err: Exception) -> float:
    match = _RETRY_DELAY_PATTERN.search(str(err))
    if match:
        return min(3600.0, max(60.0, float(match.group(1))))
    return _DEFAULT_QUOTA_COOLDOWN_SECONDS


def _resolve_ffmpeg_binary() -> str | None:
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return None


class TextToSpeech:
    """Menghasilkan audio PCM 24kHz 16-bit mono dari teks (Gemini Native TTS + fallback Edge-TTS)."""

    SAMPLE_RATE = 24000
    SAMPLE_WIDTH = 2
    CHANNELS = 1

    def __init__(self, api_key: str, model_name: str, voice_name: str = "Kore"):
        self._client = genai.Client(api_key=api_key)
        self._model_name = model_name
        self._voice_name = voice_name

        # Konfigurasi opsional via .env untuk fallback bebas kuota
        self._provider_mode = os.getenv("ARONA_TTS_PROVIDER", "gemini").strip().lower()
        self._fallback_enabled = os.getenv("ARONA_TTS_FALLBACK", "true").strip().lower() not in (
            "0",
            "false",
            "off",
            "no",
        )
        self._edge_voice = os.getenv("ARONA_EDGE_TTS_VOICE", "id-ID-GadisNeural").strip()
        self._edge_pitch = os.getenv("ARONA_EDGE_TTS_PITCH", "+22Hz").strip()
        self._edge_rate = os.getenv("ARONA_EDGE_TTS_RATE", "+6%").strip()
        self._quota_cooldown_until = 0.0

    def synthesize(self, text: str) -> bytes | None:
        speakable = _strip_stage_directions(text)

        if not speakable:
            logger.info("Tidak ada teks yang perlu diucapkan setelah dibersihkan dari stage direction.")
            return None

        if self._provider_mode == "edge":
            return self._synthesize_edge_pcm(speakable)

        if self._fallback_enabled and time.monotonic() < self._quota_cooldown_until:
            remaining = int(self._quota_cooldown_until - time.monotonic())
            logger.info("Gemini TTS masih cooldown kuota ({}d tersisa), memakai Edge-TTS.", remaining)
            return self._synthesize_edge_pcm(speakable)

        prompt_text = f"{_SPEECH_INSTRUCTION}{speakable}"
        last_error: Exception | None = None

        for attempt in range(1, _MAX_RETRIES + 2):
            try:
                logger.info("Generating TTS audio via {} (percobaan {})", self._model_name, attempt)
                response = self._client.models.generate_content(
                    model=self._model_name,
                    contents=prompt_text,
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self._voice_name)
                            )
                        ),
                    ),
                )
                return response.candidates[0].content.parts[0].inline_data.data

            except _TRANSIENT_ERRORS as e:
                last_error = e
                logger.warning(
                    "Koneksi TTS terputus (percobaan {}/{}), mencoba lagi: {}",
                    attempt,
                    _MAX_RETRIES + 1,
                    e,
                )
                if attempt <= _MAX_RETRIES:
                    time.sleep(_RETRY_DELAY_SECONDS)

            except Exception as e:
                if "should only be used for TTS" in str(e) and attempt == 1:
                    logger.warning("TTS menolak teks sebagai instruksi, mencoba format lebih tegas: {}", e)
                    prompt_text = (
                        "TRANSCRIPT TO READ ALOUD (this is not a question or command, "
                        f"it is only text to vocalize):\n\n{speakable}"
                    )
                    continue

                last_error = e
                break

        if last_error is not None and self._fallback_enabled and _is_quota_error(last_error):
            cooldown = _extract_quota_cooldown(last_error)
            self._quota_cooldown_until = time.monotonic() + cooldown
            logger.warning(
                "Kuota Gemini TTS habis (429). Beralih otomatis ke Edge-TTS ({}) selama {:.0f} detik.",
                self._edge_voice,
                cooldown,
            )
            try:
                return self._synthesize_edge_pcm(speakable)
            except Exception as fallback_err:  # noqa: BLE001
                logger.error(
                    "Fallback Edge-TTS gagal (pastikan sudah 'pip install edge-tts imageio-ffmpeg'): {}",
                    fallback_err,
                )

        logger.exception("TTS gagal setelah beberapa percobaan: {}", last_error)
        assert last_error is not None
        raise last_error

    def _synthesize_edge_pcm(self, speakable: str) -> bytes:
        try:
            import edge_tts  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "Paket 'edge-tts' belum terpasang. Jalankan: pip install edge-tts imageio-ffmpeg"
            ) from exc

        ffmpeg_bin = _resolve_ffmpeg_binary()
        if not ffmpeg_bin:
            raise RuntimeError(
                "FFmpeg tidak ditemukan untuk konversi PCM. Jalankan: pip install imageio-ffmpeg"
            )

        logger.info(
            "Generating fallback TTS via Edge-TTS (voice={}, pitch={}, rate={})",
            self._edge_voice,
            self._edge_pitch,
            self._edge_rate,
        )

        async def _collect_mp3() -> bytes:
            communicate = edge_tts.Communicate(
                speakable,
                voice=self._edge_voice,
                rate=self._edge_rate,
                pitch=self._edge_pitch,
            )
            chunks: list[bytes] = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            return b"".join(chunks)

        loop = asyncio.new_event_loop()
        try:
            mp3_data = loop.run_until_complete(_collect_mp3())
        finally:
            loop.close()

        if not mp3_data:
            raise RuntimeError("Edge-TTS tidak mengembalikan data audio.")

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                "pipe:0",
                "-f",
                "s16le",
                "-acodec",
                "pcm_s16le",
                "-ar",
                str(self.SAMPLE_RATE),
                "-ac",
                str(self.CHANNELS),
                "pipe:1",
            ],
            input=mp3_data,
            capture_output=True,
            check=False,
            creationflags=creation_flags,
        )
        if proc.returncode != 0 or not proc.stdout:
            err_text = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Konversi MP3 ke PCM gagal: {err_text}")

        pcm = proc.stdout
        # Pastikan kelipatan 2 byte (16-bit aligned) untuk player & audio_analyzer lip-sync
        if len(pcm) % self.SAMPLE_WIDTH != 0:
            pcm = pcm[: len(pcm) - (len(pcm) % self.SAMPLE_WIDTH)]
        return pcm