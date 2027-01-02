from __future__ import annotations

import math
import random
import time
from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from avatar.expression import Expression
from avatar.puppet_25d import EmoteParticle, Puppet25DEngine, PuppetPoseSnapshot
from avatar.sprite_resolver import SpriteResolver
from avatar.touch_detector import TouchGestureDetector
from config.constants import (
    AVATAR_BLINK_DURATION_SECONDS,
    AVATAR_BLINK_MAX_SECONDS,
    AVATAR_BLINK_MIN_SECONDS,
    AVATAR_IDLE_BOB_PIXELS,
    AVATAR_IDLE_INTERVAL_MS,
    AVATAR_MOUTH_OPEN_THRESHOLD,
)
from config.logger import logger
from ui.sprite_sanitizer import sanitize_pixmap_if_needed

_MOUTH_STALE_SECONDS = 0.6
_PIXMAP_CACHE_MAX = 24
_TARGET_FRAME_MS = 16


def _rest_pose(expression: str) -> PuppetPoseSnapshot:
    return PuppetPoseSnapshot(
        expression=expression,
        elapsed=0.0,
        translate_x=0.0,
        translate_y=0.0,
        rotation_deg=0.0,
        scale_x=1.0,
        scale_y=1.0,
        shear_x=0.0,
        anger_pulse=1.0,
        mouth_level=0.0,
        particles=[],
    )


