"""Perimeter flood-fill dark background remover with soft glow & anti-aliased edge un-matting."""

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
