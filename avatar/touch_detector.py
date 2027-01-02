"""Pure-Python gesture detector for headpat (hover-stroke / top-pat) and poke / multi-poke."""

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
