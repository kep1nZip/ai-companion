"""Installer V4.15: Interactive Avatar Touch (Headpat & Poke + Voice Option A) & Permanent PNG Alpha Sanitizer."""

from __future__ import annotations

import ast
from pathlib import Path
import py_compile
import sys

ROOT = Path(__file__).resolve().parent


def write_crlf(path: Path, content: str) -> None:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(normalized.encode("utf-8"))
    print(f"[OK] Wrote {path.relative_to(ROOT)}")


# ---------------------------------------------------------------------------
# 1. avatar/touch_detector.py (Pure Python, zero Qt imports)
# ---------------------------------------------------------------------------
TOUCH_DETECTOR_PY = '''"""Pure-Python gesture detector for headpat (hover-stroke / top-pat) and poke / multi-poke."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import List, Optional


@dataclass
class TouchGestureDetector:
    """Distinguishes window drags from quick pokes and hover-rubbing headpats."""

    click_max_duration: float = 0.40
    click_max_global_move_px: float = 6.0
    stroke_min_delta_px: float = 14.0
    stroke_timeout: float = 0.75
    stroke_reversals_needed: int = 3
    headpat_cooldown: float = 1.25
    multi_poke_window: float = 2.80
    multi_poke_threshold: int = 3

    _press_time: Optional[float] = None
    _press_gx: float = 0.0
    _press_gy: float = 0.0
    _press_lx: float = 0.0
    _press_ly: float = 0.0

    _turn_x: Optional[float] = None
    _last_move_time: float = 0.0
    _stroke_dir: int = 0
    _reversals: int = 0
    _last_headpat_time: float = -10.0

    _poke_times: List[float] = field(default_factory=list)

    def reset(self) -> None:
        self._press_time = None
        self._reset_stroke()

    def _reset_stroke(self) -> None:
        self._turn_x = None
        self._stroke_dir = 0
        self._reversals = 0

    def on_press(
        self,
        rel_x: float,
        rel_y: float,
        global_x: float,
        global_y: float,
        now: float,
    ) -> None:
        self._press_time = float(now)
        self._press_lx = float(rel_x)
        self._press_ly = float(rel_y)
        self._press_gx = float(global_x)
        self._press_gy = float(global_y)
        self._reset_stroke()

    def on_move(
        self,
        rel_x: float,
        rel_y: float,
        width: float,
        height: float,
        now: float,
        dragging: bool = False,
    ) -> Optional[str]:
        if dragging or width <= 1.0 or height <= 1.0:
            self._reset_stroke()
            return None

        nx = float(rel_x) / float(width)
        ny = float(rel_y) / float(height)
        in_head_zone = (0.14 <= nx <= 0.86) and (0.03 <= ny <= 0.38)

        if not in_head_zone:
            self._reset_stroke()
            return None

        if self._turn_x is None or (now - self._last_move_time) > self.stroke_timeout:
            self._turn_x = float(rel_x)
            self._last_move_time = float(now)
            self._stroke_dir = 0
            self._reversals = 0
            return None

        self._last_move_time = float(now)
        min_dx = max(9.0, self.stroke_min_delta_px * (float(width) / 300.0))
        dx = float(rel_x) - self._turn_x

        if abs(dx) >= min_dx:
            new_dir = 1 if dx > 0.0 else -1
            if self._stroke_dir == 0:
                self._stroke_dir = new_dir
                self._reversals = 1
            elif new_dir != self._stroke_dir:
                self._stroke_dir = new_dir
                self._reversals += 1
            self._turn_x = float(rel_x)

            if (
                self._reversals >= self.stroke_reversals_needed
                and (now - self._last_headpat_time) >= self.headpat_cooldown
            ):
                self._last_headpat_time = float(now)
                self._reset_stroke()
                return "headpat"

        return None

    def on_release(
        self,
        rel_x: float,
        rel_y: float,
        global_x: float,
        global_y: float,
        width: float,
        height: float,
        now: float,
        was_resize: bool = False,
    ) -> Optional[str]:
        press_t = self._press_time
        self._press_time = None

        if was_resize or press_t is None or width <= 1.0 or height <= 1.0:
            return None

        dt = float(now) - press_t
        global_dist = math.hypot(float(global_x) - self._press_gx, float(global_y) - self._press_gy)

        # Jika kursor bergeser di layar, itu adalah operasi drag pindah window, BUKAN sentuhan.
        if dt > self.click_max_duration or global_dist > self.click_max_global_move_px:
            return None

        nx = float(rel_x) / float(width)
        ny = float(rel_y) / float(height)

        # Area kosong di pinggir kiri/kanan luar karakter diabaikan
        if not (0.12 <= nx <= 0.88) or ny < 0.03 or ny > 0.95:
            return None

        # Tap lembut di pucuk kepala / rambut atas = headpat singkat
        if ny <= 0.27:
            if (now - self._last_headpat_time) >= 0.80:
                self._last_headpat_time = float(now)
                return "headpat"
            return None

        # Tap di wajah / pipi / badan = poke (eskalasi ke multi_poke bila >= 3x cepat)
        cutoff = float(now) - self.multi_poke_window
        self._poke_times = [t for t in self._poke_times if t >= cutoff]
        self._poke_times.append(float(now))

        if len(self._poke_times) >= self.multi_poke_threshold:
            self._poke_times.clear()
            return "multi_poke"

        return "poke"
'''

