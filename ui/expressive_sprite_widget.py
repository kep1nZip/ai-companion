"""60 FPS QPainter 2.5D expressive sprite widget compatible with PyQt6 / PySide6 / PyQt5."""

from __future__ import annotations

import math
from pathlib import Path
import time
from typing import Dict, Optional, Union

from avatar.puppet_25d import EmoteParticle, Puppet25DEngine, PuppetPoseSnapshot

# Auto-detect Qt binding used by the project
try:
    from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
    from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
    from PyQt6.QtWidgets import QSizePolicy, QWidget
except ImportError:
    try:
        from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
        from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
        from PySide6.QtWidgets import QSizePolicy, QWidget
    except ImportError:
        from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
        from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
        from PyQt5.QtWidgets import QSizePolicy, QWidget


_ANTIALIAS = getattr(QPainter, "RenderHint", QPainter).Antialiasing
_SMOOTH_PIXMAP = getattr(QPainter, "RenderHint", QPainter).SmoothPixmapTransform
_KEEP_ASPECT = getattr(Qt, "AspectRatioMode", Qt).KeepAspectRatio
_SMOOTH_TRANSFORM = getattr(Qt, "TransformationMode", Qt).SmoothTransformation
_ROUND_CAP = getattr(Qt, "PenCapStyle", Qt).RoundCap
_ROUND_JOIN = getattr(Qt, "PenJoinStyle", Qt).RoundJoin
_NO_PEN = getattr(Qt, "PenStyle", Qt).NoPen


