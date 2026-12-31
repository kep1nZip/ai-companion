"""v4.8 — Avatar sebagai WINDOW TERPISAH (frameless, transparan, selalu di atas). Tes OFFLINE & hermetik.

Sprite = PNG buatan tes di folder sementara. Tak ada LLM/jaringan/VTube Studio/penulisan .env asli.
Uji manual main_gui.py = NOT YET VERIFIED sampai Teacher melapor.
"""
import ast
import hashlib
import os
import re
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")
for _name in ("sounddevice", "faster_whisper"):
    try:
        __import__(_name)
    except (ImportError, OSError):
        sys.modules[_name] = mock.MagicMock()

import ai.companion as comp_mod
from ai.companion import Companion
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.providers.base import LanguageModelProvider
from automation import ActionExecutor, AutomationPolicy
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from database.memory_manager import MemoryManager
from config import constants as K

ROOT = Path(__file__).resolve().parent
REAL_DB, REAL_ENV, TOKEN = ROOT / "database" / "memory.db", ROOT / ".env", ROOT / "config" / "vtube_token.json"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
DB0, ENV0, TOK0 = sha(REAL_DB), sha(REAL_ENV), sha(TOKEN)
def src(obj):
    import inspect
    return inspect.getsource(obj)

results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))


def make_png(path, w=16, h=16, rgba=None):
    """PNG valid. rgba=None -> RGB polos; rgba=(r,g,b,a) -> RGBA, tepi transparan & kotak tengah buram."""
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    if rgba is None:
        raw = b"".join(b"\x00" + bytes((200, 120, 160)) * w for _ in range(h)); ctype = 2
    else:
        rows = []
        for y in range(h):
            row = b"\x00"
            for x in range(w):
                inside = w // 4 <= x < 3 * w // 4 and h // 4 <= y < 3 * h // 4
                row += bytes(rgba[:3]) + bytes([rgba[3] if inside else 0])
            rows.append(row)
        raw = b"".join(rows); ctype = 6
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    Path(path).write_bytes(data)


def make_dir(root, exprs=("neutral", "happy"), rgba=None):
    d = Path(root); d.mkdir(parents=True, exist_ok=True)
    for e in exprs:
        for m in ("closed", "open"):
            make_png(d / f"{e}_{m}.png", rgba=rgba)
    return d


class StubProvider(LanguageModelProvider):
    def __init__(self, reply): self.reply = reply
    def generate(self, contents): return self.reply


