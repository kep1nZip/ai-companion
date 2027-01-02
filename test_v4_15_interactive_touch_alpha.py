"""Tes deterministik & hermetik untuk V4.15: Headpat, Poke, Multi-Poke, Voice Option A, & Alpha Sanitizer."""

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
res_body = None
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
painter.drawEllipse(25, 30, 70, 100)
painter.setBrush(QColor(5, 5, 8, 255))
painter.drawEllipse(45, 65, 10, 10)
painter.end()

check("T04 Gambar berlatar hitam kotak terdeteksi butuh sanitasi", needs_dark_background_removal(opaque_img) is True)
cleaned_img, removed_cnt = sanitize_dark_background_qimage(opaque_img)
check("T04 Sudut luar menjadi transparan penuh (alpha == 0)", removed_cnt > 1000 and cleaned_img.pixelColor(0, 0).alpha() == 0)
check("T04 Pupil gelap di dalam wajah TETAP utuh buram (alpha == 255)", cleaned_img.pixelColor(50, 70).alpha() == 255)
check("T04 Gambar yang sudah transparan dilewati tanpa modifikasi", needs_dark_background_removal(cleaned_img) is False)

# ================= T05: [GUI] Opsi A ? Ekspresi + Reaksi Suara di MainWindow =================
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
        win._voice_manager.set_speech_enabled(True)
        spoken_calls: list[str] = []
        win._speak_text = lambda txt: spoken_calls.append(txt)

        win._avatar_panel.touch_triggered.emit("headpat")
        check(
            "T05 [GUI] Headpat mode Normal -> ekspresi happy + memicu reaksi suara Opsi A",
            win._avatar_panel.expression == "happy" and len(spoken_calls) == 1 and "Pink Heart Halo" in spoken_calls[-1],
        )

        comp.set_nsfw_enabled(True)
        win._last_touch_voice_time = 0.0
        win._avatar_panel.touch_triggered.emit("headpat")
        check(
            "T05 [GUI] Headpat mode NSFW 18+ -> ekspresi naughty + dialog dewasa",
            win._avatar_panel.expression == "naughty" and len(spoken_calls) == 2 and "sayang" in spoken_calls[-1].lower(),
        )

        win._avatar_panel.touch_triggered.emit("multi_poke")
        check(
            "T05 [GUI] Multi-poke -> ekspresi angry + suara ngambek",
            win._avatar_panel.expression == "angry" and len(spoken_calls) == 3 and "Red Irregular Halo" in spoken_calls[-1],
        )

        aw = win._avatar_window
        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(150, 220),
            QPointF(150, 220),
            QPointF(250, 320),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(150, 220),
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
    print("?" if ok else "?", name)
    if not ok:
        failed += 1
print(f"Total: {len(results)} | Passed: {len(results) - failed} | Failed: {failed}")
raise SystemExit(1 if failed else 0)