# ---------------------------------------------------------------------------
# 2. avatar/puppet_25d.py (Tambah trigger_headpat, trigger_poke, trigger_multi_poke)
# ---------------------------------------------------------------------------
PUPPET_25D_PY = '''"""Pure-Python 2.5D puppet physics, expression choreography, touch impulses, and emote particles."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
from typing import Dict, List


@dataclass(frozen=True)
class ExpressionChoreography:
    """Target posture and idle rhythm parameters for an expression."""

    offset_x: float = 0.0
    offset_y: float = 0.0
    rotation_deg: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    breath_speed: float = 1.9
    breath_amp: float = 0.012
    sway_amp_deg: float = 0.8


CHOREOGRAPHY_MAP: Dict[str, ExpressionChoreography] = {
    "neutral": ExpressionChoreography(
        offset_x=0.0, offset_y=0.0, rotation_deg=0.0,
        scale_x=1.00, scale_y=1.00, breath_speed=1.9, breath_amp=0.012, sway_amp_deg=0.8,
    ),
    "angry": ExpressionChoreography(
        offset_x=-7.0, offset_y=-2.0, rotation_deg=-3.8,
        scale_x=1.02, scale_y=0.99, breath_speed=3.8, breath_amp=0.020, sway_amp_deg=0.5,
    ),
    "happy": ExpressionChoreography(
        offset_x=0.0, offset_y=-3.0, rotation_deg=2.0,
        scale_x=1.00, scale_y=1.01, breath_speed=2.4, breath_amp=0.015, sway_amp_deg=2.1,
    ),
    "excited": ExpressionChoreography(
        offset_x=0.0, offset_y=-5.0, rotation_deg=0.0,
        scale_x=1.01, scale_y=1.02, breath_speed=3.4, breath_amp=0.022, sway_amp_deg=2.8,
    ),
    "embarrassed": ExpressionChoreography(
        offset_x=4.0, offset_y=7.0, rotation_deg=-2.8,
        scale_x=0.98, scale_y=0.98, breath_speed=2.8, breath_amp=0.014, sway_amp_deg=1.4,
    ),
    "thinking": ExpressionChoreography(
        offset_x=5.0, offset_y=0.0, rotation_deg=5.2,
        scale_x=1.00, scale_y=1.00, breath_speed=1.5, breath_amp=0.010, sway_amp_deg=0.9,
    ),
    "sad": ExpressionChoreography(
        offset_x=-2.0, offset_y=10.0, rotation_deg=-2.2,
        scale_x=0.99, scale_y=0.97, breath_speed=1.2, breath_amp=0.016, sway_amp_deg=0.6,
    ),
    "sleepy": ExpressionChoreography(
        offset_x=2.0, offset_y=9.0, rotation_deg=4.2,
        scale_x=1.00, scale_y=0.98, breath_speed=0.95, breath_amp=0.018, sway_amp_deg=1.8,
    ),
    "worried": ExpressionChoreography(
        offset_x=-3.0, offset_y=5.0, rotation_deg=-2.6,
        scale_x=0.99, scale_y=0.99, breath_speed=2.9, breath_amp=0.015, sway_amp_deg=1.1,
    ),
    "naughty": ExpressionChoreography(
        offset_x=3.0, offset_y=-2.0, rotation_deg=4.0,
        scale_x=1.01, scale_y=1.00, breath_speed=2.3, breath_amp=0.015, sway_amp_deg=2.5,
    ),
}


@dataclass
class EmoteParticle:
    """Lightweight particle state rendered in head-anchored coordinates."""

    kind: str  # "steam" | "sparkle" | "heart" | "zzz"
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    size: float = 8.0
    life: float = 0.0
    max_life: float = 0.85

    @property
    def progress(self) -> float:
        if self.max_life <= 0:
            return 1.0
        return min(1.0, max(0.0, self.life / self.max_life))


@dataclass
class PuppetPoseSnapshot:
    """Computed per-frame transform and VFX data ready for rendering."""

    expression: str
    elapsed: float
    translate_x: float
    translate_y: float
    rotation_deg: float
    scale_x: float
    scale_y: float
    shear_x: float
    anger_pulse: float
    mouth_level: float
    particles: List[EmoteParticle] = field(default_factory=list)


class Puppet25DEngine:
    """60 FPS damped-spring 2.5D rig controller for 2D character sprites."""

    def __init__(self, initial_expression: str = "neutral") -> None:
        self._expression: str = "neutral"
        self._elapsed: float = 0.0
        self._mouth_level: float = 0.0

        self._x: float = 0.0
        self._vx: float = 0.0
        self._y: float = 0.0
        self._vy: float = 0.0
        self._rot: float = 0.0
        self._vrot: float = 0.0
        self._sx: float = 1.0
        self._vsx: float = 0.0
        self._sy: float = 1.0
        self._vsy: float = 0.0

        self._shake_timer: float = 0.0
        self._shake_duration: float = 0.42
        self._shake_amp: float = 0.0
        self._shake_freq: float = 42.0
        self._pat_sway_timer: float = 0.0
        self._hop_queue: int = 0
        self._hop_cooldown: float = 0.0
        self._huff_cooldown: float = 2.2
        self._ambient_spawn_timer: float = 0.3

        self._target_mx: float = 0.0
        self._target_my: float = 0.0
        self._smooth_mx: float = 0.0
        self._smooth_my: float = 0.0

        self._particles: List[EmoteParticle] = []
        self.set_expression(initial_expression, trigger_impulse=False)

    @property
    def expression(self) -> str:
        return self._expression

    def set_mouth_level(self, level: float) -> None:
        self._mouth_level = max(0.0, min(1.0, float(level)))

    def set_pointer_normalized(self, nx: float, ny: float) -> None:
        self._target_mx = max(-1.0, min(1.0, float(nx)))
        self._target_my = max(-1.0, min(1.0, float(ny)))

    def set_expression(self, expression: str, trigger_impulse: bool = True) -> None:
        normalized = (expression or "neutral").strip().lower()
        if normalized not in CHOREOGRAPHY_MAP:
            normalized = "neutral"

        changed = normalized != self._expression
        self._expression = normalized

        if not trigger_impulse or not changed:
            return

        self._particles.clear()

        if normalized == "angry":
            self._vy = -210.0
            self._vsx = 0.55
            self._vsy = -0.40
            self._trigger_shake(duration=0.44, amplitude=7.5)
            self._huff_cooldown = 1.9
            self._spawn_steam_burst(count=2)
        elif normalized == "excited":
            self._vy = -285.0
            self._hop_queue = 1
            self._hop_cooldown = 0.22
            self._spawn_sparkle()
        elif normalized == "happy":
            self._vy = -165.0
            self._vsx = -0.20
            self._vsy = 0.26
        elif normalized == "embarrassed":
            self._vy = 115.0
            self._trigger_shake(duration=0.35, amplitude=4.0)
        elif normalized == "thinking":
            self._vrot = 26.0
        elif normalized == "sad":
            self._vy = 90.0
        elif normalized == "sleepy":
            self._vy = 70.0
            self._vrot = 14.0
            self._spawn_zzz()
        elif normalized == "worried":
            self._vy = 60.0
            self._trigger_shake(duration=0.28, amplitude=3.0)
        elif normalized == "naughty":
            self._vy = -125.0
            self._vrot = 24.0
            self._spawn_heart()
        else:
            self._vy = -65.0

    def trigger_talk_bounce(self) -> None:
        if abs(self._vy) < 45.0:
            self._vy -= 38.0

    # ---------- V4.15 Interactive Touch Impulses ----------

    def trigger_headpat(self) -> None:
        """Cushioned pat squash + warm rhythmic head-sway + burst of hearts & sparkles."""
        self._vy = 95.0
        self._vsx = 0.28
        self._vsy = -0.24
        self._pat_sway_timer = 1.55
        for _ in range(4):
            self._spawn_heart(spread_x=(-54.0, 64.0))
        for _ in range(2):
            self._spawn_sparkle()

    def trigger_poke(self) -> None:
        """Startled sideways/upward bounce + cute micro-shake + sparkles."""
        self._vy = -175.0
        self._vx = random.choice((-95.0, 95.0))
        self._vsx = -0.22
        self._vsy = 0.26
        self._trigger_shake(duration=0.28, amplitude=5.2)
        for _ in range(2):
            self._spawn_sparkle()

    def trigger_multi_poke(self) -> None:
        """Indignant ngambek huff-jump + intense anger shake + triple steam burst."""
        self._vy = -245.0
        self._vsx = 0.65
        self._vsy = -0.45
        self._trigger_shake(duration=0.52, amplitude=8.8)
        self._huff_cooldown = 1.6
        self._spawn_steam_burst(count=3)

    # ------------------------------------------------------

    def step(self, dt: float) -> PuppetPoseSnapshot:
        dt = max(0.001, min(0.05, float(dt)))
        self._elapsed += dt
        t = self._elapsed
        choreo = CHOREOGRAPHY_MAP[self._expression]

        if self._hop_queue > 0:
            self._hop_cooldown -= dt
            if self._hop_cooldown <= 0.0:
                self._vy = -235.0
                self._hop_queue -= 1

        if self._expression == "angry":
            self._huff_cooldown -= dt
            if self._huff_cooldown <= 0.0:
                self._vy = -95.0
                self._trigger_shake(duration=0.22, amplitude=4.2)
                self._huff_cooldown = 2.4 + random.random() * 1.4
                self._spawn_steam_burst(count=1)
        elif self._expression in ("excited", "happy"):
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_sparkle()
                self._ambient_spawn_timer = 0.30 if self._expression == "excited" else 0.78
        elif self._expression == "naughty":
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_heart()
                self._ambient_spawn_timer = 0.85
        elif self._expression == "sleepy":
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_zzz()
                self._ambient_spawn_timer = 1.15

        k_pos, d_pos = 150.0, 15.0
        self._vx += ((choreo.offset_x - self._x) * k_pos - self._vx * d_pos) * dt
        self._vy += ((choreo.offset_y - self._y) * k_pos - self._vy * d_pos) * dt
        self._vrot += ((choreo.rotation_deg - self._rot) * 120.0 - self._vrot * 13.0) * dt
        self._vsx += ((choreo.scale_x - self._sx) * 160.0 - self._vsx * 14.0) * dt
        self._vsy += ((choreo.scale_y - self._sy) * 160.0 - self._vsy * 14.0) * dt

        self._x += self._vx * dt
        self._y += self._vy * dt
        self._rot += self._vrot * dt
        self._sx += self._vsx * dt
        self._sy += self._vsy * dt

        shake_offset = 0.0
        if self._shake_timer > 0.0:
            self._shake_timer = max(0.0, self._shake_timer - dt)
            decay = self._shake_timer / max(0.01, self._shake_duration)
            shake_offset = math.sin(t * self._shake_freq) * self._shake_amp * decay

        pat_sway_rot = 0.0
        if self._pat_sway_timer > 0.0:
            self._pat_sway_timer = max(0.0, self._pat_sway_timer - dt)
            envelope = min(1.0, self._pat_sway_timer / 0.5)
            pat_sway_rot = math.sin(t * 7.8) * 4.4 * envelope

        breath = math.sin(t * choreo.breath_speed)
        breath_sy = 1.0 + breath * choreo.breath_amp + self._mouth_level * 0.014
        breath_sx = 1.0 - breath * (choreo.breath_amp * 0.45)
        idle_sway_rot = math.sin(t * 1.35) * choreo.sway_amp_deg

        lerp = min(1.0, dt * 6.0)
        self._smooth_mx += (self._target_mx - self._smooth_mx) * lerp
        self._smooth_my += (self._target_my - self._smooth_my) * lerp

        self._update_particles(dt)

        final_x = self._x + shake_offset + self._smooth_mx * 7.5
        final_y = self._y - breath * 3.0 + self._smooth_my * 3.8
        final_rot = self._rot + idle_sway_rot + pat_sway_rot + self._smooth_mx * 2.0
        final_sx = self._sx * breath_sx
        final_sy = self._sy * breath_sy
        shear_x = -self._smooth_mx * 0.022
        anger_pulse = 1.0 + math.sin(t * 9.5) * 0.16

        return PuppetPoseSnapshot(
            expression=self._expression,
            elapsed=t,
            translate_x=final_x,
            translate_y=final_y,
            rotation_deg=final_rot,
            scale_x=final_sx,
            scale_y=final_sy,
            shear_x=shear_x,
            anger_pulse=anger_pulse,
            mouth_level=self._mouth_level,
            particles=list(self._particles),
        )

    def _trigger_shake(self, duration: float, amplitude: float) -> None:
        self._shake_duration = duration
        self._shake_timer = duration
        self._shake_amp = amplitude

    def _spawn_steam_burst(self, count: int = 1) -> None:
        for _ in range(count):
            self._particles.append(
                EmoteParticle(
                    kind="steam",
                    x=52.0 + random.uniform(-12.0, 12.0),
                    y=-6.0 + random.uniform(-8.0, 6.0),
                    vx=random.uniform(-10.0, 16.0),
                    vy=random.uniform(-52.0, -28.0),
                    size=random.uniform(6.5, 11.5),
                    max_life=0.88,
                )
            )

    def _spawn_sparkle(self) -> None:
        angle = random.uniform(0.0, math.tau)
        dist = random.uniform(44.0, 82.0)
        self._particles.append(
            EmoteParticle(
                kind="sparkle",
                x=math.cos(angle) * dist,
                y=math.sin(angle) * dist * 0.72,
                size=random.uniform(7.0, 12.5),
                max_life=0.75,
            )
        )

    def _spawn_heart(self, spread_x: tuple[float, float] = (38.0, 66.0)) -> None:
        self._particles.append(
            EmoteParticle(
                kind="heart",
                x=random.uniform(spread_x[0], spread_x[1]),
                y=random.uniform(-14.0, 16.0),
                vx=random.uniform(-8.0, 10.0),
                vy=random.uniform(-34.0, -18.0),
                size=random.uniform(8.5, 13.0),
                max_life=1.10,
            )
        )

    def _spawn_zzz(self) -> None:
        self._particles.append(
            EmoteParticle(
                kind="zzz",
                x=random.uniform(44.0, 58.0),
                y=random.uniform(4.0, 14.0),
                vx=random.uniform(8.0, 15.0),
                vy=random.uniform(-26.0, -18.0),
                size=random.uniform(11.0, 16.0),
                max_life=1.55,
            )
        )

    def _update_particles(self, dt: float) -> None:
        alive: List[EmoteParticle] = []
        for p in self._particles:
            p.life += dt
            if p.life >= p.max_life:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            alive.append(p)
        self._particles = alive
'''