class ExpressiveSpriteWidget(QWidget):
    """Drop-in replacement for QLabel avatar views with 60 FPS 2.5D motion and Emote VFX."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        assets_dir: Optional[Union[str, Path]] = None,
        fps: int = 60,
        enable_vfx: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(getattr(Qt, "WidgetAttribute", Qt).WA_TranslucentBackground, True)
        self.setSizePolicy(
            getattr(QSizePolicy, "Policy", QSizePolicy).Expanding,
            getattr(QSizePolicy, "Policy", QSizePolicy).Expanding,
        )

        default_assets = Path(__file__).resolve().parent.parent / "assets" / "avatar"
        self._assets_dir: Path = Path(assets_dir) if assets_dir else default_assets
        self._pixmap_cache: Dict[str, QPixmap] = {}

        self._engine = Puppet25DEngine(initial_expression="neutral")
        self._current_pixmap: Optional[QPixmap] = None
        self._mouth_is_open: bool = False
        self._vfx_enabled: bool = enable_vfx
        self._head_anchor_ratio: float = 0.25  # Relative vertical head height from top of sprite

        self._last_tick: float = time.perf_counter()
        self._pose: PuppetPoseSnapshot = self._engine.step(1.0 / max(1, fps))

        self._timer = QTimer(self)
        self._timer.setInterval(max(10, int(1000 / max(15, fps))))
        self._timer.timeout.connect(self._on_frame_tick)
        self._timer.start()

    # ------------------------------------------------------------------
    # Public API (works with both existing QLabel calls & 2.5D controls)
    # ------------------------------------------------------------------

    def setPixmap(self, pixmap: Optional[QPixmap]) -> None:  # noqa: N802 (Qt compatibility)
        """QLabel-compatible setter so existing UI code continues working seamlessly."""
        self._current_pixmap = pixmap
        self.update()

    def pixmap(self) -> Optional[QPixmap]:
        return self._current_pixmap

    def clear(self) -> None:
        self._current_pixmap = None
        self.update()

    def setAlignment(self, *_args) -> None:  # noqa: N802 (Qt compatibility no-op)
        pass

    def setScaledContents(self, *_args) -> None:  # noqa: N802 (Qt compatibility no-op)
        pass

    def set_vfx_enabled(self, enabled: bool) -> None:
        self._vfx_enabled = bool(enabled)
        self.update()

    def set_head_anchor_ratio(self, ratio: float) -> None:
        """Adjust vertical anchor (0.10 .. 0.55) where anime emote VFX appear on the sprite."""
        self._head_anchor_ratio = max(0.10, min(0.55, float(ratio)))

    def set_expression(self, expression: str) -> None:
        """Update emotional choreography and auto-refresh sprite if loaded from assets_dir."""
        self._engine.set_expression(expression, trigger_impulse=True)
        if self._current_pixmap is None or self._pixmap_cache:
            self._auto_resolve_from_assets()

    def set_mouth_open(self, mouth_value: Union[bool, float]) -> None:
        """Accept either boolean open/closed or continuous RMS float (0.0 .. 1.0)."""
        if isinstance(mouth_value, bool):
            level = 1.0 if mouth_value else 0.0
            is_open = mouth_value
        else:
            level = max(0.0, min(1.0, float(mouth_value)))
            is_open = level >= 0.25

        was_open = self._mouth_is_open
        self._mouth_is_open = is_open
        self._engine.set_mouth_level(level)

        if is_open and not was_open:
            self._engine.trigger_talk_bounce()

        if self._pixmap_cache:
            self._auto_resolve_from_assets()

    def set_sprite_state(
        self,
        expression: str,
        mouth_open: Union[bool, float] = False,
        sprite_path_or_pixmap: Optional[Union[str, Path, QPixmap]] = None,
    ) -> None:
        """All-in-one updater for avatar_panel and avatar_window."""
        self._engine.set_expression(expression, trigger_impulse=True)

        if isinstance(mouth_open, bool):
            level = 1.0 if mouth_open else 0.0
            is_open = mouth_open
        else:
            level = max(0.0, min(1.0, float(mouth_open)))
            is_open = level >= 0.25

        if is_open and not self._mouth_is_open:
            self._engine.trigger_talk_bounce()
        self._mouth_is_open = is_open
        self._engine.set_mouth_level(level)

        if isinstance(sprite_path_or_pixmap, QPixmap):
            self._current_pixmap = sprite_path_or_pixmap
        elif isinstance(sprite_path_or_pixmap, (str, Path)):
            self._current_pixmap = self._load_cached_pixmap(Path(sprite_path_or_pixmap))
        else:
            self._auto_resolve_from_assets()

    # ------------------------------------------------------------------
    # Asset Loading Helpers
    # ------------------------------------------------------------------

    def _load_cached_pixmap(self, path: Path) -> Optional[QPixmap]:
        key = str(path)
        if key in self._pixmap_cache:
            return self._pixmap_cache[key]
        if not path.is_file():
            return None
        pix = QPixmap(key)
        if pix.isNull():
            return None
        self._pixmap_cache[key] = pix
        return pix

    def _auto_resolve_from_assets(self) -> None:
        expr = self._engine.expression
        suffix = "open" if self._mouth_is_open else "closed"

        # Fallback mapping for expressions without dedicated PNG files (e.g., V4.12 naughty)
        fallback_expr = "happy" if expr == "naughty" else "neutral"
        candidates = [
            self._assets_dir / f"{expr}_{suffix}.png",
            self._assets_dir / f"{expr}_closed.png",
            self._assets_dir / f"{fallback_expr}_{suffix}.png",
            self._assets_dir / f"neutral_{suffix}.png",
            self._assets_dir / "neutral_closed.png",
        ]
        for candidate in candidates:
            pix = self._load_cached_pixmap(candidate)
            if pix is not None:
                self._current_pixmap = pix
                return

    # ------------------------------------------------------------------
    # Qt Lifecycle & Rendering
    # ------------------------------------------------------------------

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._last_tick = time.perf_counter()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._timer.isActive():
            self._timer.stop()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position() if hasattr(event, "position") else event.pos()
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        nx = (float(pos.x()) / w) * 2.0 - 1.0
        ny = (float(pos.y()) / h) * 2.0 - 1.0
        self._engine.set_pointer_normalized(nx, ny)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._engine.set_pointer_normalized(0.0, 0.0)
        super().leaveEvent(event)

    def _on_frame_tick(self) -> None:
        now = time.perf_counter()
        dt = now - self._last_tick
        self._last_tick = now
        self._pose = self._engine.step(dt)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._current_pixmap is None or self._current_pixmap.isNull():
            self._auto_resolve_from_assets()
        pix = self._current_pixmap
        if pix is None or pix.isNull():
            return

        painter = QPainter(self)
        painter.setRenderHint(_ANTIALIAS, True)
        painter.setRenderHint(_SMOOTH_PIXMAP, True)

        avail_w = max(16.0, float(self.width()) * 0.90)
        avail_h = max(16.0, float(self.height()) * 0.90)
        pw = float(pix.width())
        ph = float(pix.height())
        fit_scale = min(avail_w / pw, avail_h / ph)
        draw_w = pw * fit_scale
        draw_h = ph * fit_scale

        # Pivot at bottom-center (50% X, 88% Y of drawn character)
        pivot_x = float(self.width()) * 0.5
        pivot_y = float(self.height()) * 0.5 + draw_h * 0.38

        pose = self._pose
        transform = QTransform()
        transform.translate(pivot_x + pose.translate_x, pivot_y + pose.translate_y)
        transform.rotate(pose.rotation_deg)
        transform.shear(pose.shear_x, 0.0)
        transform.scale(pose.scale_x, pose.scale_y)

        painter.setTransform(transform)

        sprite_rect = QRectF(-draw_w * 0.5, -draw_h * 0.88, draw_w, draw_h)
        painter.drawPixmap(sprite_rect, pix, QRectF(0.0, 0.0, pw, ph))

        if self._vfx_enabled:
            head_y = sprite_rect.top() + draw_h * self._head_anchor_ratio
            vfx_scale = max(0.65, min(1.35, draw_w / 280.0))
            self._draw_emote_vfx(painter, 0.0, head_y, vfx_scale, pose)

        painter.end()

    # ------------------------------------------------------------------
    # Vector Anime Emote VFX (Blue Archive Style)
    # ------------------------------------------------------------------

    def _draw_emote_vfx(
        self,
        painter: QPainter,
        head_x: float,
        head_y: float,
        unit: float,
        pose: PuppetPoseSnapshot,
    ) -> None:
        expr = pose.expression
        t = pose.elapsed

        if expr == "angry":
            self._draw_anger_vein(
                painter,
                cx=head_x + 52.0 * unit,
                cy=head_y + 8.0 * unit,
                scale=unit * pose.anger_pulse,
            )
        elif expr == "thinking":
            painter.save()
            painter.setPen(_NO_PEN)
            painter.setBrush(QColor(186, 230, 253, 230))
            for i in range(3):
                bob = math.sin(t * 4.0 - i * 0.7) * 3.5 * unit
                r = (3.2 + i * 0.4) * unit
                painter.drawEllipse(
                    QPointF(head_x + (48.0 + i * 13.0) * unit, head_y + (18.0 - i * 7.5) * unit + bob),
                    r,
                    r,
                )
            font = QFont("Sans Serif", max(10, int(17 * unit)), QFont.Weight.Bold if hasattr(QFont, "Weight") else 75)
            painter.setFont(font)
            painter.setPen(QColor(125, 211, 252, 240))
            q_bob = math.sin(t * 3.2) * 4.5 * unit
            painter.drawText(QPointF(head_x + 86.0 * unit, head_y + 6.0 * unit + q_bob), "?")
            painter.restore()
        elif expr == "embarrassed":
            drop_offset = ((t * 20.0) % 16.0) * unit
            self._draw_sweat_drop(
                painter,
                cx=head_x + 52.0 * unit,
                cy=head_y + 10.0 * unit + drop_offset,
                scale=unit,
            )
        elif expr == "sad":
            painter.save()
            pen = QPen(QColor(148, 163, 184, 130), 2.3 * unit)
            pen.setCapStyle(_ROUND_CAP)
            painter.setPen(pen)
            for i in range(-2, 3):
                gx = head_x + (36.0 + i * 8.5) * unit
                length = (13.0 + math.sin(t * 2.5 + i) * 3.5) * unit
                painter.drawLine(QPointF(gx, head_y - 10.0 * unit), QPointF(gx, head_y - 10.0 * unit + length))
            painter.restore()

        # Render active particles (steam, sparkles, hearts)
        for p in pose.particles:
            self._draw_particle(painter, head_x, head_y, unit, p)

    def _draw_anger_vein(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        """Crisp 4-corner anime anger mark (💢)."""
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-10.0)
        painter.scale(scale, scale)

        for width, color in ((6.2, QColor(255, 255, 255, 245)), (3.2, QColor(244, 63, 94, 245))):
            pen = QPen(color, width)
            pen.setCapStyle(_ROUND_CAP)
            pen.setJoinStyle(_ROUND_JOIN)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush if hasattr(Qt, "BrushStyle") else Qt.NoBrush)

            for i in range(4):
                painter.save()
                painter.rotate(90.0 * i)
                path = QPainterPath()
                path.moveTo(4.8, -14.5)
                path.quadTo(4.8, -4.8, 14.5, -4.8)
                painter.drawPath(path)
                painter.restore()

        painter.restore()

    def _draw_sweat_drop(self, painter: QPainter, cx: float, cy: float, scale: float) -> None:
        painter.save()
        painter.translate(cx, cy)
        painter.scale(scale, scale)
        path = QPainterPath()
        path.moveTo(0.0, -9.5)
        path.quadTo(6.8, 2.0, 0.0, 7.0)
        path.quadTo(-6.8, 2.0, 0.0, -9.5)
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1.4))
        painter.setBrush(QColor(125, 211, 252, 220))
        painter.drawPath(path)
        painter.restore()

    def _draw_particle(
        self,
        painter: QPainter,
        head_x: float,
        head_y: float,
        unit: float,
        p: EmoteParticle,
    ) -> None:
        prog = p.progress
        px = head_x + p.x * unit
        py = head_y + p.y * unit

        painter.save()
        if p.kind == "steam":
            alpha = int((1.0 - prog) * 165)
            radius = p.size * (0.8 + prog * 0.9) * unit
            painter.setPen(_NO_PEN)
            painter.setBrush(QColor(248, 250, 252, max(0, alpha)))
            painter.drawEllipse(QPointF(px, py), radius, radius)
        elif p.kind == "sparkle":
            alpha = int(math.sin(prog * math.pi) * 245)
            r = p.size * unit
            painter.translate(px, py)
            path = QPainterPath()
            path.moveTo(0.0, -r)
            path.quadTo(0.0, 0.0, r, 0.0)
            path.quadTo(0.0, 0.0, 0.0, r)
            path.quadTo(0.0, 0.0, -r, 0.0)
            path.quadTo(0.0, 0.0, 0.0, -r)
            painter.setPen(_NO_PEN)
            painter.setBrush(QColor(253, 224, 71, max(0, alpha)))
            painter.drawPath(path)
        elif p.kind == "heart":
            alpha = int(math.sin(prog * math.pi) * 230)
            s = (p.size / 10.0) * unit
            painter.translate(px, py)
            painter.scale(s, s)
            path = QPainterPath()
            path.moveTo(0.0, 3.5)
            path.cubicTo(-8.0, -3.5, -4.0, -10.0, 0.0, -4.5)
            path.cubicTo(4.0, -10.0, 8.0, -3.5, 0.0, 3.5)
            painter.setPen(_NO_PEN)
            painter.setBrush(QColor(251, 113, 133, max(0, alpha)))
            painter.drawPath(path)
        painter.restore()