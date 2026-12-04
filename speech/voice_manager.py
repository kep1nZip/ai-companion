from __future__ import annotations

from enum import Enum
from typing import Callable, Optional

from automation import TurnActionOutcome

from ai.companion import Companion, RateLimitError, CompanionError
from speech.recorder import Recorder
from speech.whisper import SpeechToText
from speech.tts import TextToSpeech
from speech.player import AudioPlayer
from config.logger import logger


class VoiceState(Enum):
    IDLE = "Ready"
    RECORDING = "Listening..."
    TRANSCRIBING = "Transcribing..."
    THINKING = "Thinking..."
    SPEAKING = "Speaking..."


class VoiceError(Exception):
    """Error umum di pipeline voice. Tidak pernah membuat aplikasi crash."""


class VoiceManager:
    """Koordinator lengkap pipeline suara. GUI HANYA boleh bicara ke class ini,
    tidak boleh memanggil Recorder/STT/TTS/Player secara langsung."""

    def __init__(
        self,
        companion: Companion,
        api_key: str,
        stt_model_size: str,
        tts_model_name: str,
        voice_name: str = "Kore",
        on_state_change: Optional[Callable[[VoiceState], None]] = None,
        on_audio_ready: Optional[Callable[[bytes, int], None]] = None,   # BARU
        speech_enabled: bool = True,
        on_speech_stop: Optional[Callable[[], None]] = None,
    ):
        self._companion = companion
        self._recorder = Recorder()
        self._stt = SpeechToText(model_size=stt_model_size)
        self._tts = TextToSpeech(api_key=api_key, model_name=tts_model_name, voice_name=voice_name)
        self._player = AudioPlayer()
        self._state = VoiceState.IDLE
        self._on_state_change = on_state_change
        self._on_audio_ready = on_audio_ready   # BARU — VoiceManager TIDAK TAHU ini lip sync atau apa
        # v4.5: hook netral "suara berhenti / dibisukan" (mis. tutup mulut avatar).
        self._on_speech_stop = on_speech_stop
        # Mute suara bicara Arona. Hanya mematikan OUTPUT suara (TTS+playback);
        # teks chat, STT/mic, avatar reaction, dan Companion tidak terpengaruh.
        self._speech_enabled = speech_enabled

    @property
    def state(self) -> VoiceState:
        return self._state

    @property
    def speech_enabled(self) -> bool:
        return self._speech_enabled

    def set_speech_enabled(self, enabled: bool) -> None:
        """Nyalakan/matikan suara bicara Arona. Saat dimatikan, playback yang
        sedang berjalan langsung dihentikan."""
        self._speech_enabled = bool(enabled)
        logger.info("Speech output -> {}", "ON" if self._speech_enabled else "OFF (muted)")
        if not self._speech_enabled:
            self._player.stop()
            self._notify_speech_stop()

    def _notify_speech_stop(self) -> None:
        """v4.5: kabari pendengar bahwa suara selesai/berhenti. Tidak pernah melempar."""
        if self._on_speech_stop:
            try:
                self._on_speech_stop()
            except Exception as e:  # noqa: BLE001 — hook opsional, jangan ganggu alur suara
                logger.debug("Speech-stop hook gagal: {}", e)

    def set_state_listener(self, callback: Callable[[VoiceState], None]) -> None:
        self._on_state_change = callback

    def _set_state(self, state: VoiceState) -> None:
        self._state = state
        logger.info("Voice state -> {}", state.name)
        if self._on_state_change:
            self._on_state_change(state)

    def start_recording(self) -> None:
        self._recorder.start()
        self._set_state(VoiceState.RECORDING)

    def cancel_recording(self) -> None:
        self._recorder.stop()
        self._set_state(VoiceState.IDLE)
        logger.info("Recording cancelled by Teacher.")

    def _stop_and_transcribe(self) -> str:
        """Hentikan rekaman lalu STT. Dipakai bersama oleh jalur blocking dan
        jalur streaming (v4.5). Error -> VoiceError, state kembali IDLE."""
        audio, samplerate = self._recorder.stop()

        self._set_state(VoiceState.TRANSCRIBING)
        try:
            user_text = self._stt.transcribe(audio, samplerate)
        except Exception as e:
            self._set_state(VoiceState.IDLE)
            logger.exception("STT failed: {}", e)
            raise VoiceError("Arona tidak bisa mendengar dengan jelas...") from e

        if not user_text:
            self._set_state(VoiceState.IDLE)
            logger.warning("STT returned empty text.")
            raise VoiceError("Arona tidak menangkap suara apa pun, coba lagi ya.")

        logger.info("STT success: {}", user_text)
        return user_text

    def stop_recording_and_respond(self) -> tuple[str, str]:
        """Blocking. Jalankan di background thread dari sisi GUI.
        Return (teks_ucapan_teacher, balasan_arona)."""
        user_text = self._stop_and_transcribe()

        self._set_state(VoiceState.THINKING)
        try:
            reply = self._companion.chat(user_text)
        except RateLimitError as e:
            self._set_state(VoiceState.IDLE)
            raise VoiceError(
                "(Dark Blue Dripping Halo) Arona sedang lelah karena terlalu banyak berpikir..."
            ) from e
        except CompanionError as e:
            self._set_state(VoiceState.IDLE)
            raise VoiceError(f"(Eh?) Maaf, terjadi gangguan saat memproses pesan... Error: {e}") from e

        self._speak(reply)
        return user_text, reply

    def stop_recording_and_stream(
        self,
        on_transcript: Optional[Callable[[str], None]] = None,
        on_chunk: Optional[Callable[[str], None]] = None,
        on_reply: Optional[Callable[[str, Optional[TurnActionOutcome]], None]] = None,
    ) -> tuple[str, str]:
        """v4.5 — Blocking (background thread). Seperti `stop_recording_and_respond`
        tetapi memakai `Companion.chat_stream()`: `on_transcript(teks)` SEKALI setelah
        STT, `on_chunk(delta)` per potongan, lalu `on_reply(teks_bersih, outcome)` SEKALI
        setelah balasan lengkap & difinalisasi Companion (sebelum TTS, supaya bubble dan
        kartu aksi tidak menunggu suara). TTS hanya SEKALI pada teks bersih (tanpa tag
        aksi / catatan sistem). Kegagalan di tengah stream -> generator ditutup (Companion
        membatalkan giliran parsial) dan VoiceError dilempar."""
        user_text = self._stop_and_transcribe()
        if on_transcript:
            on_transcript(user_text)

        self._set_state(VoiceState.THINKING)
        parts: list[str] = []
        stream = None
        try:
            stream = self._companion.chat_stream(user_text)
            for delta in stream:
                parts.append(delta)
                if on_chunk:
                    on_chunk(delta)
        except RateLimitError as e:
            self._set_state(VoiceState.IDLE)
            raise VoiceError(
                "(Dark Blue Dripping Halo) Arona sedang lelah karena terlalu banyak berpikir..."
            ) from e
        except CompanionError as e:
            self._set_state(VoiceState.IDLE)
            raise VoiceError(f"(Eh?) Maaf, terjadi gangguan saat memproses pesan... Error: {e}") from e
        except BaseException:
            self._set_state(VoiceState.IDLE)
            raise
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as e:  # noqa: BLE001
                    logger.debug("Menutup stream voice gagal: {}", e)

        final_text = "".join(parts)
        consume = getattr(self._companion, "consume_turn_outcome", None)
        outcome = consume() if callable(consume) else None
        if outcome is not None and getattr(outcome, "clean_reply", ""):
            final_text = outcome.clean_reply

        if on_reply:
            on_reply(final_text, outcome)

        if final_text.strip():
            self._speak(final_text)
        else:
            self._set_state(VoiceState.IDLE)
        return user_text, final_text

    def speak(self, text: str) -> None:
        """Ucapkan teks apa pun lewat TTS+Player. Dipakai juga untuk balasan dari chat TEKS,
        bukan cuma dari alur voice. Tidak memanggil Companion/STT sama sekali."""
        self._speak(text)

    def _speak(self, text: str) -> None:
        if not self._speech_enabled:
            # Muted: lewati TTS (hemat kuota API) + playback. State dikembalikan
            # ke IDLE supaya alur voice (THINKING -> IDLE) dan GUI tidak menggantung.
            logger.info("Speech dimatikan — melewati TTS/playback.")
            self._set_state(VoiceState.IDLE)
            return
        self._set_state(VoiceState.SPEAKING)
        try:
            pcm = self._tts.synthesize(text)
            if pcm is None:
                logger.info("Melewati playback — tidak ada teks yang terucapkan.")
            elif not self._speech_enabled:
                # Di-mute SELAMA sintesis berjalan -> jangan putar hasilnya.
                logger.info("Speech dimatikan saat sintesis — playback dilewati.")
            else:
                if self._on_audio_ready:
                    try:
                        self._on_audio_ready(pcm, TextToSpeech.SAMPLE_RATE)
                    except Exception as e:
                        logger.warning("Audio-ready hook gagal, playback tetap lanjut: {}", e)

                self._player.play(pcm, samplerate=TextToSpeech.SAMPLE_RATE)
        except Exception as e:
            logger.exception("TTS/Playback failed: {}", e)
        finally:
            self._notify_speech_stop()
            self._set_state(VoiceState.IDLE)