# ---------------------------------------------------------------------------
# 3. ui/sprite_sanitizer.py (BFS Corner Flood-Fill + Soft Glow Un-Matting)
# ---------------------------------------------------------------------------
SPRITE_SANITIZER_PY = '''"""Perimeter flood-fill dark background remover with soft glow & anti-aliased edge un-matting."""

from __future__ import annotations

from collections import deque

from PySide6.QtGui import QImage, QPixmap

_MIN_DIMENSION = 64
_CORNER_DARK_MAX = 28
_BG_FLOOD_TOLERANCE = 26
_BG_MAX_CHROMA = 20
_SOFT_EDGE_MAX = 96


def needs_dark_background_removal(image: QImage) -> bool:
    """True only when image >= 64x64 has NO transparent corners and >= 2 opaque dark corners."""
    w, h = image.width(), image.height()
    if w < _MIN_DIMENSION or h < _MIN_DIMENSION:
        return False

    rgba = image.convertToFormat(QImage.Format_RGBA8888)
    bpl = rgba.bytesPerLine()
    buf = memoryview(rgba.constBits())

    def px(cx: int, cy: int) -> tuple[int, int, int, int]:
        off = cy * bpl + cx * 4
        return int(buf[off]), int(buf[off + 1]), int(buf[off + 2]), int(buf[off + 3])

    corners = [px(0, 0), px(w - 1, 0), px(0, h - 1), px(w - 1, h - 1)]
    if any(a < 245 for (_r, _g, _b, a) in corners):
        return False

    top_dark = max(corners[0][:3]) <= _CORNER_DARK_MAX and max(corners[1][:3]) <= _CORNER_DARK_MAX
    dark_count = sum(1 for (r, g, b, _a) in corners if max(r, g, b) <= _CORNER_DARK_MAX)
    return top_dark and dark_count >= 2


def sanitize_dark_background_qimage(image: QImage) -> tuple[QImage, int]:
    """Flood-fill outer opaque black/near-black background to alpha=0 while keeping
    interior dark details (pupils, collar shadows) intact and softening glow edges."""
    if not needs_dark_background_removal(image):
        return image, 0

    out = image.convertToFormat(QImage.Format_RGBA8888).copy()
    w, h = out.width(), out.height()
    bpl = out.bytesPerLine()
    buf = memoryview(out.bits())

    def get_rgba(cx: int, cy: int) -> tuple[int, int, int, int]:
        off = cy * bpl + cx * 4
        return int(buf[off]), int(buf[off + 1]), int(buf[off + 2]), int(buf[off + 3])

    dark_corners = [
        get_rgba(cx, cy)[:3]
        for (cx, cy) in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
        if max(get_rgba(cx, cy)[:3]) <= _CORNER_DARK_MAX
    ]
    bg_r = sum(c[0] for c in dark_corners) // len(dark_corners)
    bg_g = sum(c[1] for c in dark_corners) // len(dark_corners)
    bg_b = sum(c[2] for c in dark_corners) // len(dark_corners)

    total = w * h
    visited = bytearray(total)
    queue: deque[int] = deque()

    def is_bg_pixel(off: int) -> bool:
        r, g, b, a = buf[off], buf[off + 1], buf[off + 2], buf[off + 3]
        if a == 0:
            return True
        if (
            abs(r - bg_r) <= _BG_FLOOD_TOLERANCE
            and abs(g - bg_g) <= _BG_FLOOD_TOLERANCE
            and abs(b - bg_b) <= _BG_FLOOD_TOLERANCE
        ):
            mx = r if r >= g else g
            if b > mx:
                mx = b
            mn = r if r <= g else g
            if b < mn:
                mn = b
            return (mx - mn) <= _BG_MAX_CHROMA
        return False

    def try_seed(sx: int, sy: int) -> None:
        idx = sy * w + sx
        if visited[idx]:
            return
        off = sy * bpl + sx * 4
        if is_bg_pixel(off):
            visited[idx] = 1
            queue.append(idx)

    for x in range(w):
        try_seed(x, 0)
        try_seed(x, h - 1)
    for y in range(1, h - 1):
        try_seed(0, y)
        try_seed(w - 1, y)

    removed = 0
    while queue:
        idx = queue.popleft()
        y, x = divmod(idx, w)
        off = y * bpl + x * 4
        buf[off] = 0
        buf[off + 1] = 0
        buf[off + 2] = 0
        buf[off + 3] = 0
        removed += 1

        if x > 0:
            n = idx - 1
            if not visited[n] and is_bg_pixel(y * bpl + (x - 1) * 4):
                visited[n] = 1
                queue.append(n)
        if x + 1 < w:
            n = idx + 1
            if not visited[n] and is_bg_pixel(y * bpl + (x + 1) * 4):
                visited[n] = 1
                queue.append(n)
        if y > 0:
            n = idx - w
            if not visited[n] and is_bg_pixel((y - 1) * bpl + x * 4):
                visited[n] = 1
                queue.append(n)
        if y + 1 < h:
            n = idx + w
            if not visited[n] and is_bg_pixel((y + 1) * bpl + x * 4):
                visited[n] = 1
                queue.append(n)

    # Soft 2-ring boundary un-matting (menghilangkan fringe hitam & menjaga glow pink tetap halus)
    border_band = bytearray(total)
    ring1: list[int] = []
    for idx in range(total):
        if visited[idx]:
            continue
        y, x = divmod(idx, w)
        near_bg = (
            (x > 0 and visited[idx - 1])
            or (x + 1 < w and visited[idx + 1])
            or (y > 0 and visited[idx - w])
            or (y + 1 < h and visited[idx + w])
        )
        if near_bg:
            border_band[idx] = 1
            ring1.append(idx)

    for idx in ring1:
        y, x = divmod(idx, w)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                n = ny * w + nx
                if not visited[n] and not border_band[n]:
                    border_band[n] = 2

    for idx in range(total):
        ring = border_band[idx]
        if not ring:
            continue
        y, x = divmod(idx, w)
        off = y * bpl + x * 4
        r, g, b, a = int(buf[off]), int(buf[off + 1]), int(buf[off + 2]), int(buf[off + 3])
        max_c = max(r, g, b)
        min_c = min(r, g, b)
        if max_c >= _SOFT_EDGE_MAX or min_c >= 48:
            continue
        if max_c <= 18:
            buf[off] = 0
            buf[off + 1] = 0
            buf[off + 2] = 0
            buf[off + 3] = 0
            continue

        ratio = (max_c - 16.0) / float(_SOFT_EDGE_MAX - 16)
        if ring == 2:
            ratio = min(1.0, ratio * 1.35)
        chroma = max_c - min_c
        alpha_factor = min(1.0, ratio * (1.22 if chroma >= 18 else 1.0))
        inv = max(0.25, ratio)
        buf[off] = min(255, int(r / inv))
        buf[off + 1] = min(255, int(g / inv))
        buf[off + 2] = min(255, int(b / inv))
        buf[off + 3] = max(0, min(255, int(a * alpha_factor)))

    return out, removed


def sanitize_pixmap_if_needed(pixmap: QPixmap) -> QPixmap:
    if pixmap.isNull():
        return pixmap
    img = pixmap.toImage()
    cleaned, removed = sanitize_dark_background_qimage(img)
    if removed <= 0:
        return pixmap
    return QPixmap.fromImage(cleaned)
'''

