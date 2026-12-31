"""Standalone Qt test runner for Arona 2.5D ExpressiveSpriteWidget using real assets/avatar PNGs."""

from __future__ import annotations

import math
import sys
import time

try:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QVBoxLayout, QWidget
except ImportError:
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QVBoxLayout, QWidget
    except ImportError:
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QApplication, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ui.expressive_sprite_widget import ExpressiveSpriteWidget


class PreviewWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Arona 2.5D Qt Live Preview")
        self.resize(460, 580)
        self.setStyleSheet("background-color: #0f172a; color: #f1f5f9;")

        layout = QVBoxLayout(self)
        self.sprite = ExpressiveSpriteWidget(self)
        layout.addWidget(self.sprite, stretch=1)

        row1 = QHBoxLayout()
        row2 = QHBoxLayout()
        expressions = ["neutral", "angry", "happy", "excited", "embarrassed", "thinking", "sad", "naughty"]
        for idx, expr in enumerate(expressions):
            btn = QPushButton(expr)
            btn.setStyleSheet(
                "QPushButton { background: #1e293b; border: 1px solid #334155; "
                "border-radius: 6px; padding: 6px 10px; font-weight: 600; }"
                "QPushButton:hover { background: #334155; }"
            )
            btn.clicked.connect(lambda _checked=False, name=expr: self.sprite.set_expression(name))
            (row1 if idx < 4 else row2).addWidget(btn)

        layout.addLayout(row1)
        layout.addLayout(row2)

        self._talking = False
        self.talk_btn = QPushButton("Simulasi Lip-Sync: OFF")
        self.talk_btn.setStyleSheet(
            "QPushButton { background: #0284c7; border-radius: 6px; padding: 7px; font-weight: bold; }"
        )
        self.talk_btn.clicked.connect(self._toggle_talk)
        layout.addWidget(self.talk_btn)

        self._talk_timer = QTimer(self)
        self._talk_timer.setInterval(33)
        self._talk_timer.timeout.connect(self._step_talk)

    def _toggle_talk(self) -> None:
        self._talking = not self._talking
        self.talk_btn.setText(f"Simulasi Lip-Sync: {'ON' if self._talking else 'OFF'}")
        if self._talking:
            self._talk_timer.start()
        else:
            self._talk_timer.stop()
            self.sprite.set_mouth_open(0.0)

    def _step_talk(self) -> None:
        t = time.perf_counter()
        wave = math.sin(t * 15.0) * 0.5 + math.sin(t * 9.3) * 0.5
        gate = 1.0 if math.sin(t * 2.6) > -0.35 else 0.0
        self.sprite.set_mouth_open(max(0.0, wave * gate))


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = PreviewWindow()
    win.show()
    sys.exit(app.exec() if hasattr(app, "exec") else app.exec_())