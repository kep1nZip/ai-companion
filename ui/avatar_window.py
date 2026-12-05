from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtWidgets import QMenu, QSizePolicy, QVBoxLayout, QWidget

from config.constants import AVATAR_WINDOW_HEIGHT, AVATAR_WINDOW_MARGIN, AVATAR_WINDOW_WIDTH
from config.logger import logger
from ui.avatar_panel import AvatarPanel


class AvatarWindow(QWidget):
    """Window Arona TERPISAH dari jendela utama (v4.8): tanpa bingkai, latar
    transparan, selalu di atas, bisa digeser dengan drag kiri, klik kanan =
    menu "Sembunyikan". Isinya `AvatarPanel` (v4.7) yang tetap satu-satunya
    perender sprite; pemilihan sprite/ekspresi tetap di avatar/. Window hanya
    tampil bila: jendela utama sudah tampil DAN panel aktif (menyala + ada PNG
    valid). Tidak memencuri fokus dari kotak ketik."""

    hide_requested = Signal()

    def __init__(self, assets_dir: Union[str, Path], enabled: bool = True):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("avatarWindow")
        self.setWindowTitle("Arona Avatar")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_QuitOnClose, False)   # menutup window ini tak mengakhiri aplikasi
        self.setStyleSheet("#avatarWindow, #avatarPanel { background: transparent; }")
        self.resize(AVATAR_WINDOW_WIDTH, AVATAR_WINDOW_HEIGHT)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._panel = AvatarPanel(assets_dir, enabled=enabled, parent=self)
        self._panel.setMaximumWidth(16777215)
        self._panel.setMinimumWidth(0)
        self._panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self._panel)
        self._host_visible = False
        self._drag_offset: Optional[QPoint] = None
        self._placed = False
        self._closed = False
        self._panel.active_changed.connect(lambda _a: self._sync_visibility())

    # ---------- API ----------

    @property
    def panel(self) -> AvatarPanel:
        return self._panel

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

    def shutdown(self) -> None:
        """Hentikan panel & tutup window secara permanen (dipakai saat aplikasi ditutup)."""
        self._closed = True
        self._panel.shutdown()
        self.hide()

    # ---------- internal ----------

    def _sync_visibility(self) -> None:
        want = self.should_be_visible
        if want and not self.isVisible():
            if not self._placed:
                self._placed = True
                self.place_default()
            self.show()
        elif not want and self.isVisible():
            self.hide()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        act = menu.addAction("Sembunyikan avatar (aktifkan lagi di Settings)")
        chosen = menu.exec(event.globalPos())
        if chosen is act:
            self.hide_requested.emit()