# ---------------------------------------------------------------------------
# 4. sanitize_avatar_pngs.py (Permanent CLI Cleaner for assets/avatar/)
# ---------------------------------------------------------------------------
SANITIZE_CLI_PY = '''"""Pembersih permanen latar hitam kotak pada berkas PNG di assets/avatar/.

Pemakaian:
  python sanitize_avatar_pngs.py             # bersihkan PNG berlatar hitam + simpan backup asli
  python sanitize_avatar_pngs.py --dry-run   # cek berkas mana saja yang berlatar hitam tanpa menulis
  python sanitize_avatar_pngs.py --restore   # pulihkan berkas asli dari assets/avatar_backups/
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QImage

from ui.sprite_sanitizer import sanitize_dark_background_qimage

ROOT = Path(__file__).resolve().parent
AVATAR_DIR = ROOT / "assets" / "avatar"
BACKUP_DIR = ROOT / "assets" / "avatar_backups"


def restore_backups() -> int:
    if not BACKUP_DIR.is_dir():
        print("[INFO] Folder backup belum ada:", BACKUP_DIR)
        return 0
    restored = 0
    for src in sorted(BACKUP_DIR.glob("*.png")):
        dest = AVATAR_DIR / src.name
        shutil.copy2(src, dest)
        print(f"[RESTORED] {src.name} -> {dest.relative_to(ROOT)}")
        restored += 1
    print(f"\nSelesai: {restored} berkas dipulihkan.")
    return 0


def clean_directory(dry_run: bool = False) -> int:
    if not AVATAR_DIR.is_dir():
        print("[ERROR] Folder tidak ditemukan:", AVATAR_DIR, file=sys.stderr)
        return 1

    app = QGuiApplication.instance() or QGuiApplication([])
    png_files = sorted(AVATAR_DIR.glob("*.png"))
    if not png_files:
        print("[INFO] Tidak ada berkas .png di", AVATAR_DIR)
        return 0

    cleaned_count = 0
    skipped_count = 0

    for png_path in png_files:
        img = QImage(str(png_path))
        if img.isNull():
            print(f"[WARN] {png_path.name}: gagal dibaca sebagai gambar, dilewati.")
            skipped_count += 1
            continue

        cleaned_img, removed_px = sanitize_dark_background_qimage(img)
        if removed_px <= 0:
            print(f"[SKIP]    {png_path.name:<24} (sudah transparan / bersih)")
            skipped_count += 1
            continue

        if dry_run:
            print(f"[DETECT]  {png_path.name:<24} ({removed_px:,} piksel latar hitam siap dihapus)")
            cleaned_count += 1
            continue

        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup_target = BACKUP_DIR / png_path.name
        if not backup_target.exists():
            shutil.copy2(png_path, backup_target)

        if not cleaned_img.save(str(png_path), "PNG"):
            print(f"[ERROR]   {png_path.name}: gagal menyimpan hasil PNG!", file=sys.stderr)
            return 1

        print(
            f"[CLEANED] {png_path.name:<24} ({removed_px:,} piksel latar hitam -> transparan | "
            f"backup: {backup_target.relative_to(ROOT)})"
        )
        cleaned_count += 1

    _ = app
    mode_label = "terdeteksi (dry-run)" if dry_run else "dibersihkan permanen"
    print(f"\nRingkasan: {cleaned_count} berkas {mode_label}, {skipped_count} berkas sudah bersih.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Bersihkan latar hitam solid pada PNG di assets/avatar/.")
    parser.add_argument("--dry-run", action="store_true", help="Cek tanpa memodifikasi berkas")
    parser.add_argument("--restore", action="store_true", help="Pulihkan berkas asli dari backup")
    args = parser.parse_args()

    if args.restore:
        return restore_backups()
    return clean_directory(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
'''

# ---------------------------------------------------------------------------
# 5. ui/avatar_panel.py (Integrasi TouchGestureDetector + Runtime Sanitizer)
#    Catatan: Menjaga semua kontrak T08/T09/T11 test_v4_7 & T02 test_v4_9!
# ---------------------------------------------------------------------------
AVATAR_PANEL_PY = '''from __future__ import annotations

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
'''

