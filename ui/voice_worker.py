from __future__ import annotations

import time

from PySide6.QtCore import QThread, Signal

from config.constants import STREAM_UI_FLUSH_INTERVAL_SECONDS
from config.logger import logger
from speech.voice_manager import VoiceManager, VoiceError, VoiceState


class VoiceWorker(QThread):
    """Menjalankan pipeline voice (STT → Companion → TTS → Playback) via
    VoiceManager di background thread. GUI TIDAK PERNAH memanggil
    Recorder/SpeechToText/TextToSpeech/AudioPlayer langsung — semua lewat
    VoiceManager, worker ini cuma menjembatani ke Qt Signal."""

    state_changed = Signal(str)
    reply_ready = Signal(str, str)  # (user_text, reply_text)
    error_occurred = Signal(str)

    def __init__(self, voice_manager: VoiceManager):
        super().__init__()
        self._voice_manager = voice_manager
        self._voice_manager.set_state_listener(self._emit_state)

    def _emit_state(self, state: VoiceState) -> None:
        self.state_changed.emit(state.value)

    def run(self) -> None:
        try:
            user_text, reply = self._voice_manager.stop_recording_and_respond()
            self.reply_ready.emit(user_text, reply)

        except VoiceError as e:
            self.error_occurred.emit(str(e))

        except Exception as e:
            self.error_occurred.emit(f"Terjadi kesalahan tak terduga... {e}")

class VoiceStreamWorker(VoiceWorker):
    """v4.5 — Varian streaming dari VoiceWorker: STT -> `Companion.chat_stream()`
    (lewat `VoiceManager.stop_recording_and_stream`) -> TTS satu kali. Sinyal
    meniru ChatWorker: `transcribed_ready` lebih dulu, `chunk_received` progresif
    (digabung per STREAM_UI_FLUSH_INTERVAL_SECONDS), `reply_ready(teks bersih)`
    SEKALI, lalu `action_outcome` (hanya bila ada proposal/catatan blokir).
    Kegagalan sebelum transkrip -> `error_occurred`; sesudahnya -> `stream_aborted`.
    `VoiceWorker` lama tetap ada untuk VoicePage dan tes lama."""

    transcribed_ready = Signal(str)
    chunk_received = Signal(str)
    reply_ready = Signal(str)  # menimpa (str, str) milik kelas dasar: HANYA teks bersih
    action_outcome = Signal(object)
    stream_aborted = Signal(str)

    def __init__(self, voice_manager: VoiceManager):
        super().__init__(voice_manager)
        self._transcribed = False
        self._pending: list[str] = []
        self._last_flush = 0.0

    def _on_transcript(self, text: str) -> None:
        self._transcribed = True
        self.transcribed_ready.emit(text)

    def _on_chunk(self, delta: str) -> None:
        self._pending.append(delta)
        now = time.monotonic()
        if now - self._last_flush >= STREAM_UI_FLUSH_INTERVAL_SECONDS:
            self._flush()
            self._last_flush = now

    def _flush(self) -> None:
        if self._pending:
            self.chunk_received.emit("".join(self._pending))
            self._pending.clear()

    def _on_reply(self, final_text: str, outcome) -> None:
        self._flush()  # semua chunk sampai ke GUI sebelum reply_ready
        self.reply_ready.emit(final_text)
        if outcome is not None and (outcome.proposal is not None or outcome.notice):
            self.action_outcome.emit(outcome)

    def _fail(self, message: str) -> None:
        self._pending.clear()
        if self._transcribed:
            self.stream_aborted.emit(message)
        else:
            self.error_occurred.emit(message)

    def run(self) -> None:
        try:
            self._voice_manager.stop_recording_and_stream(
                on_transcript=self._on_transcript,
                on_chunk=self._on_chunk,
                on_reply=self._on_reply,
            )
        except VoiceError as e:
            self._fail(str(e))
        except Exception as e:  # noqa: BLE001 — jaring pengaman: mic/input GUI tidak boleh macet
            logger.exception("VoiceStreamWorker: error tak terduga: {}", e)
            self._fail(f"Terjadi kesalahan tak terduga... {e}")