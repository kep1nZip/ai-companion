from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from avatar.audio_analyzer import AudioAnalyzer
from avatar.mouth_mapper import MouthMapper
from config.logger import logger


class LipSyncCoordinator:
    """Koordinator lip sync. Menerima audio, minta amplitude ke AudioAnalyzer, petakan
    lewat MouthMapper, lalu update AvatarManager lewat callback. TIDAK PERNAH memanggil
    VTubeStudioClient secara langsung — itu domain AvatarManager."""

    def __init__(
        self,
        audio_analyzer: AudioAnalyzer,
        mouth_mapper: MouthMapper,
        on_mouth_update: Callable[[float], Awaitable[None]],
    ):
        self._analyzer = audio_analyzer
        self._mapper = mouth_mapper
        self._on_mouth_update = on_mouth_update
        self._current: asyncio.Task | None = None

    async def stop(self) -> None:
        """v4.5: hentikan animasi yang berjalan dan pastikan mulut tertutup (0.0).
        Aman dipanggil kapan saja (suara selesai, di-mute, atau tak ada animasi)."""
        task = self._current
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001 — CancelledError / galat animasi sudah ditangani di animate()
                pass
        await self._close_mouth()

    async def _close_mouth(self) -> None:
        try:
            await self._on_mouth_update(0.0)
        except Exception as e:  # noqa: BLE001
            logger.debug("Menutup mulut avatar gagal: {}", e)

    async def animate(self, pcm_data: bytes, samplerate: int) -> None:
        previous = self._current
        me = asyncio.current_task()
        if previous is not None and previous is not me and not previous.done():
            previous.cancel()  # animasi baru menggantikan yang lama (tak ada dua loop menimpa mulut)
        self._current = me
        logger.info("Lip Sync Started")

        try:
            amplitudes, window_seconds = self._analyzer.analyze(pcm_data, samplerate)
        except Exception as e:
            logger.warning("Lip Sync analysis failed, avatar mouth stays idle: {}", e)
            return

        try:
            for amplitude in amplitudes:
                mouth_value = self._mapper.map(amplitude)
                await self._on_mouth_update(mouth_value)
                await asyncio.sleep(window_seconds)
        except Exception as e:
            logger.warning("Lip Sync loop failed: {}", e)
        finally:
            if self._current is me:  # bila digantikan animasi baru, JANGAN tutup mulutnya
                await self._close_mouth()  # tutup mulut di akhir / saat dibatalkan
                self._current = None
            logger.info("Lip Sync Finished")