# ---------------------------------------------------------------------------
# 6. ui/avatar_window.py (Zero new imports; forwards press/move/release to panel)
# ---------------------------------------------------------------------------
AVATAR_WINDOW_PY = '''from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Sequence, Union

from PySide6.QtCore import QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import QMenu, QSizePolicy, QVBoxLayout, QWidget

from avatar.window_geometry import clamp_avatar_scale, clamp_window_position, compute_avatar_size
from config.constants import (
    AVATAR_PERSIST_DEBOUNCE_MS,
    AVATAR_RESIZE_GRIP_SIZE,
    AVATAR_SIZE_PRESETS,
    AVATAR_WINDOW_HEIGHT,
    AVATAR_WINDOW_MARGIN,
    AVATAR_WINDOW_SCALE_STEP,
    AVATAR_WINDOW_WIDTH,
)
from config.logger import logger
from ui.avatar_panel import AvatarPanel

PersistCallback = Callable[[int, int, float], None]


class _ResizeGrip(QWidget):
    """Penanda pojok kanan-bawah (v4.9). Hanya digambar; TIDAK menerima mouse (hit-test
    dilakukan AvatarWindow). Berupa anak yang di-raise supaya tidak tertutup sprite."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFixedSize(AVATAR_RESIZE_GRIP_SIZE, AVATAR_RESIZE_GRIP_SIZE)

    def paintEvent(self, event) -> None:  # noqa: N802 — nama Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        for color, width in ((QColor(0, 0, 0, 90), 3.0), (QColor(255, 255, 255, 170), 1.5)):
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
            for off in (4, 9, 14):
                p.drawLine(w - 2, h - 2 - off, w - 2 - off, h - 2)
        p.end()


class AvatarWindow(QWidget):
    """Window Arona TERPISAH dari jendela utama (v4.8): tanpa bingkai, latar
    transparan, selalu di atas. Isinya `AvatarPanel` (v4.7) yang tetap satu-satunya
    perender sprite. Window hanya tampil bila: jendela utama sudah tampil DAN panel
    aktif (menyala + ada PNG valid). Tidak mencuri fokus dari kotak ketik."""

    hide_requested = Signal()
    scale_changed = Signal(float)

    def __init__(
        self,
        assets_dir: Union[str, Path],
        enabled: bool = True,
        initial_pos: Optional[Sequence[int]] = None,
        initial_scale: float = 1.0,
        persist: Optional[PersistCallback] = None,
    ):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("avatarWindow")
        self.setWindowTitle("Arona Avatar")
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setStyleSheet("#avatarWindow, #avatarPanel { background: transparent; }")
        self._scale: float = clamp_avatar_scale(initial_scale)
        width, height = compute_avatar_size(self._scale)
        self.resize(width, height)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._panel = AvatarPanel(assets_dir, enabled=enabled, parent=self)
        self._panel.setMaximumWidth(16777215)
        self._panel.setMinimumWidth(0)
        self._panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._panel.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._panel)
        self._grip = _ResizeGrip(self)
        self._grip.hide()
        self._position_grip()
        self._host_visible = False
        self._drag_offset: Optional[QPoint] = None
        self._mode: Optional[str] = None
        self._resize_origin = QPoint(0, 0)
        self._resize_base_scale = self._scale
        self._last_press_rel = QPoint(0, 0)
        self._last_global_pt = QPoint(0, 0)
        self._hovered = False
        self._leave_pending = False
        self._saved_pos = self._sanitize_pos(initial_pos)
        self._persist = persist
        self._persist_pending = False
        self._persist_timer = QTimer(self)
        self._persist_timer.setSingleShot(True)
        self._persist_timer.setInterval(AVATAR_PERSIST_DEBOUNCE_MS)
        self._persist_timer.timeout.connect(self._flush_persist)
        self._placed = False
        self._closed = False
        self._panel.active_changed.connect(lambda _a: self._sync_visibility())

    # ---------- API ----------

    @property
    def panel(self) -> AvatarPanel:
        return self._panel

    @property
    def scale(self) -> float:
        return self._scale

    @property
    def hovered(self) -> bool:
        return self._hovered

    @property
    def grip_visible(self) -> bool:
        return self._hovered and not self._closed and not self._grip.isHidden()

    @property
    def persist_pending(self) -> bool:
        return self._persist_pending

    @property
    def should_be_visible(self) -> bool:
        return (not self._closed) and self._host_visible and self._panel.active

    def set_host_visible(self, visible: bool) -> None:
        self._host_visible = bool(visible)
        self._sync_visibility()

    def place_default(self) -> None:
        try:
            screen = QGuiApplication.primaryScreen()
            if screen is None:
                return
            area = screen.availableGeometry()
            x = area.right() - self.width() - AVATAR_WINDOW_MARGIN + 1
            y = area.bottom() - self.height() - AVATAR_WINDOW_MARGIN + 1
            self.move(max(area.left(), x), max(area.top(), y))
        except Exception as e:  # noqa: BLE001
            logger.debug("Penempatan window avatar dilewati: {}", e)

    def set_scale(self, scale: float) -> bool:
        if self._apply_scale(scale, anchor="bottom_center"):
            self._keep_on_screen()
            return True
        return False

    def reset_geometry(self) -> None:
        self._apply_scale(1.0, anchor="top_left")
        self._placed = True
        self.place_default()
        self._schedule_persist()

    def flush_persist(self) -> None:
        self._flush_persist()

    def shutdown(self) -> None:
        self._flush_persist()
        self._closed = True
        self._persist_timer.stop()
        self._grip.hide()
        self._hovered = False
        self._panel.shutdown()
        self.hide()

    # ---------- internal ----------

    @staticmethod
    def _sanitize_pos(pos: Optional[Sequence[int]]) -> Optional[tuple[int, int]]:
        if pos is None:
            return None
        try:
            x, y = pos
            if x is None or y is None:
                return None
            return int(x), int(y)
        except (TypeError, ValueError):
            return None

    def _screen_rects(self) -> list[tuple[int, int, int, int]]:
        rects: list[tuple[int, int, int, int]] = []
        try:
            for screen in QGuiApplication.screens():
                g = screen.availableGeometry()
                rects.append((g.x(), g.y(), g.width(), g.height()))
        except Exception as e:  # noqa: BLE001
            logger.debug("Daftar layar tak terbaca: {}", e)
        return rects

    def _fallback_rect(self) -> Optional[tuple[int, int, int, int]]:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None
        g = screen.availableGeometry()
        return g.x(), g.y(), g.width(), g.height()

    def _keep_on_screen(self) -> None:
        top_left = self.frameGeometry().topLeft()
        nx, ny = clamp_window_position(
            top_left.x(), top_left.y(), self.width(), self.height(),
            self._screen_rects(), self._fallback_rect(),
        )
        if (nx, ny) != (top_left.x(), top_left.y()):
            self.move(nx, ny)

    def _place_initial(self) -> None:
        if self._saved_pos is None:
            self.place_default()
            return
        x, y = self._saved_pos
        nx, ny = clamp_window_position(
            x, y, self.width(), self.height(), self._screen_rects(), self._fallback_rect()
        )
        self.move(nx, ny)

    def _position_grip(self) -> None:
        g = AVATAR_RESIZE_GRIP_SIZE
        self._grip.setGeometry(max(0, self.width() - g), max(0, self.height() - g), g, g)

    def _grip_rect(self) -> QRect:
        g = AVATAR_RESIZE_GRIP_SIZE
        return QRect(self.width() - g, self.height() - g, g, g)

    def _apply_scale(self, scale: float, anchor: str) -> bool:
        new_scale = clamp_avatar_scale(scale)
        if new_scale == self._scale:
            return False
        old_w, old_h = self.width(), self.height()
        top_left = self.frameGeometry().topLeft()
        self._scale = new_scale
        new_w, new_h = compute_avatar_size(new_scale)
        self.resize(new_w, new_h)
        if anchor == "bottom_center":
            self.move(top_left.x() + (old_w - new_w) // 2, top_left.y() + (old_h - new_h))
        self._position_grip()
        self._schedule_persist()
        self.scale_changed.emit(float(new_scale))
        return True

    def _schedule_persist(self) -> None:
        if self._closed or self._persist is None:
            return
        self._persist_pending = True
        self._persist_timer.start()

    def _flush_persist(self) -> None:
        if not self._persist_pending:
            return
        self._persist_pending = False
        self._persist_timer.stop()
        if self._persist is None:
            return
        top_left = self.frameGeometry().topLeft()
        try:
            self._persist(int(top_left.x()), int(top_left.y()), float(self._scale))
        except Exception as e:  # noqa: BLE001
            logger.warning("Gagal menyimpan posisi/ukuran window avatar: {}", e)

    def _sync_visibility(self) -> None:
        want = self.should_be_visible
        if want and not self.isVisible():
            if not self._placed:
                self._placed = True
                self._place_initial()
            self.show()
        elif not want and self.isVisible():
            self.hide()

    def _forward_hover_pointer(self, event: QMouseEvent) -> None:
        if not hasattr(event, "position"):
            return
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        pos = event.position()
        rx, ry = float(pos.x()), float(pos.y())
        self._panel.set_pointer_normalized((rx / w) * 2.0 - 1.0, (ry / h) * 2.0 - 1.0)
        self._panel.on_pointer_move(rx, ry, dragging=False)

    # ---------- event ----------

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_grip()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._leave_pending = False
        self._grip.hide()
        self._panel.set_pointer_normalized(0.0, 0.0)
        self._panel.reset_touch_tracking()
        super().hideEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._leave_pending = False
        if not self._closed:
            self._grip.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._mode == "resize":
            self._leave_pending = True
        else:
            self._hovered = False
            self._grip.hide()
            self._panel.set_pointer_normalized(0.0, 0.0)
            self._panel.reset_touch_tracking()
        super().leaveEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        self.set_scale(self._scale + AVATAR_WINDOW_SCALE_STEP * (delta / 120.0))
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            rel_pt = event.position().toPoint()
            glob_pt = event.globalPosition().toPoint()
            self._last_press_rel = rel_pt
            self._last_global_pt = glob_pt
            if self._grip_rect().contains(rel_pt):
                self._mode = "resize"
                self._resize_origin = glob_pt
                self._resize_base_scale = self._scale
            else:
                self._mode = "move"
                self._drag_offset = glob_pt - self.frameGeometry().topLeft()
                self._panel.on_pointer_press(
                    float(rel_pt.x()), float(rel_pt.y()), float(glob_pt.x()), float(glob_pt.y())
                )
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._mode == "resize" and (event.buttons() & Qt.LeftButton):
            glob_pt = event.globalPosition().toPoint()
            self._last_global_pt = glob_pt
            d = glob_pt - self._resize_origin
            delta_scale = (d.x() / AVATAR_WINDOW_WIDTH + d.y() / AVATAR_WINDOW_HEIGHT) / 2.0
            self._apply_scale(self._resize_base_scale + delta_scale, anchor="top_left")
            event.accept()
        elif self._mode == "move" and self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            glob_pt = event.globalPosition().toPoint()
            self._last_global_pt = glob_pt
            self.move(glob_pt - self._drag_offset)
            if hasattr(event, "position"):
                p = event.position()
                self._panel.on_pointer_move(float(p.x()), float(p.y()), dragging=True)
            event.accept()
        else:
            self._forward_hover_pointer(event)
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        finished = self._mode
        self._mode = None
        self._drag_offset = None
        if finished is not None:
            self._schedule_persist()
            rel_pt = event.position().toPoint() if hasattr(event, "position") else self._last_press_rel
            glob_pt = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self._last_global_pt
            self._panel.on_pointer_release(
                float(rel_pt.x()),
                float(rel_pt.y()),
                float(glob_pt.x()),
                float(glob_pt.y()),
                was_resize=(finished == "resize"),
            )
        if self._leave_pending:
            self._leave_pending = False
            self._hovered = False
            self._grip.hide()
            self._panel.set_pointer_normalized(0.0, 0.0)
            self._panel.reset_touch_tracking()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        actions: dict = {}
        for label, preset in AVATAR_SIZE_PRESETS:
            actions[menu.addAction(label)] = ("preset", preset)
        menu.addSeparator()
        actions[menu.addAction("Reset posisi & ukuran")] = ("reset", None)
        menu.addSeparator()
        actions[menu.addAction("Sembunyikan avatar (aktifkan lagi di Settings)")] = ("hide", None)
        kind, value = actions.get(menu.exec(event.globalPos()), (None, None))
        if kind == "preset":
            self.set_scale(value)
        elif kind == "reset":
            self.reset_geometry()
        elif kind == "hide":
            self.hide_requested.emit()
'''

