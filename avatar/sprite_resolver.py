from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from avatar.expression import Expression
from config.logger import logger

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_MIN_BYTES = 33          # signature (8) + chunk IHDR lengkap (25)
_PNG_MAX_DIMENSION = 16384


@dataclass(frozen=True)
class SpriteSelection:
    """Hasil satu pemilihan sprite. `path` None = tidak ada PNG valid (panel
    harus tersembunyi). `changed` False = sama persis dengan pilihan sebelumnya
    (tak perlu memuat ulang gambar)."""

    path: Optional[Path]
    expression: str
    mouth_open: bool
    changed: bool


def is_valid_png(path: Path) -> bool:
    """Pemeriksaan ringan tanpa Qt: berkas biasa, tidak kosong, signature PNG
    dan chunk IHDR masuk akal. TIDAK pernah melempar exception."""
    try:
        if not path.is_file():
            return False
        if path.stat().st_size < _PNG_MIN_BYTES:
            return False
        with open(path, "rb") as fh:
            head = fh.read(_PNG_MIN_BYTES)
    except OSError:
        return False
    if len(head) < _PNG_MIN_BYTES or head[:8] != _PNG_SIGNATURE or head[12:16] != b"IHDR":
        return False
    width = int.from_bytes(head[16:20], "big")
    height = int.from_bytes(head[20:24], "big")
    return 0 < width <= _PNG_MAX_DIMENSION and 0 < height <= _PNG_MAX_DIMENSION


def _expression_name(expression: Union[Expression, str, None]) -> str:
    if isinstance(expression, Expression):
        return expression.value
    if isinstance(expression, str):
        name = expression.strip().lower()
        if name in {e.value for e in Expression}:
            return name
    return Expression.NEUTRAL.value


class SpriteResolver:
    """Pemilih sprite PNG murni (nol import PySide6). Urutan fallback untuk
    (ekspresi, mulut): <ekspresi>_<mulut>.png -> neutral_<mulut>.png ->
    neutral_closed.png -> None. Berkas hilang/0-byte/korup dilewati diam-diam."""

    def __init__(self, assets_dir: Union[str, Path]):
        self._dir = Path(assets_dir)
        self._valid_cache: dict[Path, tuple[int, int, bool]] = {}
        self._last: Optional[tuple[Optional[Path], str, bool]] = None

    @property
    def assets_dir(self) -> Path:
        return self._dir

    def reset(self) -> None:
        """Lupakan pilihan terakhir & cache validasi (mis. folder aset diisi ulang)."""
        self._valid_cache.clear()
        self._last = None

    def _is_valid(self, path: Path) -> bool:
        try:
            st = path.stat()
            key = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._valid_cache.pop(path, None)
            return False
        cached = self._valid_cache.get(path)
        if cached is not None and (cached[0], cached[1]) == key:
            return cached[2]
        ok = is_valid_png(path)
        if not ok:
            logger.debug("Sprite avatar tidak valid, dilewati: {}", path.name)
        self._valid_cache[path] = (key[0], key[1], ok)
        return ok

    def candidates(self, expression: Union[Expression, str, None], mouth_open: bool) -> list[Path]:
        name = _expression_name(expression)
        mouth = "open" if mouth_open else "closed"
        chain = [f"{name}_{mouth}.png", f"neutral_{mouth}.png", "neutral_closed.png"]
        seen: list[Path] = []
        for fname in chain:
            p = self._dir / fname
            if p not in seen:
                seen.append(p)
        return seen

    def find(self, expression: Union[Expression, str, None], mouth_open: bool) -> Optional[Path]:
        for path in self.candidates(expression, mouth_open):
            if self._is_valid(path):
                return path
        return None

    def resolve(self, expression: Union[Expression, str, None], mouth_open: bool) -> SpriteSelection:
        name = _expression_name(expression)
        mouth_open = bool(mouth_open)
        path = self.find(name, mouth_open)
        state = (path, name, mouth_open)
        changed = self._last is None or self._last[0] != path
        self._last = state
        return SpriteSelection(path=path, expression=name, mouth_open=mouth_open, changed=changed)