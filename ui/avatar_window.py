from __future__ import annotations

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
    aktif (menyala + ada PNG valid). Tidak mencuri fokus dari kotak ketik.

    v4.9: ukuran bisa diubah dengan rasio 300:440 TERKUNCI (skala 0.50-2.00) lewat
    roda mouse, tarik pojok kanan-bawah (penanda hanya tampil saat hover), dan menu
    klik-kanan (preset + reset). Posisi & skala terakhir dilaporkan ke `persist`
    (debounced; di-flush saat shutdown) dan posisi tersimpan dijepit ke layar aktif
    saat dipulihkan. Drag di luar pojok = geser seperti v4.8."""

    hide_requested = Signal()
    scale_changed = Signal(float)   # v4.10: skala baru (agar slider Settings ikut berubah)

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
        self.setAttribute(Qt.WA_QuitOnClose, False)   # menutup window ini tak mengakhiri aplikasi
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
        # Panel hanya menggambar: mouse (geser, roda, hover, klik kanan) langsung ke window ini.
        self._panel.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._panel)
        self._grip = _ResizeGrip(self)
        self._grip.hide()
        self._position_grip()
        self._host_visible = False
        self._drag_offset: Optional[QPoint] = None
        self._mode: Optional[str] = None             # "move" | "resize" selama tombol kiri ditekan
        self._resize_origin = QPoint(0, 0)
        self._resize_base_scale = self._scale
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
        """Penanda pojok digambar HANYA saat kursor di atas window."""
        return self._hovered and not self._closed and not self._grip.isHidden()

    @property
    def persist_pending(self) -> bool:
        return self._persist_pending

    @property
    def should_be_visible(self) -> bool:
        return (not self._closed) and self._host_visible and self._panel.active

    def set_host_visible(self, visible: bool) -> None:
        """Dipanggil jendela utama: True saat sudah tampil (belum ada yang tampil sebelum itu)."""
        self._host_visible = bool(visible)
        self._sync_visibility()

    def place_default(self) -> None:
        """Pojok kanan-bawah area layar yang tersedia (di luar taskbar)."""
        try:
            screen = QGuiApplication.primaryScreen()
            if screen is None:
                return
            area = screen.availableGeometry()
            x = area.right() - self.width() - AVATAR_WINDOW_MARGIN + 1
            y = area.bottom() - self.height() - AVATAR_WINDOW_MARGIN + 1
            self.move(max(area.left(), x), max(area.top(), y))
        except Exception as e:  # noqa: BLE001 — penempatan kosmetik, tak boleh mengganggu
            logger.debug("Penempatan window avatar dilewati: {}", e)

    def set_scale(self, scale: float) -> bool:
        """Ubah skala (rasio terkunci), jaga bagian bawah-tengah tetap di tempat, lalu
        pastikan tetap terlihat di layar. True bila ukuran berubah."""
        if self._apply_scale(scale, anchor="bottom_center"):
            self._keep_on_screen()
            return True
        return False

    def reset_geometry(self) -> None:
        """Skala 100% + kembali ke pojok kanan-bawah layar utama; disimpan."""
        self._apply_scale(1.0, anchor="top_left")
        self._placed = True
        self.place_default()
        self._schedule_persist()

    def flush_persist(self) -> None:
        """Tulis sekarang bila ada perubahan tertunda."""
        self._flush_persist()

    def shutdown(self) -> None:
        """Hentikan panel & tutup window secara permanen (dipakai saat aplikasi ditutup).
        Perubahan posisi/ukuran yang tertunda ditulis dulu."""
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
        except Exception as e:  # noqa: BLE001 — layar tak terbaca -> pakai fallback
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
        except Exception as e:  # noqa: BLE001 — gagal menyimpan posisi tak boleh mengganggu aplikasi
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
        nx = (float(pos.x()) / w) * 2.0 - 1.0
        ny = (float(pos.y()) / h) * 2.0 - 1.0
        self._panel.set_pointer_normalized(nx, ny)

    # ---------- event ----------

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_grip()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._leave_pending = False
        self._grip.hide()
        self._panel.set_pointer_normalized(0.0, 0.0)
        super().hideEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._leave_pending = False
        if not self._closed:
            self._grip.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._mode == "resize":
            self._leave_pending = True   # kursor boleh keluar sebentar saat menarik pojok
        else:
            self._hovered = False
            self._grip.hide()
            self._panel.set_pointer_normalized(0.0, 0.0)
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
            if self._grip_rect().contains(event.position().toPoint()):
                self._mode = "resize"
                self._resize_origin = event.globalPosition().toPoint()
                self._resize_base_scale = self._scale
            else:
                self._mode = "move"
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._mode == "resize" and (event.buttons() & Qt.LeftButton):
            d = event.globalPosition().toPoint() - self._resize_origin
            delta_scale = (d.x() / AVATAR_WINDOW_WIDTH + d.y() / AVATAR_WINDOW_HEIGHT) / 2.0
            self._apply_scale(self._resize_base_scale + delta_scale, anchor="top_left")
            event.accept()
        elif self._mode == "move" and self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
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
        if self._leave_pending:
            self._leave_pending = False
            self._hovered = False
            self._grip.hide()
            self._panel.set_pointer_normalized(0.0, 0.0)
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