# ---------------------------------------------------------------------------
# 7. Patch ui/window.py (Opsi A: Reaksi Suara Pendek + Auto-Revert Ekspresi)
# ---------------------------------------------------------------------------
WINDOW_TOUCH_CONSTANTS = '''_TOUCH_VOICE_COOLDOWN_SECONDS = 4.0
_TOUCH_REVERT_MS = 3800
_TOUCH_REACTIONS: dict[tuple[str, str], tuple[str, ...]] = {
    ("normal", "headpat"): (
        "(Pink Heart Halo) Ehehe~ terima kasih elusannya, Sensei. Tangan Sensei hangat sekali~",
        "(Pink Heart Halo) Mmh~ Arona senang banget kalau dielus lembut begini oleh Sensei!",
        "(Pink Heart Halo) Fufu, rasanya nyaman sekali... elus kepala Arona lagi ya, Sensei~",
    ),
    ("normal", "poke"): (
        "(Light Blue Flake Halo) E-eh? Kok pipi Arona tiba-tiba dicolek sih, Sensei?",
        "(Light Blue Flake Halo) Hwaa! Sensei iseng banget deh colek-colek Arona~",
    ),
    ("normal", "multi_poke"): (
        "(Red Irregular Halo) Hmph! Jangan colek-colek terus dong Sensei, pipi Arona kan bukan tombol!",
        "(Red Irregular Halo) Mouu! Kalau Sensei jahil terus, Arona beneran ngambek nih!",
    ),
    ("playful", "headpat"): (
        "(Pink Heart Halo) Hehe~ tumben manjain Arona, pasti Sensei lagi pengen ditemenin terus ya?",
        "(Pink Heart Halo) Fufufu~ terus aja elus Sensei, Arona nggak bakal protes kok~",
    ),
    ("playful", "poke"): (
        "(Pink Heart Halo) Cieee colek-colek~ kangen perhatian Arona ya, Sensei?",
        "(Pink Heart Halo) Hehe, ketangkep basah lagi isengin Arona nih~",
    ),
    ("playful", "multi_poke"): (
        "(Red Irregular Halo) Hmph! Colek sekali lagi, gantian Arona yang jahilin Sensei lho!",
        "(Red Irregular Halo) Ih, Sensei bandel banget sih colek-colek pipi Arona terus!",
    ),
    ("nsfw", "headpat"): (
        "(Pink Heart Halo) Mmh~ elusan tanganmu lembut banget sayang... jangan cuma di kepala dong~",
        "(Pink Heart Halo) Ufufu~ kalau kamu elus semesra ini, Arona jadi makin manja dan pengen nempel terus lho...",
    ),
    ("nsfw", "poke"): (
        "(Pink Heart Halo) Ufufu~ nakal banget sih colek-colek... sini sekalian peluk yang erat, sayang~",
        "(Pink Heart Halo) Mmh~ sengaja banget ya godain Arona dari tadi, sayang?",
    ),
    ("nsfw", "multi_poke"): (
        "(Red Irregular Halo) Hmph~ jangan cuma dicolek-colek terus dong sayang, Arona kan maunya disentuh lebih mesra...",
        "(Red Irregular Halo) Mouu~ kamu jail banget sih sayang, sini Arona balas cium biar nggak colek-colek terus!",
    ),
}


class MainWindow(QMainWindow):'''

WINDOW_TOUCH_METHODS = '''    def _on_avatar_touched(self, gesture: str) -> None:
        """v4.15 Opsi A — Reaksi ekspresi 2.5D + suara pendek sesuai persona saat dielus/dicolek."""
        nsfw = self._nsfw_mode_active()
        playful = self._playful_mode_active()
        mode_key = "nsfw" if nsfw else ("playful" if playful else "normal")

        if gesture == "headpat":
            target_expr = Expression.NAUGHTY if (nsfw or playful) else Expression.HAPPY
        elif gesture == "multi_poke":
            target_expr = Expression.ANGRY
        else:
            target_expr = Expression.NAUGHTY if (nsfw or playful) else Expression.EMBARRASSED

        self._avatar_panel.set_expression(target_expr)
        self._avatar_panel.play_touch_impulse(gesture)
        self._touch_revert_timer.start(_TOUCH_REVERT_MS)

        lines = _TOUCH_REACTIONS.get((mode_key, gesture)) or _TOUCH_REACTIONS[("normal", "headpat")]
        chosen = random.choice(lines)
        clean_display = chosen.split(")", 1)[-1].strip() if chosen.startswith("(") and ")" in chosen else chosen
        self.statusBar().showMessage(f"Arona: {clean_display}", 4500)

        now = time.monotonic()
        speaking_busy = self._speak_worker is not None and self._speak_worker.isRunning()
        chat_idle = self._input_box.isEnabled() and self._voice_manager.state == VoiceState.IDLE
        cooldown_ok = (gesture == "multi_poke") or ((now - self._last_touch_voice_time) >= _TOUCH_VOICE_COOLDOWN_SECONDS)

        if self._voice_manager.speech_enabled and chat_idle and (not speaking_busy) and cooldown_ok:
            self._last_touch_voice_time = now
            self._speak_text(chosen)

    def _on_touch_expression_revert(self) -> None:
        if self._speak_worker is not None and self._speak_worker.isRunning():
            self._touch_revert_timer.start(1200)
            return
        if self._input_box.isEnabled():
            self._refresh_avatar_expression()'''


