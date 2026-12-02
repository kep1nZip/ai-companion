from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, QSize, Signal
from PySide6.QtGui import QPixmap, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QScrollArea,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFrame,
    QPushButton,
    QSizePolicy,
)

from automation.action_types import ACTION_LABELS, ActionProposal, format_action_summary

AVATAR_DIR = Path(__file__).resolve().parent.parent / "assets" / "avatar"
AVATAR_SIZE = 40

_USER_ICON_PATH = AVATAR_DIR / "icon-user.jpg"
_ARONA_ICON_PATH = AVATAR_DIR / "icon-arona.jpg"


def _load_circular_avatar(path: Path, size: int = AVATAR_SIZE) -> QPixmap:
    """Load gambar dan crop jadi bulat. Fallback ke placeholder abu-abu kalau file tidak ada."""
    source = QPixmap(str(path))

    if source.isNull():
        placeholder = QPixmap(size, size)
        placeholder.fill(Qt.transparent)
        painter = QPainter(placeholder)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(Qt.gray)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(0, 0, size, size)
        painter.end()
        return placeholder

    scaled = source.scaled(
        size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
    )

    x_offset = (scaled.width() - size) // 2
    y_offset = (scaled.height() - size) // 2
    cropped = scaled.copy(x_offset, y_offset, size, size)

    rounded = QPixmap(size, size)
    rounded.fill(Qt.transparent)

    painter = QPainter(rounded)
    painter.setRenderHint(QPainter.Antialiasing)

    path_clip = QPainterPath()
    path_clip.addEllipse(0, 0, size, size)
    painter.setClipPath(path_clip)
    painter.drawPixmap(0, 0, cropped)
    painter.end()

    return rounded


class AvatarLabel(QLabel):
    def __init__(self, pixmap: QPixmap):
        super().__init__()
        self.setPixmap(pixmap)
        self.setFixedSize(QSize(AVATAR_SIZE, AVATAR_SIZE))
        self.setAlignment(Qt.AlignTop)


class ChatBubble(QFrame):
    """Satu gelembung pesan, milik Teacher atau Arona."""

    def __init__(self, text: str, is_user: bool, timestamp: Optional[datetime] = None):
        super().__init__()
        self.setObjectName("userBubble" if is_user else "aronaBubble")

        label = QLabel(text)
        label.setWordWrap(True)
        label.setObjectName("bubbleLabel")
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._label = label

        # Lebar bubble mengikuti panjang teks (maks 460px) — tanpa ini QLabel
        # word-wrap menyempit jadi kolom sempit.
        self._apply_label_width(text)

        # Timestamp kecil di bawah teks (jam:menit); tooltip = tanggal + detik.
        # Waktu pesan DITENTUKAN saat bubble dibuat (percakapan tidak di-persist).
        sent_at = timestamp or datetime.now()
        time_label = QLabel(sent_at.strftime("%H:%M"))
        time_label.setObjectName("bubbleTime")
        time_label.setToolTip(sent_at.strftime("%d/%m/%Y %H:%M:%S"))
        time_label.setAlignment((Qt.AlignRight if is_user else Qt.AlignLeft) | Qt.AlignVCenter)
        self._time_label = time_label

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(3)
        layout.addWidget(label)
        layout.addWidget(time_label)

        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.setMaximumWidth(500)

    def _apply_label_width(self, text: str) -> None:
        text_width = max(self._label.fontMetrics().horizontalAdvance(line) for line in text.split("\n") or [""])
        self._label.setMinimumWidth(min(text_width + 8, 460))

    def text(self) -> str:
        return self._label.text()

    def set_text(self, text: str) -> None:
        """v4.0 — ganti teks bubble di tempat (dipakai streaming); lebar
        mengikuti aturan yang sama dengan saat bubble dibuat (maks 460px)."""
        self._label.setText(text)
        self._apply_label_width(text)

    def set_timestamp(self, sent_at: datetime) -> None:
        self._time_label.setText(sent_at.strftime("%H:%M"))
        self._time_label.setToolTip(sent_at.strftime("%d/%m/%Y %H:%M:%S"))

    def set_timestamp_visible(self, visible: bool) -> None:
        self._time_label.setVisible(visible)


