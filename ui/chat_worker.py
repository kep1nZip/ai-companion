from __future__ import annotations

import time

from PySide6.QtCore import QThread, Signal

from ai.companion import Companion, RateLimitError, CompanionError
from config.constants import STREAM_UI_FLUSH_INTERVAL_SECONDS
from config.logger import logger


class ChatWorker(QThread):
    """Menjalankan Companion.chat_stream() di background thread — GUI TIDAK
    PERNAH memanggil companion di main thread (biar tidak freeze). Tidak ada
    logic AI di sini, cuma pass-through + error mapping ke Signal.

    v4.0: `chunk_received(str)` dipancarkan progresif (potongan yang datang
    sangat rapat digabung, lihat STREAM_UI_FLUSH_INTERVAL_SECONDS);
    `result_ready(str)` dipancarkan SEKALI di akhir dengan balasan LENGKAP.
    Signal dari satu thread sampai ke GUI berurutan, jadi semua chunk selalu
    diproses sebelum result_ready."""

    chunk_received = Signal(str)
    result_ready = Signal(str)
    error_occurred = Signal(str, bool)  # (pesan, is_rate_limit)

    def __init__(self, companion: Companion, user_input: str):
        super().__init__()
        self._companion = companion
        self._user_input = user_input

    def run(self) -> None:
        try:
            parts: list[str] = []
            pending: list[str] = []
            last_flush = 0.0

            for delta in self._companion.chat_stream(self._user_input):
                parts.append(delta)
                pending.append(delta)
                now = time.monotonic()
                if now - last_flush >= STREAM_UI_FLUSH_INTERVAL_SECONDS:
                    self.chunk_received.emit("".join(pending))
                    pending.clear()
                    last_flush = now

            if pending:
                self.chunk_received.emit("".join(pending))
            self.result_ready.emit("".join(parts))

        except RateLimitError:
            self.error_occurred.emit(
                "(Dark Blue Dripping Halo) Maaf, Arona sedang lelah karena "
                "terlalu banyak berpikir... Tolong tunggu sebentar lagi ya...",
                True,
            )

        except CompanionError as e:
            self.error_occurred.emit(
                f"(Eh?) Maaf, terjadi gangguan saat memproses pesan... Error: {e}", False
            )

        except Exception as e:  # noqa: BLE001 — jaring pengaman: input GUI tidak boleh macet
            logger.exception("ChatWorker: error tak terduga saat streaming: {}", e)
            self.error_occurred.emit(
                f"(Eh?) Maaf, terjadi gangguan saat memproses pesan... Error: {e}", False
            )