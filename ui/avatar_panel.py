from __future__ import annotations

import math
import random
import time
from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from avatar.expression import Expression
from avatar.sprite_resolver import SpriteResolver
from config.constants import (
    AVATAR_BLINK_DURATION_SECONDS,
    AVATAR_BLINK_MAX_SECONDS,
    AVATAR_BLINK_MIN_SECONDS,
    AVATAR_IDLE_BOB_PIXELS,
    AVATAR_IDLE_INTERVAL_MS,
    AVATAR_MOUTH_OPEN_THRESHOLD,
)
from config.logger import logger

_MOUTH_STALE_SECONDS = 0.6   # tanpa update mulut selama ini -> mulut dipaksa tertutup
_PIXMAP_CACHE_MAX = 24


class AvatarPanel(QWidget):
    """Panel avatar 2D PNG di kolom kanan Chat. HANYA merender: pemilihan sprite
    (fallback, validasi, dedup) ada di avatar.sprite_resolver.SpriteResolver,
    pemetaan emosi -> ekspresi ada di avatar.expression. Panel menyembunyikan
    diri bila dimatikan atau tidak ada PNG valid, dan menghentikan timer idle
    saat tersembunyi/ditutup."""

    # v4.8: dipancarkan saat panel berganti aktif/tak-aktif (ada sprite valid & menyala)
    # supaya wadahnya (AvatarWindow) ikut tampil/sembunyi.
    active_changed = Signal(bool)

    def __init__(self, assets_dir: Union[str, Path], enabled: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("avatarPanel")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setMinimumWidth(220)
        self.setMaximumWidth(340)
        self.resize(280, 400)
        self._resolver = SpriteResolver(assets_dir)
        self._enabled = bool(enabled)
        self._expression: str = Expression.NEUTRAL.value
        self._mouth_open = False
        self._last_mouth_update = 0.0
        self._current_path: Optional[Path] = None
        self._pixmap_cache: dict[Path, QPixmap] = {}
        self._scaled_key: Optional[tuple] = None
        self._scaled: Optional[QPixmap] = None
        self._load_count = 0                 # berapa kali QPixmap benar-benar dibaca dari disk
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(AVATAR_BLINK_MIN_SECONDS, AVATAR_BLINK_MAX_SECONDS)
        self._timer = QTimer(self)
        self._timer.setInterval(AVATAR_IDLE_INTERVAL_MS)
        self._timer.timeout.connect(self._on_idle_tick)
        self._shut_down = False
        self._active: Optional[bool] = None   # belum ditentukan; _refresh() pertama memutuskan
        self._refresh()

    # ---------- status (dipakai test & window) ----------

    @property
    def active(self) -> bool:
        """True bila panel sedang menampilkan sprite (aktif & ada PNG valid)."""
        return bool(self._active)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def expression(self) -> str:
        return self._expression

    @property
    def mouth_open(self) -> bool:
        return self._mouth_open

    @property
    def current_sprite(self) -> Optional[Path]:
        return self._current_path

    @property
    def pixmap_load_count(self) -> int:
        return self._load_count

    @property
    def idle_timer_active(self) -> bool:
        return self._timer.isActive()

    # ---------- API publik ----------

    def set_expression(self, expression: Union[Expression, str, None]) -> None:
        name = expression.value if isinstance(expression, Expression) else str(expression or Expression.NEUTRAL.value)
        name = name.strip().lower()
        if name == self._expression:
            return
        self._expression = name
        self._refresh()

    def set_mouth_value(self, value: float) -> None:
        """Nilai MouthOpen dari lip-sync (0.0..1.0). >= ambang -> sprite *_open."""
        try:
            is_open = float(value) >= AVATAR_MOUTH_OPEN_THRESHOLD
        except (TypeError, ValueError):
            is_open = False
        self._last_mouth_update = time.monotonic()
        if is_open != self._mouth_open:
            self._mouth_open = is_open
            self._refresh()

    def reset_mouth(self) -> None:
        """Mulut SELALU kembali tertutup: suara selesai, di-mute, error/putus."""
        self._last_mouth_update = 0.0
        if self._mouth_open:
            self._mouth_open = False
            self._refresh()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._mouth_open = False
        self._refresh()

    def reload_assets(self) -> None:
        """Baca ulang folder aset (mis. Teacher baru menaruh PNG)."""
        self._resolver.reset()
        self._pixmap_cache.clear()
        self._current_path = None
        self._scaled_key = None
        self._refresh()

    def shutdown(self) -> None:
        self._shut_down = True
        self._timer.stop()

    # ---------- internal ----------

    def _load_pixmap(self, path: Path) -> Optional[QPixmap]:
        pm = self._pixmap_cache.get(path)
        if pm is not None:
            return pm
        pm = QPixmap(str(path))
        self._load_count += 1
        if pm.isNull():
            logger.debug("QPixmap gagal memuat sprite: {}", path.name)
            return None
        if len(self._pixmap_cache) >= _PIXMAP_CACHE_MAX:
            self._pixmap_cache.pop(next(iter(self._pixmap_cache)))
        self._pixmap_cache[path] = pm
        return pm

    def _refresh(self) -> None:
        if self._shut_down:
            return
        if not self._enabled:
            self._set_active(False)
            return
        selection = self._resolver.resolve(self._expression, self._mouth_open)
        if selection.path is None:
            self._current_path = None
            self._set_active(False)
            return
        if selection.changed or selection.path != self._current_path:
            if self._load_pixmap(selection.path) is None:
                self._current_path = None
                self._set_active(False)
                return
            self._current_path = selection.path
            self._scaled_key = None
        self._set_active(True)
        self.update()

    def _set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self.setVisible(active)   # False -> panel (dan window pembungkusnya) tersembunyi
            self.active_changed.emit(active)
        if active:
            if not self._timer.isActive() and not self._shut_down:
                self._timer.start()
        else:
            self._timer.stop()

    def _on_idle_tick(self) -> None:
        now = time.monotonic()
        if self._mouth_open and (now - self._last_mouth_update) > _MOUTH_STALE_SECONDS:
            self.reset_mouth()   # jaring pengaman: mulut tak pernah macet terbuka
        if now >= self._next_blink:
            self._blink_until = now + AVATAR_BLINK_DURATION_SECONDS
            self._next_blink = now + random.uniform(AVATAR_BLINK_MIN_SECONDS, AVATAR_BLINK_MAX_SECONDS)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 — nama Qt
        if self._current_path is None:
            return
        pm = self._pixmap_cache.get(self._current_path)
        if pm is None or pm.isNull():
            return
        now = time.monotonic()
        w, h = self.width(), self.height()
        bob = math.sin(now * 1.6) * AVATAR_IDLE_BOB_PIXELS
        blinking = now < self._blink_until
        margin = AVATAR_IDLE_BOB_PIXELS + 2
        key = (self._current_path, w, h)
        if self._scaled_key != key or self._scaled is None:
            self._scaled = pm.scaled(
                max(1, w), max(1, h - 2 * margin), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            self._scaled_key = key
        scaled = self._scaled
        squash = 0.985 if blinking else 1.0   # kedip ringan (tanpa sprite mata tertutup)
        draw_h = max(1, int(scaled.height() * squash))
        x = (w - scaled.width()) // 2
        y = int(h - margin - draw_h + bob)    # menempel ke bawah, bob naik-turun
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawPixmap(QRect(x, y, scaled.width(), draw_h), scaled)
        painter.end()