class ActionConfirmCard(QFrame):
    """v4.2 — Kartu konfirmasi aksi desktop (gerbang eksplisit sebelum OS).

    Menampilkan jenis aksi, target PERSIS yang akan dijalankan (bentuk
    ternormalisasi dari policy), dan alasan dari Arona. Tidak ada eksekusi di
    sini: kartu hanya memancarkan `approved(proposal)` / `rejected(proposal)`.
    Semua label PlainText (teks dari LLM tidak boleh ditafsir sebagai HTML)."""

    approved = Signal(object)
    rejected = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("actionCard")
        self._proposal: Optional[ActionProposal] = None

        self._title = QLabel("Arona ingin menjalankan aksi ini. Izinkan?")
        self._title.setObjectName("actionCardTitle")
        self._title.setTextFormat(Qt.PlainText)

        self._type_label = QLabel()
        self._target_label = QLabel()
        self._reason_label = QLabel()
        for label in (self._type_label, self._target_label, self._reason_label):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setObjectName("actionCardBody")

        self._approve_button = QPushButton("Jalankan")
        self._approve_button.setObjectName("actionApproveButton")
        self._approve_button.setCursor(Qt.PointingHandCursor)
        self._approve_button.clicked.connect(self._on_approve)

        self._reject_button = QPushButton("Tolak")
        self._reject_button.setObjectName("actionRejectButton")
        self._reject_button.setCursor(Qt.PointingHandCursor)
        self._reject_button.clicked.connect(self._on_reject)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.setSpacing(10)
        buttons.addStretch()
        buttons.addWidget(self._reject_button)
        buttons.addWidget(self._approve_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(4)
        layout.addWidget(self._title)
        layout.addWidget(self._type_label)
        layout.addWidget(self._target_label)
        layout.addWidget(self._reason_label)
        layout.addLayout(buttons)

        self.hide()

    # ---- state ----
    def proposal(self) -> Optional[ActionProposal]:
        return self._proposal

    def has_pending(self) -> bool:
        return self._proposal is not None

    def show_proposal(self, proposal: ActionProposal) -> None:
        self._proposal = proposal
        self._type_label.setText("Aksi: " + ACTION_LABELS.get(proposal.action_type, proposal.action_type))
        self._target_label.setText("Target: " + format_action_summary(proposal))
        reason = proposal.reason.strip()
        self._reason_label.setText("Alasan: " + reason if reason else "")
        self._reason_label.setVisible(bool(reason))
        self._approve_button.setEnabled(True)
        self._reject_button.setEnabled(True)
        self.show()

    def dismiss(self) -> Optional[ActionProposal]:
        """Sembunyikan kartu TANPA memancarkan sinyal; kembalikan proposal
        yang sedang menunggu (atau None). Pemanggil yang memutuskan nasibnya."""
        proposal, self._proposal = self._proposal, None
        self._approve_button.setEnabled(False)
        self._reject_button.setEnabled(False)
        self.hide()
        return proposal

    # ---- klik ----
    def _on_approve(self) -> None:
        proposal = self.dismiss()  # tombol langsung nonaktif -> tak bisa klik dua kali
        if proposal is not None:
            self.approved.emit(proposal)

    def _on_reject(self) -> None:
        proposal = self.dismiss()
        if proposal is not None:
            self.rejected.emit(proposal)


class ChatArea(QScrollArea):
    """Area chat yang bisa di-scroll, auto-scroll ke pesan terbaru."""

    def __init__(self):
        super().__init__()
        self.setObjectName("chatArea")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._container.setObjectName("chatContainer")
        self._layout = QVBoxLayout(self._container)
        self._layout.setAlignment(Qt.AlignTop)
        self._layout.setSpacing(10)
        self._layout.setContentsMargins(16, 16, 16, 16)

        self.setWidget(self._container)

        self._user_avatar = _load_circular_avatar(_USER_ICON_PATH)
        self._arona_avatar = _load_circular_avatar(_ARONA_ICON_PATH)

        # v4.0 — bubble Arona yang sedang diisi streaming (satu pada satu waktu).
        self._streaming_bubble: Optional[ChatBubble] = None
        self._streaming_row: Optional[QWidget] = None
        self._streaming_text = ""

    def add_message(self, text: str, is_user: bool, timestamp: Optional[datetime] = None) -> None:
        self._add_bubble_row(ChatBubble(text, is_user, timestamp), is_user)

    def _add_bubble_row(self, bubble: ChatBubble, is_user: bool) -> QWidget:
        avatar = AvatarLabel(self._user_avatar if is_user else self._arona_avatar)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        if is_user:
            row.addStretch()
            row.addWidget(bubble)
            row.addWidget(avatar)
        else:
            row.addWidget(avatar)
            row.addWidget(bubble)
            row.addStretch()

        row_widget = QWidget()
        row_widget.setLayout(row)
        self._layout.addWidget(row_widget)

        QTimer.singleShot(0, self._scroll_to_bottom)
        return row_widget

    # ---------- Streaming (v4.0) ----------

    _STREAM_PLACEHOLDER = "…"

    def start_streaming_message(self) -> None:
        """Buat SATU bubble Arona kosong (placeholder "…") yang akan diisi
        `append_streaming_chunk()`. Widget dibuat sekali; chunk berikutnya
        hanya mengubah teks label di tempat. Timestamp disembunyikan sampai
        `finish_streaming_message()`. Memanggilnya saat ada stream aktif
        menutup stream sebelumnya apa adanya."""
        if self._streaming_bubble is not None:
            self.finish_streaming_message()
        bubble = ChatBubble(self._STREAM_PLACEHOLDER, is_user=False)
        bubble.set_timestamp_visible(False)
        self._streaming_bubble = bubble
        self._streaming_text = ""
        self._streaming_row = self._add_bubble_row(bubble, is_user=False)

    def has_streaming_message(self) -> bool:
        return self._streaming_bubble is not None

    def streaming_text(self) -> str:
        return self._streaming_text

    def append_streaming_chunk(self, chunk: str) -> None:
        """Tambah teks ke bubble streaming aktif. Chunk kosong diabaikan;
        tanpa stream aktif = no-op. Auto-scroll hanya bila posisi scroll
        sudah di dasar (Teacher yang scroll ke atas tidak ditarik turun)."""
        if self._streaming_bubble is None or not chunk:
            return
        scrollbar = self.verticalScrollBar()
        was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 40
        self._streaming_text += chunk
        self._streaming_bubble.set_text(self._streaming_text)
        if was_at_bottom:
            QTimer.singleShot(0, self._scroll_to_bottom)

    def finish_streaming_message(self, final_text: Optional[str] = None, timestamp: Optional[datetime] = None) -> None:
        """Selesaikan bubble streaming: teks akhir (default = hasil akumulasi),
        tampilkan timestamp HH:MM, lepaskan referensi stream."""
        bubble = self._streaming_bubble
        if bubble is None:
            return
        if final_text is not None and final_text != self._streaming_text:
            self._streaming_text = final_text
            bubble.set_text(final_text)
        bubble.set_timestamp(timestamp or datetime.now())
        bubble.set_timestamp_visible(True)
        self._streaming_bubble = None
        self._streaming_row = None
        self._streaming_text = ""
        QTimer.singleShot(0, self._scroll_to_bottom)

    def abort_streaming_message(self) -> None:
        """Buang bubble streaming yang belum menerima teks sama sekali
        (mis. error sebelum token pertama)."""
        row = self._streaming_row
        self._streaming_bubble = None
        self._streaming_row = None
        self._streaming_text = ""
        if row is not None:
            self._layout.removeWidget(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()

    def clear_messages(self) -> None:
        self._streaming_bubble = None
        self._streaming_row = None
        self._streaming_text = ""
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _scroll_to_bottom(self) -> None:
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())