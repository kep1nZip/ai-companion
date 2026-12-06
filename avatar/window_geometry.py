"""v4.9 — Matematika geometri window avatar (MURNI, tanpa Qt).

Dipakai ui/avatar_window.py; dipisah supaya kasus multi-monitor / koordinat di
luar layar bisa diuji deterministik tanpa monitor sungguhan. Persegi = tuple
(left, top, width, height) dalam piksel layar.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

from config.constants import (
    AVATAR_MIN_VISIBLE_PX,
    AVATAR_WINDOW_HEIGHT,
    AVATAR_WINDOW_MAX_SCALE,
    AVATAR_WINDOW_MIN_SCALE,
    AVATAR_WINDOW_WIDTH,
)

Rect = tuple[int, int, int, int]


def clamp_avatar_scale(scale: object) -> float:
    """Skala dibatasi ke [MIN, MAX] dan dibulatkan 2 desimal (langkah roda tak menumpuk
    galat float). Nilai tak valid (None, teks, NaN, inf) -> 1.0."""
    try:
        value = float(scale)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(value):
        return 1.0
    return round(min(AVATAR_WINDOW_MAX_SCALE, max(AVATAR_WINDOW_MIN_SCALE, value)), 2)


def compute_avatar_size(scale: object) -> tuple[int, int]:
    """Ukuran window untuk sebuah skala: SELALU rasio 300:440 (setelah skala di-clamp)."""
    s = clamp_avatar_scale(scale)
    return round(AVATAR_WINDOW_WIDTH * s), round(AVATAR_WINDOW_HEIGHT * s)


def _overlap(a: Rect, b: Rect) -> tuple[int, int]:
    """(lebar, tinggi) irisan dua persegi; 0 bila tidak beririsan."""
    ox = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    oy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, ox), max(0, oy)


def _center_distance_sq(a: Rect, b: Rect) -> float:
    ax, ay = a[0] + a[2] / 2, a[1] + a[3] / 2
    bx, by = b[0] + b[2] / 2, b[1] + b[3] / 2
    return (ax - bx) ** 2 + (ay - by) ** 2


def clamp_window_position(
    x: int,
    y: int,
    width: int,
    height: int,
    screen_rects: Sequence[Rect],
    fallback_rect: Optional[Rect] = None,
    min_visible: int = AVATAR_MIN_VISIBLE_PX,
) -> tuple[int, int]:
    """Posisi (x, y) yang aman. Bila window sudah menampilkan >= `min_visible` px
    (di kedua sumbu) pada SALAH SATU layar -> posisi dipertahankan. Kalau tidak
    (mis. monitor dicabut / resolusi turun) -> ditarik PENUH ke dalam layar terdekat
    (kiri-atas diutamakan bila window lebih besar dari layar)."""
    screens = [tuple(int(v) for v in r) for r in screen_rects if r and r[2] > 0 and r[3] > 0]
    if not screens and fallback_rect is not None:
        screens = [tuple(int(v) for v in fallback_rect)]
    if not screens:
        return int(x), int(y)
    need_x, need_y = min(min_visible, width), min(min_visible, height)
    win: Rect = (int(x), int(y), int(width), int(height))
    for s in screens:
        ox, oy = _overlap(win, s)
        if ox >= need_x and oy >= need_y:
            return win[0], win[1]
    target = min(screens, key=lambda s: _center_distance_sq(win, s))
    left, top, sw, sh = target
    nx = min(max(win[0], left), left + sw - win[2])
    ny = min(max(win[1], top), top + sh - win[3])
    if win[2] >= sw:
        nx = left
    if win[3] >= sh:
        ny = top
    return int(nx), int(ny)