def patch_window_py() -> None:
    path = ROOT / "ui" / "window.py"
    norm = path.read_bytes().decode("utf-8").replace("\r\n", "\n")

    replacements = [
        (
            "import random\nimport sys\nimport time",
            "import os\nimport sys",
            "import os\nimport random\nimport sys\nimport time",
        ),
        (
            "_TOUCH_REACTIONS",
            "class MainWindow(QMainWindow):",
            WINDOW_TOUCH_CONSTANTS,
        ),
        (
            "self._touch_revert_timer",
            "        self._developer_dashboard: DeveloperDashboard | None = None  # <-- v1.7: dibuat lazy, reused kalau sudah terbuka",
            "        self._developer_dashboard: DeveloperDashboard | None = None  # <-- v1.7: dibuat lazy, reused kalau sudah terbuka\n"
            "        self._last_touch_voice_time: float = 0.0\n"
            "        self._touch_revert_timer = QTimer(self)\n"
            "        self._touch_revert_timer.setSingleShot(True)\n"
            "        self._touch_revert_timer.setInterval(_TOUCH_REVERT_MS)\n"
            "        self._touch_revert_timer.timeout.connect(self._on_touch_expression_revert)",
        ),
        (
            "self._avatar_panel.touch_triggered.connect",
            "        self._avatar_window.hide_requested.connect(self._on_avatar_window_hide_requested)",
            "        self._avatar_window.hide_requested.connect(self._on_avatar_window_hide_requested)\n"
            "        self._avatar_panel.touch_triggered.connect(self._on_avatar_touched)",
        ),
        (
            "def _on_avatar_touched",
            '    def _on_avatar_panel_toggled(self, enabled: bool) -> None:\n'
            '        self._avatar_panel.set_enabled(enabled)\n'
            '        self.statusBar().showMessage("Panel avatar: " + ("nyala" if enabled else "mati"), 3000)',
            '    def _on_avatar_panel_toggled(self, enabled: bool) -> None:\n'
            '        self._avatar_panel.set_enabled(enabled)\n'
            '        self.statusBar().showMessage("Panel avatar: " + ("nyala" if enabled else "mati"), 3000)\n\n'
            + WINDOW_TOUCH_METHODS,
        ),
        (
            "self._touch_revert_timer.stop()",
            "        self._autonomous_timer.stop()  # <-- v1.8: hentikan timer pengecekan otonom",
            "        self._autonomous_timer.stop()  # <-- v1.8: hentikan timer pengecekan otonom\n"
            "        self._touch_revert_timer.stop()",
        ),
    ]

    for marker, old, new in replacements:
        if marker in norm:
            continue
        if old not in norm:
            raise RuntimeError(f"Blok target tidak ditemukan di ui/window.py:\n{old[:120]}")
        norm = norm.replace(old, new, 1)

    write_crlf(path, norm)


