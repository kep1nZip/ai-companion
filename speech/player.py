from __future__ import annotations

import numpy as np
import sounddevice as sd

from config.logger import logger


class AudioPlayer:
    """Cuma memutar audio PCM. Tidak tahu Gemini, TTS, atau recording."""

    def play(self, pcm_data: bytes, samplerate: int, channels: int = 1) -> None:
        audio = np.frombuffer(pcm_data, dtype=np.int16)
        if channels > 1:
            audio = audio.reshape(-1, channels)

        logger.info("Playback started.")
        sd.play(audio, samplerate=samplerate)
        sd.wait()
        logger.info("Playback completed.")

    def stop(self) -> None:
        """Hentikan playback yang sedang berjalan (aman dipanggil dari thread
        lain; `sd.wait()` di `play()` ikut kembali). Tidak error bila idle."""
        try:
            sd.stop()
        except Exception as e:
            logger.warning("AudioPlayer.stop gagal: {}", e)