with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    from PySide6.QtCore import QEvent, QPointF, Qt, QPoint
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QMenu
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    import ui.avatar_window as AWmod
    from ui.avatar_window import AvatarWindow
    from ui.avatar_panel import AvatarPanel

    def pump(sec=0.05):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.005)

    SP = make_dir(TMP / "sp")
    NONE_DIR = TMP / "none"; NONE_DIR.mkdir()

    # ================= T01 sifat window =================
    aw = AvatarWindow(SP, enabled=True)
    fl = aw.windowFlags()
    check("T01 window top-level (tanpa parent) & judul 'Arona Avatar'", aw.parentWidget() is None and aw.isWindow() and aw.windowTitle() == "Arona Avatar")
    check("T01 tanpa bingkai (FramelessWindowHint)", bool(fl & Qt.FramelessWindowHint))
    check("T01 selalu di atas (WindowStaysOnTopHint)", bool(fl & Qt.WindowStaysOnTopHint))
    check("T01 tak muncul di taskbar sebagai window kedua (Qt.Tool)", (fl & Qt.WindowType_Mask) == Qt.Tool)
    check("T01 tak memencuri fokus dari kotak ketik (DoesNotAcceptFocus + ShowWithoutActivating)", bool(fl & Qt.WindowDoesNotAcceptFocus) and aw.testAttribute(Qt.WA_ShowWithoutActivating))
    check("T01 latar transparan (WA_TranslucentBackground) & stylesheet latar transparan", aw.testAttribute(Qt.WA_TranslucentBackground) and "transparent" in aw.styleSheet())
    check("T01 menutup window avatar tidak mengakhiri aplikasi (WA_QuitOnClose=False)", not aw.testAttribute(Qt.WA_QuitOnClose))
    check("T01 ukuran dari konstanta (300x440) & berisi AvatarPanel v4.7 sebagai anak", (aw.width(), aw.height()) == (K.AVATAR_WINDOW_WIDTH, K.AVATAR_WINDOW_HEIGHT) == (300, 440) and isinstance(aw.panel, AvatarPanel) and aw.panel.parentWidget() is aw)

    # ================= T02 aturan tampil =================
    check("T02 sebelum jendela utama tampil: window avatar TIDAK tampil walau sprite valid", aw.panel.active and not aw.isVisible() and not aw.should_be_visible)
    aw.set_host_visible(True)
    check("T02 jendela utama tampil + panel aktif -> window avatar tampil", aw.isVisible() and aw.should_be_visible and aw.panel.idle_timer_active)
    aw.panel.set_enabled(False)
    check("T02 panel dimatikan -> window avatar ikut tersembunyi & timer berhenti", not aw.isVisible() and not aw.panel.idle_timer_active)
    aw.panel.set_enabled(True)
    check("T02 panel dinyalakan lagi -> window avatar muncul lagi", aw.isVisible() and aw.panel.idle_timer_active)
    aw.set_host_visible(False)
    check("T02 host disembunyikan -> window avatar tersembunyi", not aw.isVisible())
    aw.set_host_visible(True); aw.shutdown()
    check("T02 shutdown(): window tersembunyi, timer berhenti, tak muncul lagi walau host tampil", not aw.isVisible() and not aw.panel.idle_timer_active and not aw.should_be_visible)
    aw.set_host_visible(True); aw.panel.set_expression("happy")
    check("T02 setelah shutdown pembaruan ekspresi/mulut tak memunculkan window", not aw.isVisible())
    ne = AvatarWindow(NONE_DIR, enabled=True); ne.set_host_visible(True)
    check("T02 folder tanpa PNG valid: window TIDAK tampil (tak ada kotak kosong), tanpa error", not ne.isVisible() and not ne.panel.active)
    make_png(NONE_DIR / "neutral_closed.png"); ne.panel.reload_assets()
    check("T02 PNG ditaruh kemudian + reload: window muncul otomatis", ne.isVisible())
    (NONE_DIR / "neutral_closed.png").write_bytes(b"rusak"); ne.panel.reload_assets()
    check("T02 PNG jadi rusak + reload: window sembunyi lagi", not ne.isVisible())
    ne.shutdown()
    dis = AvatarWindow(SP, enabled=False); dis.set_host_visible(True)
    check("T02 enabled=False saat dibuat: window tak tampil", not dis.isVisible()); dis.shutdown()

    # ================= T03 penempatan =================
    from PySide6.QtGui import QGuiApplication
    pw = AvatarWindow(SP, enabled=True)
    area = QGuiApplication.primaryScreen().availableGeometry()
    pw.set_host_visible(True)
    gx, gy = pw.pos().x(), pw.pos().y()
    check("T03 penempatan awal = pojok kanan-bawah area layar (dengan margin) & seluruhnya di dalam layar",
          gx == area.right() - pw.width() - K.AVATAR_WINDOW_MARGIN + 1 and gy == area.bottom() - pw.height() - K.AVATAR_WINDOW_MARGIN + 1
          and gx >= area.left() and gy >= area.top())
    pw.move(40, 60); pw.hide(); pw._sync_visibility()
    check("T03 hide lalu tampil lagi: posisi hasil geser TIDAK dikembalikan ke default", pw.isVisible() and (pw.pos().x(), pw.pos().y()) == (40, 60))

    # ================= T04 geser (drag) =================
    def mouse(kind, local, glob, button=Qt.LeftButton, buttons=Qt.LeftButton):
        return QMouseEvent(kind, QPointF(*local), QPointF(*glob), button, buttons, Qt.NoModifier)
    pw.move(100, 100); start = pw.pos()
    app.sendEvent(pw, mouse(QEvent.MouseButtonPress, (50, 50), (150, 150)))
    app.sendEvent(pw, mouse(QEvent.MouseMove, (80, 90), (180, 190), Qt.NoButton))
    moved = pw.pos()
    check("T04 drag kiri: window bergeser persis mengikuti kursor (+30,+40)", (moved.x() - start.x(), moved.y() - start.y()) == (30, 40))
    app.sendEvent(pw, mouse(QEvent.MouseButtonRelease, (80, 90), (180, 190), Qt.LeftButton, Qt.NoButton))
    app.sendEvent(pw, mouse(QEvent.MouseMove, (200, 200), (300, 300), Qt.NoButton))
    check("T04 setelah tombol dilepas, gerak kursor tidak menyeret window", pw.pos() == moved)
    app.sendEvent(pw, mouse(QEvent.MouseButtonPress, (10, 10), (110, 110), Qt.RightButton, Qt.RightButton))
    app.sendEvent(pw, mouse(QEvent.MouseMove, (60, 60), (260, 260), Qt.NoButton, Qt.RightButton))
    check("T04 klik kanan tidak menyeret window", pw.pos() == moved)

    # ================= T05 menu klik-kanan =================
    sig = []; pw.hide_requested.connect(lambda: sig.append(1))
    class FakeMenu:
        choose = True
        def __init__(self, parent=None): self._acts = []
        def addAction(self, text): a = (text, object()); self._acts.append(a); return a[1]
        def addSeparator(self): return None
        def exec(self, pos): return next((o for t, o in self._acts if t.startswith("Sembunyikan")), None) if FakeMenu.choose else None
    class Ev:
        def globalPos(self): return QPoint(0, 0)
    with mock.patch.object(AWmod, "QMenu", FakeMenu):
        FakeMenu.choose = True; pw.contextMenuEvent(Ev()); n1 = len(sig)
        FakeMenu.choose = False; pw.contextMenuEvent(Ev()); n2 = len(sig)
    check("T05 menu klik-kanan 'Sembunyikan' -> hide_requested dipancarkan sekali; menutup menu tanpa memilih -> tidak", (n1, n2) == (1, 1))
    pw.shutdown()

    # ================= T06 transparansi nyata =================
    TR = make_dir(TMP / "tr", exprs=("neutral",), rgba=(255, 80, 120, 255))
    tw = AvatarWindow(TR, enabled=True); tw.set_host_visible(True); pump(0.1)
    tw.panel._on_idle_tick(); pump(0.05)
    img = tw.grab().toImage()
    corner = img.pixelColor(2, 2).alpha(); cx, cy = img.width() // 2, int(img.height() * 0.80)
    check("T06 PNG transparan: pojok window TRANSPARAN (alpha 0) dan tubuh sprite buram", img.hasAlphaChannel() and corner == 0 and any(img.pixelColor(x, y).alpha() > 200 for x in range(img.width() // 3, 2 * img.width() // 3, 4) for y in range(int(img.height() * 0.6), img.height() - 4, 4)))
    tw.shutdown()

    # ================= T07 MainWindow =================
    import ui.window as W
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision
    from ui.settings_service import SettingsService
    WIN_SP = make_dir(TMP / "win_sp", exprs=("neutral", "happy"))

    def build_window(assets_dir, enabled=True):
        comp = Companion.__new__(Companion)
        comp._conversation = Conversation(); comp._memory_manager = MemoryManager(db_path=str(TMP / f"w{time.monotonic_ns()}.db"))
        comp._recall_decision_history = []; comp._memory_decision_history = []; comp._MEMORY_HISTORY_LIMIT = 30
        comp._context_builder = ContextBuilder(); comp._performance = None; comp._last_recall_scores = {}
        comp._last_temporal_signals = None; comp._last_response_calibration = None
        comp._last_conversation_feedback = None; comp._last_memory_context_text = ""
        comp._gemini = StubProvider("Halo"); comp._ai_provider_name = "local"
        comp._vision = None; comp._routine = None; comp._initiative = None; comp._memory_provider = None
        comp._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE); comp._schedule_memory_extraction = mock.Mock()
        comp._automation_enabled = True
        comp._automation_policy = AutomationPolicy(allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=True, workspaces=(ROOT,))
        comp._automation_rules_cache = None; comp._issued_actions = {}; comp._turn_outcome = None; comp._last_action_status = ""
        comp._automation_executor = ActionExecutor(comp._automation_policy)
        comp.current_behavior_state = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
        perf = PerformanceTracker()
        vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m")
        with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
             mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(assets_dir)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", enabled), \
             mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", enabled), \
             mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()):
            win = W.MainWindow(comp, vision, perf)
        win._voice_manager._tts = mock.Mock(); win._voice_manager._player = mock.Mock(); win._voice_manager.set_speech_enabled(False)  # v4.12: hermetik, tanpa SpeakWorker/TTS asli
        return win, comp

    def dispose(w):
        w._autonomous_timer.stop(); w._avatar_window.shutdown(); w.hide(); app.processEvents()

    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as env_write:
        win, comp = build_window(WIN_SP)
        check("T07 [GUI] sebelum jendela utama ditampilkan, window avatar belum tampil (tak ada 'Arona melayang' lebih dulu)", not win._avatar_window.isVisible())
        win.resize(1000, 700); win.show(); pump(0.1); win._on_navigate("chat"); pump(0.05)
        aw2 = win._avatar_window
        check("T07 [GUI] setelah jendela utama tampil, window avatar tampil sebagai window TERPISAH", aw2.isVisible() and aw2.isWindow() and aw2.parentWidget() is None and aw2 is not win)
        check("T07 [GUI] halaman Chat TIDAK lagi memuat panel avatar tertanam (tak ada AvatarPanel di dalam pohon jendela utama)", not win.findChildren(AvatarPanel) and win._avatar_panel.window() is aw2)
        check("T07 [GUI] _avatar_panel adalah panel milik window avatar (jalur ekspresi/mulut v4.7 tetap tersambung)", win._avatar_panel is aw2.panel)
        win._on_reply_received("(Pink Heart Halo) Halo!")
        check("T07 [GUI] balasan -> ekspresi happy pada panel di window terpisah", aw2.panel.expression == "happy" and aw2.panel.current_sprite == WIN_SP / "happy_closed.png")
        w_chat = win._chat_area.width()
        cb = win._settings_page._avatar_panel_checkbox
        cb.setChecked(False); pump(0.05)
        check("T07 [GUI] Settings OFF: window avatar tersembunyi; lebar ChatArea tak berubah", not aw2.isVisible() and win._chat_area.width() == w_chat)
        check("T07 [GUI] Settings OFF menulis ARONA_AVATAR_PANEL_ENABLED=false (lewat service; .env asli tak disentuh)", any(c.args == ("ARONA_AVATAR_PANEL_ENABLED", "false") for c in env_write.call_args_list))
        cb.setChecked(True); pump(0.05)
        check("T07 [GUI] Settings ON: window avatar muncul lagi", aw2.isVisible() and aw2.panel.idle_timer_active)
        aw2.hide_requested.emit(); pump(0.05)
        check("T07 [GUI] menu klik-kanan 'Sembunyikan' = mematikan toggle Settings (centang lepas, window sembunyi, 'false' disimpan)", not cb.isChecked() and not aw2.isVisible() and not win._avatar_panel.enabled)
        cb.setChecked(True); pump(0.05)
        win._companion = mock.MagicMock(); win._vision = mock.MagicMock()
        win._perform_cleanup(); pump(0.05)
        check("T07 [GUI] _perform_cleanup (tutup/restart aplikasi): window avatar ditutup, timer berhenti, tak bisa tampil lagi", not aw2.isVisible() and not aw2.panel.idle_timer_active and not aw2.should_be_visible)
        cs = src(W.MainWindow._perform_cleanup)
        check("T07 sumber: cleanup memanggil _avatar_window.shutdown() sebelum stop_avatar(); showEvent memberi tahu window avatar", cs.index("_avatar_window.shutdown()") < cs.index("stop_avatar()") and "set_host_visible(True)" in src(W.MainWindow.showEvent))
        dispose(win)

        (TMP / "kosong").mkdir(exist_ok=True); win2, _ = build_window(TMP / "kosong")
        win2.resize(900, 600); win2.show(); pump(0.1)
        check("T07 [GUI] tanpa PNG valid: window avatar TIDAK tampil, jendela utama normal", not win2._avatar_window.isVisible() and win2._chat_area.isVisible())
        win2._on_reply_received("(Pink Heart Halo) hai"); win2._avatar_panel.set_mouth_value(1.0)
        check("T07 [GUI] pembaruan ekspresi/mulut tanpa PNG aman (tetap tidak tampil)", not win2._avatar_window.isVisible())
        make_png(TMP / "kosong" / "neutral_closed.png"); win2._avatar_panel.reload_assets(); pump(0.05)
        check("T07 [GUI] PNG ditaruh saat aplikasi jalan + reload -> window muncul", win2._avatar_window.isVisible())
        dispose(win2)
        win3, _ = build_window(WIN_SP, enabled=False)
        win3.resize(900, 600); win3.show(); pump(0.1)
        check("T07 [GUI] ARONA_AVATAR_PANEL_ENABLED=False saat start: window avatar tak tampil walau PNG ada", not win3._avatar_window.isVisible() and not win3._settings_page._avatar_panel_checkbox.isChecked())
        dispose(win3)

    # ================= T08 invarian =================
    vsrc = (ROOT / "ui" / "avatar_window.py").read_text(encoding="utf-8")
    check("T08 ui/avatar_window.py hanya jendela: tanpa LLM/DB/thread/jaringan/pemilihan sprite", not re.search(r"\.generate\(|sqlite|CREATE TABLE|QThread|threading|requests|socket|neutral_|resolve_expression|Emotion\b", vsrc))
    check("T08 VERSION == '4.8.0' & CONVERSATION_HISTORY_MAX_MESSAGES None (proses bersih)", tuple(int(p) for p in K.VERSION.split(".")) >= (4, 8, 0) and __import__("subprocess").run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.CONVERSATION_HISTORY_MAX_MESSAGES)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "CONVERSATION_HISTORY_MAX_MESSAGES"}, capture_output=True, text=True).stdout.strip() == "None")
    check("T08 database/memory.db asli, vtube_token.json & .env Teacher tak berubah selama tes ini", sha(REAL_DB) == DB0 and sha(TOKEN) == TOK0 and sha(REAL_ENV) == ENV0)
    from automation import ALL_ACTION_TYPES
    check("T08 tidak ada jenis aksi baru (tetap 8) & avatar/ tetap murni tanpa PySide6", len(ALL_ACTION_TYPES) == 8 and not any(re.search(r"^\s*(from|import)\s+(PySide6|ui)\b", (ROOT / "avatar" / f).read_text(encoding="utf-8"), re.M) for f in os.listdir(ROOT / "avatar") if f.endswith(".py")))
    check("T08 VTube Studio v4.5 tak tersentuh: avatar/vtube.py & avatar_manager.py tak mengenal AvatarWindow/AvatarPanel", not any(("AvatarWindow" in (ROOT / "avatar" / f).read_text(encoding="utf-8") or "AvatarPanel" in (ROOT / "avatar" / f).read_text(encoding="utf-8")) for f in ("vtube.py", "avatar_manager.py", "lipsync.py")))
    docs_ok = all("avatar_window" in (ROOT / d).read_text(encoding="utf-8") or "AvatarWindow" in (ROOT / d).read_text(encoding="utf-8") for d in ("README.md", "ARONA_HANDOFF_CONTEXT.md"))
    check("T08 README & HANDOFF menyebut window avatar terpisah (v4.8)", docs_ok)
    for f in ("ui/avatar_window.py", "ui/avatar_panel.py", "ui/window.py", "config/constants.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline="")
        tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        check(f"T08 {f}: tanpa definisi ganda & CRLF konsisten", not dup and text.count("\r\n") == text.count("\n"))
    skip("T09 Windows main_gui.py: window avatar terpisah, geser, selalu di atas, transparansi, klik kanan, toggle", "NOT YET VERIFIED — menunggu laporan Teacher")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)