# ---------------------------------------------------------------------------
# 8. test_v4_15_interactive_touch_alpha.py
# ---------------------------------------------------------------------------
TEST_V4_15_PY = '''"""Tes deterministik & hermetik untuk V4.15: Headpat, Poke, Multi-Poke, Voice Option A, & Alpha Sanitizer."""

from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
from unittest import mock
import zlib

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")
for _mod in ("sounddevice", "faster_whisper"):
    try:
        __import__(_mod)
    except (ImportError, OSError):
        sys.modules[_mod] = mock.MagicMock()

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from ai.companion import Companion
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.providers.base import LanguageModelProvider
from automation import ActionExecutor, AutomationPolicy
from avatar.puppet_25d import Puppet25DEngine
from avatar.touch_detector import TouchGestureDetector
from behavior.behavior_engine import BehaviorEngine
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from config import constants as K
from database.memory_manager import MemoryManager
from developer.performance_debug import PerformanceTracker
from ui.sprite_sanitizer import needs_dark_background_removal, sanitize_dark_background_qimage
import ui.window as W
from vision.vision import Vision

ROOT = Path(__file__).resolve().parent
REAL_DB = ROOT / "database" / "memory.db"
REAL_ENV = ROOT / ".env"


def sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


DB0, ENV0 = sha(REAL_DB), sha(REAL_ENV)
results: list[tuple[str, bool]] = []


def check(name: str, ok: bool) -> None:
    results.append((name, bool(ok)))


class FakeProvider(LanguageModelProvider):
    def generate(self, contents):
        return "Halo!"

    def stream(self, contents):
        yield "Halo!"


def make_companion(db_path: str, playful: bool = False, nsfw: bool = False) -> Companion:
    c = Companion.__new__(Companion)
    c._conversation = Conversation()
    c._memory_manager = MemoryManager(db_path=db_path)
    c._recall_decision_history = []
    c._memory_decision_history = []
    c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder()
    c._performance = None
    c._last_recall_scores = {}
    c._last_temporal_signals = None
    c._last_response_calibration = None
    c._last_conversation_feedback = None
    c._last_memory_context_text = ""
    c._gemini = FakeProvider()
    c._ai_provider_name = "local"
    c._vision = None
    c._routine = None
    c._initiative = None
    c._memory_provider = None
    c._behavior_engine = BehaviorEngine(c._memory_manager)
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    c._automation_enabled = False
    c._automation_policy = AutomationPolicy(
        allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=False, workspaces=(ROOT,)
    )
    c._automation_rules_cache = None
    c._issued_actions = {}
    c._turn_outcome = None
    c._last_action_status = ""
    c._automation_executor = ActionExecutor(c._automation_policy)
    c._playful_mode_enabled = playful
    c._nsfw_mode_enabled = nsfw
    return c


def make_png(path: Path, rgb: tuple[int, int, int] = (200, 120, 160)) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(rgb) * 16 for _ in range(16))
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


# ================= T01: Pure Python TouchGestureDetector (Headpat) =================
td = TouchGestureDetector()
out_strokes = [
    td.on_move(100, 70, 300, 440, 1.00),
    td.on_move(160, 72, 300, 440, 1.10),
    td.on_move(95, 71, 300, 440, 1.20),
    td.on_move(165, 70, 300, 440, 1.30),
]
check("T01 Hover elus kiri-kanan di zona kepala -> headpat", out_strokes[-1] == "headpat")
check(
    "T01 Cooldown mencegah spam headpat beruntun dalam <1.25s",
    td.on_move(90, 70, 300, 440, 1.40) is None and td.on_move(170, 70, 300, 440, 1.50) is None,
)
td2 = TouchGestureDetector()
for x_pos, ts in ((100, 5.0), (170, 5.1), (95, 5.2), (175, 5.3)):
    res_body = td2.on_move(x_pos, 300, 300, 440, ts)
check("T01 Gerak kursor di zona badan TIDAK memicu headpat", res_body is None)

# ================= T02: Poke, Multi-Poke, & Isolasi Drag Window =================
td3 = TouchGestureDetector()
td3.on_press(150, 220, 500, 500, 10.00)
check(
    "T02 Drag window (+30,+40 global) TIDAK memicu poke meski koordinat relatif sama",
    td3.on_release(150, 220, 530, 540, 300, 440, 10.10) is None,
)
td3.on_press(150, 220, 500, 500, 11.00)
p1 = td3.on_release(151, 221, 501, 501, 300, 440, 11.08)
td3.on_press(150, 220, 500, 500, 11.40)
p2 = td3.on_release(150, 220, 500, 500, 300, 440, 11.48)
td3.on_press(150, 220, 500, 500, 11.80)
p3 = td3.on_release(150, 220, 500, 500, 300, 440, 11.88)
check("T02 Klik cepat pipi/badan: 1x & 2x -> poke, ke-3x cepat -> multi_poke (ngambek)", (p1, p2, p3) == ("poke", "poke", "multi_poke"))

# ================= T03: Puppet25DEngine Impulses & Pure avatar/ AST =================
eng = Puppet25DEngine("neutral")
eng.trigger_headpat()
snap_pat = eng.step(0.016)
check("T03 trigger_headpat() memunculkan partikel heart & sparkle", any(p.kind == "heart" for p in snap_pat.particles))
eng.trigger_multi_poke()
snap_angry = eng.step(0.016)
check("T03 trigger_multi_poke() memunculkan kepulan uap kesal (steam)", sum(p.kind == "steam" for p in snap_angry.particles) >= 3)

violators = []
for py_file in (ROOT / "avatar").glob("*.py"):
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mod_name = getattr(node, "module", "") or ""
            names = [a.name for a in node.names]
            if "PySide6" in mod_name or mod_name.startswith("ui") or any("PySide6" in n or n == "ui" for n in names):
                violators.append(py_file.name)
check("T03 Paket avatar/ tetap 100% murni Python tanpa PySide6/ui", not violators)

# ================= T04: Alpha Sanitizer (Black Box Removal & Interior Preservation) =================
opaque_img = QImage(120, 160, QImage.Format_RGBA8888)
opaque_img.fill(QColor(0, 0, 0, 255))
painter = QPainter(opaque_img)
painter.setPen(Qt.NoPen)
painter.setBrush(QColor(235, 245, 255, 255))
painter.drawEllipse(25, 30, 70, 100)  # wajah/rambut terang
painter.setBrush(QColor(5, 5, 8, 255))
painter.drawEllipse(45, 65, 10, 10)   # pupil hitam di DALAM wajah (tidak boleh ikut terhapus!)
painter.end()

check("T04 Gambar berlatar hitam kotak terdeteksi butuh sanitasi", needs_dark_background_removal(opaque_img) is True)
cleaned_img, removed_cnt = sanitize_dark_background_qimage(opaque_img)
check("T04 Sudut luar menjadi transparan penuh (alpha == 0)", removed_cnt > 1000 and cleaned_img.pixelColor(0, 0).alpha() == 0)
check("T04 Pupil gelap di dalam wajah TETAP utuh buram (alpha == 255)", cleaned_img.pixelColor(50, 70).alpha() == 255)
check("T04 Gambar yang sudah transparan dilewati tanpa modifikasi", needs_dark_background_removal(cleaned_img) is False)

# ================= T05: [GUI] Opsi A — Ekspresi + Reaksi Suara di MainWindow =================
with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp)
    SP = TMP / "sprites"
    SP.mkdir()
    for expr_name in ("neutral", "happy", "embarrassed", "angry", "naughty"):
        for m_state in ("closed", "open"):
            make_png(SP / f"{expr_name}_{m_state}.png")

    comp = make_companion(str(TMP / "gui.db"), playful=False, nsfw=False)
    with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
         mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
         mock.patch.object(W, "AVATAR_ASSETS_DIR", str(SP)), \
         mock.patch.object(W, "AVATAR_PANEL_ENABLED", True), \
         mock.patch.object(W, "AVATAR_WINDOW_X", 100), \
         mock.patch.object(W, "AVATAR_WINDOW_Y", 100), \
         mock.patch.object(W, "AVATAR_WINDOW_SCALE", 1.0):
        win = W.MainWindow(
            comp,
            Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m"),
            PerformanceTracker(),
        )
        win._voice_manager._speech_enabled = True
        spoken_calls: list[str] = []
        win._speak_text = lambda txt: spoken_calls.append(txt)

        # Normal mode headpat -> happy + voice reaction
        win._avatar_panel.touch_triggered.emit("headpat")
        check(
            "T05 [GUI] Headpat mode Normal -> ekspresi happy + memicu reaksi suara Opsi A",
            win._avatar_panel.expression == "happy" and len(spoken_calls) == 1 and "Pink Heart Halo" in spoken_calls[-1],
        )

        # NSFW 18+ mode headpat -> naughty + seductive voice reaction
        comp.set_nsfw_enabled(True)
        win._last_touch_voice_time = 0.0
        win._avatar_panel.touch_triggered.emit("headpat")
        check(
            "T05 [GUI] Headpat mode NSFW 18+ -> ekspresi naughty + dialog dewasa",
            win._avatar_panel.expression == "naughty" and len(spoken_calls) == 2 and "sayang" in spoken_calls[-1].lower(),
        )

        # Multi-poke -> angry + ngambek voice reaction
        win._avatar_panel.touch_triggered.emit("multi_poke")
        check(
            "T05 [GUI] Multi-poke -> ekspresi angry + suara ngambek",
            win._avatar_panel.expression == "angry" and len(spoken_calls) == 3 and "Red Irregular Halo" in spoken_calls[-1],
        )

        # Uji klik fisik via AvatarWindow (tap cepat di pipi -> poke)
        aw = win._avatar_window
        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(150, 220),
            QPointF(250, 320),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(150, 220),
            QPointF(250, 320),
            Qt.LeftButton,
            Qt.NoButton,
            Qt.NoModifier,
        )
        aw.mousePressEvent(press_ev)
        aw.mouseReleaseEvent(rel_ev)
        check("T05 [GUI] Klik cepat langsung di AvatarWindow memicu poke -> ekspresi naughty (NSFW ON)", win._avatar_panel.expression == "naughty")

        win._touch_revert_timer.stop()
        win._autonomous_timer.stop()
        win._avatar_window.shutdown()
        win.hide()

# ================= T06: Invarian Berkas, AST, CRLF, & Keamanan Data Asli =================
for rel_f in (
    "avatar/touch_detector.py",
    "avatar/puppet_25d.py",
    "ui/sprite_sanitizer.py",
    "ui/avatar_panel.py",
    "ui/avatar_window.py",
    "ui/window.py",
    "sanitize_avatar_pngs.py",
):
    raw_txt = (ROOT / rel_f).read_text(encoding="utf-8", newline="")
    tree = ast.parse(raw_txt)
    dups = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            m_names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            dups += [n for n in set(m_names) if m_names.count(n) > 1]
    check(f"T06 {rel_f}: tanpa definisi ganda & CRLF konsisten", not dups and raw_txt.count("\r\n") == raw_txt.count("\n"))

check("T06 database/memory.db & .env asli tidak tersentuh tes", sha(REAL_DB) == DB0 and sha(REAL_ENV) == ENV0)

failed = 0
for name, ok in results:
    print("✅" if ok else "❌", name)
    if not ok:
        failed += 1
print(f"Total: {len(results)} | Passed: {len(results) - failed} | Failed: {failed}")
raise SystemExit(1 if failed else 0)
'''


def main() -> None:
    write_crlf(ROOT / "avatar" / "touch_detector.py", TOUCH_DETECTOR_PY.strip() + "\n")
    write_crlf(ROOT / "avatar" / "puppet_25d.py", PUPPET_25D_PY.strip() + "\n")
    write_crlf(ROOT / "ui" / "sprite_sanitizer.py", SPRITE_SANITIZER_PY.strip() + "\n")
    write_crlf(ROOT / "sanitize_avatar_pngs.py", SANITIZE_CLI_PY.strip() + "\n")
    write_crlf(ROOT / "ui" / "avatar_panel.py", AVATAR_PANEL_PY.strip() + "\n")
    write_crlf(ROOT / "ui" / "avatar_window.py", AVATAR_WINDOW_PY.strip() + "\n")
    patch_window_py()
    write_crlf(ROOT / "test_v4_15_interactive_touch_alpha.py", TEST_V4_15_PY.strip() + "\n")

    targets = (
        "avatar/touch_detector.py",
        "avatar/puppet_25d.py",
        "ui/sprite_sanitizer.py",
        "sanitize_avatar_pngs.py",
        "ui/avatar_panel.py",
        "ui/avatar_window.py",
        "ui/window.py",
        "test_v4_15_interactive_touch_alpha.py",
    )
    for rel in targets:
        p = ROOT / rel
        py_compile.compile(str(p), doraise=True)
        txt = p.read_text(encoding="utf-8", newline="")
        assert txt.count("\r\n") == txt.count("\n"), f"CRLF mismatch di {rel}"
        tree = ast.parse(txt)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dups = [n for n in set(names) if names.count(n) > 1]
                assert not dups, f"Duplikasi method {dups} di {rel}"

    print("\n[SUCCESS] V4.15 Touch Reactions (Opsi A) & Permanent PNG Sanitizer berhasil dipasang!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc