from __future__ import annotations

from pathlib import Path

from config.logger import logger


class MemoryAdminError(Exception):
    """Cadangan atau penghapusan memori gagal (pesan aman untuk ditampilkan)."""


class MemoryAdminService:
    """v4.10 — SATU-SATUNYA jalur GUI untuk menghapus seluruh memori. Sengaja
    TERPISAH dari `MemoryService`/halaman Memory yang tetap read-only (kebijakan
    v1.1). Urutan wajib: cadangan dulu; bila cadangan gagal, TIDAK ada yang dihapus.
    Hanya memanggil Companion (orkestrator tunggal) — tanpa SQL sendiri."""

    def __init__(self, companion, backup_dir: Path):
        self._companion = companion
        self._backup_dir = Path(backup_dir)

    @property
    def backup_dir(self) -> Path:
        return self._backup_dir

    def backup_and_clear(self) -> Path:
        try:
            backup_path = self._companion.backup_memories(self._backup_dir)
        except Exception as e:  # noqa: BLE001
            logger.warning("Hapus memori dibatalkan: cadangan gagal: {}", e)
            raise MemoryAdminError("Cadangan gagal, jadi tidak ada memori yang dihapus.") from e
        try:
            self._companion.clear_memories()
        except Exception as e:  # noqa: BLE001
            logger.warning("Hapus memori gagal: {}", e)
            raise MemoryAdminError(f"Penghapusan gagal. Cadangan tersimpan di {backup_path.name}.") from e
        logger.warning("Seluruh memori dihapus lewat GUI; cadangan: {}", backup_path.name)
        return backup_path