class AvatarPanel(QWidget):
    """Panel avatar 2.5D berbasis PNG di kolom kanan Chat & AvatarWindow.
    Pemilihan sprite tetap di SpriteResolver, sedangkan gerak pegas 2.5D,
    deteksi elus/colek, serta VFX ekspresi anime dijalankan di sini."""

    active_changed = Signal(bool)
    touch_triggered = Signal(str)  # v4.15: "headpat" | "poke" | "multi_poke"

    def __init__(self, assets_dir: Union[str, Path], enabled: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("avatarPanel")
        self.setMouseTracking(True)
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
        self._load_count = 0

        now = time.monotonic()
        self._blink_until = 0.0
        self._next_blink = now + random.uniform(AVATAR_BLINK_MIN_SECONDS, AVATAR_BLINK_MAX_SECONDS)
        self._last_frame_time = now
        self._vfx_enabled = True
        self._head_anchor_ratio = 0.24
        self._puppet = Puppet25DEngine(initial_expression=self._expression)
        self._touch = TouchGestureDetector()
        self._pose: PuppetPoseSnapshot = _rest_pose(self._expression)

        self._timer = QTimer(self)
        self._timer.setInterval(min(_TARGET_FRAME_MS, max(10, int(AVATAR_IDLE_INTERVAL_MS))))
        self._timer.timeout.connect(self._on_idle_tick)
        self._shut_down = False
        self._active: Optional[bool] = None
        self._refresh()

    # ---------- status (dipakai test & window) ----------

    @property
    def active(self) -> bool:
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

    @property
    def vfx_enabled(self) -> bool:
        return self._vfx_enabled

    # ---------- API publik ----------

    def set_expression(self, expression: Union[Expression, str, None]) -> None:
        name = expression.value if isinstance(expression, Expression) else str(expression or Expression.NEUTRAL.value)
        name = name.strip().lower()
        if name == self._expression:
            return
        self._expression = name
        self._puppet.set_expression(name, trigger_impulse=True)
        self._refresh()

    def set_mouth_value(self, value: float) -> None:
        try:
            raw = float(value)
            is_open = raw >= AVATAR_MOUTH_OPEN_THRESHOLD
        except (TypeError, ValueError):
            raw = 0.0
            is_open = False

        self._last_mouth_update = time.monotonic()
        self._puppet.set_mouth_level(max(0.0, min(1.0, raw)))

        if is_open and not self._mouth_open:
            self._puppet.trigger_talk_bounce()

        if is_open != self._mouth_open:
            self._mouth_open = is_open
            self._refresh()

    def reset_mouth(self) -> None:
        self._last_mouth_update = 0.0
        self._puppet.set_mouth_level(0.0)
        if self._mouth_open:
            self._mouth_open = False
            self._refresh()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._mouth_open = False
            self._puppet.set_mouth_level(0.0)
            self._puppet.set_pointer_normalized(0.0, 0.0)
            self._touch.reset()
        self._refresh()

    def set_vfx_enabled(self, enabled: bool) -> None:
        self._vfx_enabled = bool(enabled)
        self.update()

    def set_pointer_normalized(self, nx: float, ny: float) -> None:
        self._puppet.set_pointer_normalized(nx, ny)

    # ---------- V4.15 Touch Hooks ----------

    def play_touch_impulse(self, gesture: str) -> None:
        if gesture == "headpat":
            self._puppet.trigger_headpat()
        elif gesture == "multi_poke":
            self._puppet.trigger_multi_poke()
        elif gesture == "poke":
            self._puppet.trigger_poke()
        self._pose = self._puppet.step(0.004)
        self.update()

    def on_pointer_press(self, rel_x: float, rel_y: float, global_x: float, global_y: float) -> None:
        if not self.active or self._shut_down:
            return
        self._touch.on_press(rel_x, rel_y, global_x, global_y, time.monotonic())

    def on_pointer_move(self, rel_x: float, rel_y: float, dragging: bool = False) -> None:
        if not self.active or self._shut_down:
            return
        gesture = self._touch.on_move(
            rel_x, rel_y, float(self.width()), float(self.height()), time.monotonic(), dragging=dragging
        )
        if gesture:
            self.play_touch_impulse(gesture)
            self.touch_triggered.emit(gesture)

    def on_pointer_release(
        self,
        rel_x: float,
        rel_y: float,
        global_x: float,
        global_y: float,
        was_resize: bool = False,
    ) -> None:
        if not self.active or self._shut_down:
            return
        gesture = self._touch.on_release(
            rel_x,
            rel_y,
            global_x,
            global_y,
            float(self.width()),
            float(self.height()),
            time.monotonic(),
            was_resize=was_resize,
        )
        if gesture:
            self.play_touch_impulse(gesture)
            self.touch_triggered.emit(gesture)

    def reset_touch_tracking(self) -> None:
        self._touch.reset()

    # ---------------------------------------

    def reload_assets(self) -> None:
        self._resolver.reset()
        self._pixmap_cache.clear()
        self._current_path = None
        self._scaled_key = None
        self._refresh()

    def shutdown(self) -> None:
        self._shut_down = True
        self._touch.reset()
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
        pm = sanitize_pixmap_if_needed(pm)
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
            self.setVisible(active)
            self.active_changed.emit(active)
        if active:
            if not self._timer.isActive() and not self._shut_down:
                self._last_frame_time = time.monotonic()
                self._timer.start()
        else:
            self._timer.stop()

    def _on_idle_tick(self) -> None:
        now = time.monotonic()
        dt = now - self._last_frame_time
        self._last_frame_time = now

        if self._mouth_open and (now - self._last_mouth_update) > _MOUTH_STALE_SECONDS:
            self.reset_mouth()

        if now >= self._next_blink:
            self._blink_until = now + AVATAR_BLINK_DURATION_SECONDS
            self._next_blink = now + random.uniform(AVATAR_BLINK_MIN_SECONDS, AVATAR_BLINK_MAX_SECONDS)

        self._pose = self._puppet.step(dt)
        self.update()

    # ---------- event & rendering 2.5D ----------

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._expression == Expression.NEUTRAL.value and not self._mouth_open:
            self._pose = _rest_pose(self._expression)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        pos = event.position()
        rx, ry = float(pos.x()), float(pos.y())
        self._puppet.set_pointer_normalized((rx / w) * 2.0 - 1.0, (ry / h) * 2.0 - 1.0)
        self.on_pointer_move(rx, ry, dragging=False)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._puppet.set_pointer_normalized(0.0, 0.0)
        self._touch.reset()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._current_path is None:
            return
        pm = self._pixmap_cache.get(self._current_path)
        if pm is None or pm.isNull():
            return

        now = time.monotonic()
        w, h = self.width(), self.height()
        margin = AVATAR_IDLE_BOB_PIXELS + 2

        key = (self._current_path, w, h)
        if self._scaled_key != key or self._scaled is None:
            self._scaled = pm.scaled(
                max(1, w), max(1, h - 2 * margin), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            self._scaled_key = key

        scaled = self._scaled
        sw = float(scaled.width())
        sh = float(scaled.height())

        blinking = now < self._blink_until
        blink_squash = 0.985 if blinking else 1.0

        motion_unit = max(0.5, min(2.0, h / 400.0))
        pose = self._pose

        pivot_x = float(w) * 0.5
        pivot_y = float(h - margin) - sh * 0.10

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        transform = QTransform()
        transform.translate(
            pivot_x + pose.translate_x * motion_unit,
            pivot_y + pose.translate_y * motion_unit,
        )
        transform.rotate(pose.rotation_deg)
        transform.shear(pose.shear_x, 0.0)
        transform.scale(pose.scale_x, pose.scale_y * blink_squash)
        painter.setTransform(transform)

        sprite_rect = QRectF(-sw * 0.5, -sh * 0.90, sw, sh)
        painter.drawPixmap(sprite_rect, scaled, QRectF(0.0, 0.0, sw, sh))

        if self._vfx_enabled:
            head_y = sprite_rect.top() + sh * self._head_anchor_ratio
            vfx_scale = max(0.55, min(1.50, sw / 260.0))
            self._draw_emote_vfx(painter, 0.0, head_y, vfx_scale, pose)

        painter.end()

    # ---------- VFX Ekspresi Anime ----------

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
                cx=head_x + 48.0 * unit,
                cy=head_y + 8.0 * unit,
                scale=unit * pose.anger_pulse,
            )
        elif expr == "thinking":
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(186, 230, 253, 230))
            for i in range(3):
                bob = math.sin(t * 4.0 - i * 0.7) * 3.5 * unit
                r = (3.0 + i * 0.4) * unit
                painter.drawEllipse(
                    QPointF(head_x + (44.0 + i * 12.0) * unit, head_y + (18.0 - i * 7.0) * unit + bob),
                    r,
                    r,
                )
            font = QFont("Sans Serif", max(9, int(16 * unit)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(125, 211, 252, 240))
            q_bob = math.sin(t * 3.2) * 4.0 * unit
            painter.drawText(QPointF(head_x + 80.0 * unit, head_y + 6.0 * unit + q_bob), "?")
            painter.restore()
        elif expr in ("embarrassed", "worried"):
            speed = 24.0 if expr == "worried" else 20.0
            drop_offset = ((t * speed) % 16.0) * unit
            self._draw_sweat_drop(
                painter,
                cx=head_x + 48.0 * unit,
                cy=head_y + 10.0 * unit + drop_offset,
                scale=unit * (0.9 if expr == "worried" else 1.0),
            )
        elif expr == "sad":
            painter.save()
            pen = QPen(QColor(148, 163, 184, 135), 2.2 * unit, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            for i in range(-2, 3):
                gx = head_x + (34.0 + i * 8.0) * unit
                length = (13.0 + math.sin(t * 2.5 + i) * 3.5) * unit
                painter.drawLine(
                    QPointF(gx, head_y - 10.0 * unit),
                    QPointF(gx, head_y - 10.0 * unit + length),
                )
            painter.restore()

        for p in pose.particles:
            self._draw_particle(painter, head_x, head_y, unit, p)

    @staticmethod
    def _draw_anger_vein(painter: QPainter, cx: float, cy: float, scale: float) -> None:
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(-10.0)
        painter.scale(scale, scale)

        for width, color in ((6.0, QColor(255, 255, 255, 245)), (3.1, QColor(244, 63, 94, 245))):
            pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            for i in range(4):
                painter.save()
                painter.rotate(90.0 * i)
                path = QPainterPath()
                path.moveTo(4.8, -14.0)
                path.quadTo(4.8, -4.8, 14.0, -4.8)
                painter.drawPath(path)
                painter.restore()

        painter.restore()

    @staticmethod
    def _draw_sweat_drop(painter: QPainter, cx: float, cy: float, scale: float) -> None:
        painter.save()
        painter.translate(cx, cy)
        painter.scale(scale, scale)
        path = QPainterPath()
        path.moveTo(0.0, -9.5)
        path.quadTo(6.6, 2.0, 0.0, 7.0)
        path.quadTo(-6.6, 2.0, 0.0, -9.5)
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1.3))
        painter.setBrush(QColor(125, 211, 252, 220))
        painter.drawPath(path)
        painter.restore()

    @staticmethod
    def _draw_particle(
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
            painter.setPen(Qt.NoPen)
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
            painter.setPen(Qt.NoPen)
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
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(251, 113, 133, max(0, alpha)))
            painter.drawPath(path)
        elif p.kind == "zzz":
            alpha = int(math.sin(prog * math.pi) * 225)
            font = QFont("Sans Serif", max(8, int(p.size * (0.75 + prog * 0.45) * unit)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(165, 243, 252, max(0, alpha)))
            painter.drawText(QPointF(px, py), "z")
        painter.restore()
