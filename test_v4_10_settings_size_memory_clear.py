"""v4.10 — Slider ukuran avatar di Settings, tombol 'Delete all memories' (cadangan + konfirmasi), rapikan tes v4.7.
Tes OFFLINE & hermetik: DB sementara, .env di-mock; memory.db / .env / vtube_token.json asli tak disentuh.
Uji manual main_gui.py = NOT YET VERIFIED sampai Teacher melapor.
"""
import ast
import hashlib
import inspect
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")
for _name in ("sounddevice", "faster_whisper"):
    try:
        __import__(_name)
    except (ImportError, OSError):
        sys.modules[_name] = mock.MagicMock()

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
def src(obj): return inspect.getsource(obj)
def vtuple(v): return tuple(int(x) for x in v.split("."))

results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))


class StubProvider(LanguageModelProvider):
    def __init__(self, reply): self.reply = reply
    def generate(self, contents): return self.reply


def rows(db, table):
    c = sqlite3.connect(db)
    try: return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally: c.close()


with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    from ui.avatar_window import AvatarWindow
    from ui.settings import SettingsPage
    from ui.settings_service import SettingsService
    from ui.memory_admin_service import MemoryAdminError, MemoryAdminService
    import ui.window as W

    def pump(sec=0.05):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.005)

    def wheel(dy, pos=(50, 50)):
        return QWheelEvent(QPointF(*pos), QPointF(*pos), QPoint(0, 0), QPoint(0, dy), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)

    # sprite sederhana agar window avatar bisa tampil
    import struct, zlib
    def make_png(path):
        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        raw = b"".join(b"\x00" + bytes((200, 120, 160)) * 16 for _ in range(16))
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    SP = TMP / "sp"; SP.mkdir()
    for e in ("neutral",):
        for m in ("closed", "open"): make_png(SP / f"{e}_{m}.png")

    # ================= T01 SettingsPage: slider ukuran =================
    svc = SettingsService()
    page = SettingsPage(svc)
    sl = page._avatar_size_slider
    check("T01 slider: rentang 50..200, langkah 5 (konstanta), awal 100%", (sl.minimum(), sl.maximum()) == (50, 200) and sl.singleStep() == K.AVATAR_SIZE_SLIDER_STEP_PERCENT == 5 and sl.value() == 100)
    got = []; page.avatar_scale_requested.connect(got.append)
    sl.setValue(150)
    check("T01 geser slider ke 150 -> sinyal 1.5 & label 'Avatar size: 150%'", got == [1.5] and page._avatar_size_label.text() == "Avatar size: 150%")
    got.clear(); page.set_avatar_scale_display(0.75)
    check("T01 set_avatar_scale_display(0.75): slider 75 & label ikut, TANPA sinyal balik", sl.value() == 75 and page._avatar_size_label.text() == "Avatar size: 75%" and got == [])
    page.set_avatar_scale_display(9.0); a = sl.value(); page.set_avatar_scale_display("x"); page.set_avatar_scale_display(None)
    check("T01 skala di luar batas dijepit slider (200); nilai sampah diabaikan", a == 200 and sl.value() == 200 and got == [])
    check("T01 slider & tombol hapus ada di Settings; tombol memicu clear_memory_requested", page._clear_memory_button.text().startswith("Delete all memories"))
    clicks = []; page.clear_memory_requested.connect(lambda: clicks.append(1)); page._clear_memory_button.click()
    check("T01 klik tombol 'Delete all memories…' memancarkan sinyal sekali (Settings tidak menghapus apa pun sendiri)", clicks == [1])

    # ================= T02 AvatarWindow.scale_changed =================
    w = AvatarWindow(SP, enabled=True); w.set_host_visible(True); pump(0.03)
    ev = []; w.scale_changed.connect(ev.append)
    w.set_scale(1.2); w.set_scale(1.2); w.set_scale(1.2001)
    check("T02 scale_changed: sekali per perubahan nyata (1.2); no-op & selisih di bawah 0.01 tak memancarkan", ev == [1.2])
    w.set_scale(9.0); w.set_scale(9.5)
    check("T02 di atas batas -> 2.0 sekali; berikutnya (tetap 2.0) tak memancarkan", ev == [1.2, 2.0])
    ev.clear(); w.reset_geometry()
    check("T02 reset_geometry -> 1.0 dipancarkan", ev == [1.0] and w.scale == 1.0)
    w.shutdown()

    # ================= T03 MemoryManager.backup_to =================
    db_a = TMP / "a.db"; mm = MemoryManager(db_path=db_a)
    mm.save_memory("general", "Teacher suka kopi"); mm.save_memory("general", "Teacher suka kucing")
    mm.save_session_episode("ringkasan", ["a"], 3)
    h_before = sha(db_a)
    dest = mm.backup_to(TMP / "bk" / "sub" / "b.db")
    check("T03 backup_to membuat folder bertingkat & berkas SQLite valid dengan baris yang sama", dest.exists() and rows(dest, "memories") == 2 and rows(dest, "session_episodes") == 1)
    check("T03 database sumber tak berubah oleh backup", sha(db_a) == h_before)
    mm2 = MemoryManager(db_path=dest)
    check("T03 backup bisa dibuka oleh MemoryManager & isinya sama", {m.content for m in mm2.load_memories(limit=10)} == {"Teacher suka kopi", "Teacher suka kucing"})

    # ================= T04 Companion.backup_memories & clear =================
    def make_comp(db):
        comp = Companion.__new__(Companion)
        comp._conversation = Conversation(); comp._memory_manager = MemoryManager(db_path=db)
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
        return comp

    def seed(db):
        m = MemoryManager(db_path=db)
        m.save_memory("general", "fakta 1"); m.save_memory("general", "fakta 2"); m.save_memory("general", "fakta 3")
        m.save_session_episode("ep", ["t"], 2)

    db_c = TMP / "c.db"; seed(db_c); c = make_comp(db_c)
    b1 = c.backup_memories(TMP / "bk2"); b2 = c.backup_memories(TMP / "bk2")
    check("T04 backup_memories: nama 'memory_backup_<stempel>.db'; panggilan kedua pada detik yang sama TIDAK menimpa", re.fullmatch(r"memory_backup_\d{8}_\d{6}(_\d+)?\.db", b1.name) and b1 != b2 and b1.exists() and b2.exists())
    check("T04 backup_memories tidak menghapus apa pun (3 memori + 1 episode tetap)", rows(db_c, "memories") == 3 and rows(db_c, "session_episodes") == 1)

    # ================= T05 MemoryAdminService =================
    calls = []
    fake = mock.MagicMock()
    fake.backup_memories.side_effect = lambda d: (calls.append("backup"), Path(d) / "x.db")[1]
    fake.clear_memories.side_effect = lambda: calls.append("clear")
    adm = MemoryAdminService(fake, TMP / "bk3")
    out = adm.backup_and_clear()
    check("T05 urutan WAJIB: backup dulu, baru clear; mengembalikan path cadangan", calls == ["backup", "clear"] and out == TMP / "bk3" / "x.db" and adm.backup_dir == TMP / "bk3")
    calls.clear(); fake.backup_memories.side_effect = RuntimeError("disk penuh")
    try: adm.backup_and_clear(); raised = None
    except MemoryAdminError as e: raised = str(e)
    check("T05 cadangan GAGAL -> MemoryAdminError & clear TIDAK dipanggil sama sekali", raised and "tidak ada memori yang dihapus" in raised and fake.clear_memories.call_count == 1)
    fake.backup_memories.side_effect = lambda d: Path(d) / "y.db"; fake.clear_memories.side_effect = RuntimeError("terkunci")
    try: adm.backup_and_clear(); raised2 = None
    except MemoryAdminError as e: raised2 = str(e)
    check("T05 clear gagal -> MemoryAdminError menyebut nama cadangan", raised2 and "y.db" in raised2)

    # ================= T06 MainWindow: alur lengkap =================
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision
    BK = TMP / "bk_win"

    def build_window(db, geom=(None, None, 1.0)):
        comp = make_comp(db)
        perf = PerformanceTracker()
        vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m")
        with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
             mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(SP)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", True), \
             mock.patch.object(W, "AVATAR_WINDOW_X", geom[0]), mock.patch.object(W, "AVATAR_WINDOW_Y", geom[1]), \
             mock.patch.object(W, "AVATAR_WINDOW_SCALE", geom[2]), mock.patch.object(W, "MEMORY_BACKUP_DIR", str(BK)), \
             mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", True):
            win = W.MainWindow(comp, vision, perf)
        return win

    def dispose(win):
        win._autonomous_timer.stop(); win._avatar_window.shutdown(); win.hide(); app.processEvents()

    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as env_write, \
         mock.patch.object(QMessageBox, "information", mock.MagicMock()) as info_box, \
         mock.patch.object(QMessageBox, "critical", mock.MagicMock()) as crit_box:
        db_w = TMP / "w.db"; seed(db_w)
        win = build_window(db_w, geom=(40, 50, 0.75)); aw = win._avatar_window; sp = win._settings_page
        win.resize(900, 600); win.show(); pump(0.1)
        check("T06 slider disinkronkan dengan skala awal dari .env (0.75 -> 75%)", sp._avatar_size_slider.value() == 75 and sp._avatar_size_label.text() == "Avatar size: 75%")
        sp._avatar_size_slider.setValue(150); pump(0.03)
        check("T06 slider 150 -> window avatar 450x660 (rasio terkunci) tanpa gelung balik", aw.scale == 1.5 and (aw.width(), aw.height()) == (450, 660) and sp._avatar_size_slider.value() == 150)
        app.sendEvent(aw, wheel(120)); pump(0.03)
        check("T06 roda mouse (+1 notch) -> slider ikut ke 160%", abs(aw.scale - 1.6) < 1e-9 and sp._avatar_size_slider.value() == 160)
        aw.reset_geometry(); pump(0.03)
        check("T06 Reset posisi & ukuran -> slider kembali 100%", sp._avatar_size_slider.value() == 100 and sp._avatar_size_label.text() == "Avatar size: 100%")
        sp._avatar_size_slider.setValue(200); sp._avatar_size_slider.setValue(50); pump(0.03)
        check("T06 slider ujung 200 lalu 50 -> window 150x220 (batas bawah)", (aw.width(), aw.height()) == (150, 220))
        aw.flush_persist()
        keys = {c.args[0]: c.args[1] for c in env_write.call_args_list if str(c.args[0]).startswith("ARONA_AVATAR_WINDOW")}
        check("T06 skala dari slider tersimpan lewat jalur v4.9 (ARONA_AVATAR_WINDOW_SCALE=0.50)", keys.get("ARONA_AVATAR_WINDOW_SCALE") == "0.50")

        # --- hapus memori ---
        win._memory_page._loaded_once = True; win._memory_page._load_recent(); n_cards_before = win._memory_page._list_view._list_layout.count()
        win._memory_page._show_detail(win._companion.list_memories(limit=5)[0]); detail_shown = win._memory_page._stack.currentWidget() is win._memory_page._detail_view
        refresh = mock.MagicMock(wraps=win._memory_page.refresh); win._memory_page.refresh = refresh
        win.statusBar().clearMessage()
        for label, ret in (("dibatalkan (tombol Cancel)", ("HAPUS", False)), ("kata salah huruf kecil", ("hapus", True)), ("kosong", ("", True)), ("kata lain", ("YA", True))):
            with mock.patch.object(QInputDialog, "getText", return_value=ret):
                sp.clear_memory_requested.emit()
            check(f"T06 konfirmasi {label}: memori TIDAK dihapus & tak ada cadangan", rows(db_w, "memories") == 3 and rows(db_w, "session_episodes") == 1 and not BK.exists())
        check("T06 batal -> halaman Memory tidak di-refresh; tak ada dialog hasil", refresh.call_count == 0 and info_box.call_count == 0 and crit_box.call_count == 0)
        with mock.patch.object(QInputDialog, "getText", return_value=("  HAPUS ", True)) as gt:
            sp.clear_memory_requested.emit()
        check("T06 dialog memuat kata konfirmasi HAPUS", K.MEMORY_CLEAR_CONFIRM_WORD == "HAPUS" and "HAPUS" in gt.call_args.args[2])
        bks = list(BK.glob("memory_backup_*.db"))
        check("T06 kata benar: memories & session_episodes kosong (database kerja)", rows(db_w, "memories") == 0 and rows(db_w, "session_episodes") == 0)
        check("T06 satu cadangan dibuat di folder cadangan & berisi data LAMA (3 memori, 1 episode)", len(bks) == 1 and rows(bks[0], "memories") == 3 and rows(bks[0], "session_episodes") == 1)
        check("T06 sesudahnya: halaman Memory di-refresh sekali, status bar & dialog info memuat path cadangan", refresh.call_count == 1 and "dihapus" in win.statusBar().currentMessage() and info_box.call_count == 1 and bks[0].name in info_box.call_args.args[2])
        check("T06 halaman Memory (data nyata): sebelumnya 3 kartu & sedang di tampilan detail; sesudah hapus: kembali ke daftar & 0 kartu", n_cards_before == 3 and detail_shown and win._memory_page._stack.currentWidget() is win._memory_page._list_view and win._memory_page._list_view._list_layout.count() == 0)
        # refresh() halaman Memory: hanya bila sudah pernah dimuat
        pg = win._memory_page; pg._handle_refresh = mock.MagicMock(); pg._loaded_once = False; pg.refresh()
        a_cnt = pg._handle_refresh.call_count; pg._loaded_once = True; pg.refresh()
        check("T06 MemoryPage.refresh(): belum pernah dimuat -> tak memuat; sudah dimuat -> memuat ulang sekali", a_cnt == 0 and pg._handle_refresh.call_count == 1)
        # gagal cadangan -> tak ada yang dihapus
        db_w2 = TMP / "w2.db"; seed(db_w2); win2 = build_window(db_w2)
        win2._companion.backup_memories = mock.Mock(side_effect=OSError("tak bisa tulis")); r2 = mock.MagicMock(); win2._memory_page.refresh = r2; info_before = info_box.call_count
        with mock.patch.object(QInputDialog, "getText", return_value=("HAPUS", True)):
            win2._settings_page.clear_memory_requested.emit()
        check("T06 cadangan gagal: memori utuh (3 & 1), dialog error tampil, kursor tunggu dipulihkan", rows(db_w2, "memories") == 3 and rows(db_w2, "session_episodes") == 1 and crit_box.call_count == 1 and QApplication.overrideCursor() is None)
        check("T06 cadangan gagal: halaman Memory TIDAK di-refresh & dialog sukses TIDAK tampil", r2.call_count == 0 and info_box.call_count == info_before)
        dispose(win2); dispose(win)

    # ================= T07 kebijakan read-only Memory GUI utuh =================
    svc_src = (ROOT / "ui" / "memory_service.py").read_text(encoding="utf-8"); mui_src = (ROOT / "ui" / "memory.py").read_text(encoding="utf-8")
    def idents(text):
        t = ast.parse(text); out = set()
        for n in ast.walk(t):
            if isinstance(n, ast.Attribute): out.add(n.attr)
            elif isinstance(n, ast.Name): out.add(n.id)
            elif isinstance(n, (ast.FunctionDef, ast.ClassDef)): out.add(n.name)
        return out
    FORBID = {"clear_all", "clear_memories", "clear_session_episodes", "backup_memories", "backup_and_clear", "MemoryAdminService", "MemoryAdminError", "delete_memory", "save_memory", "update_memory"}
    check("T07 MemoryService & ui/memory.py tetap read-only: kode tak memakai clear/backup/admin/delete/save/update (hanya refresh() baca ulang)", not (idents(svc_src) & FORBID) and not (idents(mui_src) & FORBID) and "refresh" in idents(mui_src))
    spy = mock.MagicMock()
    from ui.memory_service import MemoryService
    ms = MemoryService(spy); ms.list_recent(); ms.search("x")
    check("T07 MemoryService hanya memanggil list/search di Companion", {c[0] for c in spy.method_calls} <= {"list_memories", "search_memories"})
    set_tree = ast.parse((ROOT / "ui" / "settings.py").read_text(encoding="utf-8"))
    imps = [(n.module if isinstance(n, ast.ImportFrom) else n.names[0].name) or "" for n in ast.walk(set_tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    check("T07 SettingsPage tak mengimpor Companion/ai/MemoryManager/MemoryAdmin (hanya MEMINTA lewat sinyal)", not any(re.match(r"(ai|database|ui\.memory)", m) for m in imps))
    check("T07 hanya MainWindow yang memakai MemoryAdminService; Companion yang melakukan cadangan/clear", "MemoryAdminService" in (ROOT / "ui" / "window.py").read_text(encoding="utf-8") and "sqlite" not in (ROOT / "ui" / "memory_admin_service.py").read_text(encoding="utf-8"))

    # ================= T08 invarian =================
    check("T08 VERSION >= 4.10.0", vtuple(K.VERSION) >= (4, 10, 0))
    check("T08 CONVERSATION_HISTORY_MAX_MESSAGES None (proses bersih)", subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.CONVERSATION_HISTORY_MAX_MESSAGES)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "CONVERSATION_HISTORY_MAX_MESSAGES"}, capture_output=True, text=True).stdout.strip() == "None")
    check("T08 database/memory.db asli, vtube_token.json & .env Teacher tak berubah selama tes ini", sha(REAL_DB) == DB0 and sha(TOKEN) == TOK0 and sha(REAL_ENV) == ENV0)
    check("T08 tidak ada tabel SQLite baru & tidak ada thread/LLM baru di berkas v4.10", "CREATE TABLE" not in (ROOT / "ui" / "memory_admin_service.py").read_text(encoding="utf-8") and not re.search(r"QThread|threading|\.generate\(", (ROOT / "ui" / "memory_admin_service.py").read_text(encoding="utf-8")))
    from automation import ALL_ACTION_TYPES
    check("T08 tidak ada jenis aksi baru (tetap 8)", len(ALL_ACTION_TYPES) == 8)
    av_files = [f for f in os.listdir(ROOT / "avatar") if f.endswith(".py")]
    check("T08 avatar/ tetap murni tanpa PySide6/ui", all(not any(isinstance(n, (ast.Import, ast.ImportFrom)) and re.match(r"(PySide6|ui)\b", (n.module if isinstance(n, ast.ImportFrom) else n.names[0].name) or "") for n in ast.walk(ast.parse((ROOT / "avatar" / f).read_text(encoding="utf-8")))) for f in av_files))
    t47 = (ROOT / "test_v4_7_avatar_panel.py").read_text(encoding="utf-8")
    check("T08 tes v4.7: dispose() menunggu semua QThread selesai (rapikan pesan 'QThread: Destroyed')", "_t.wait(3000)" in t47 and "isinstance(v, QThread)" in t47)
    readme = (ROOT / "README.md").read_text(encoding="utf-8"); hand = (ROOT / "ARONA_HANDOFF_CONTEXT.md").read_text(encoding="utf-8")
    check("T08 README: v4.10, slider ukuran, Delete all memories, cadangan & perintah tes", "v4.10.0" in readme and "Delete all memories" in readme and "database/backups" in readme and "test_v4_10_settings_size_memory_clear.py" in readme)
    check("T08 HANDOFF: v4.10, memory_admin_service, backup_memories & tes v4.10 tercatat", "v4.10" in hand and "memory_admin_service" in hand and "backup_memories" in hand and "test_v4_10_settings_size_memory_clear.py" in hand)
    for f in ("ui/memory_admin_service.py", "ui/settings.py", "ui/memory.py", "ui/window.py", "ui/avatar_window.py", "ai/companion.py", "database/memory_manager.py", "config/constants.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline="")
        tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        check(f"T08 {f}: tanpa definisi ganda & CRLF konsisten", not dup and text.count("\r\n") == text.count("\n"))
    skip("T09 Windows main_gui.py: slider ukuran dua arah, Delete all memories (konfirmasi HAPUS, cadangan, halaman Memory kosong), + v4.4 skenario C", "NOT YET VERIFIED — menunggu laporan Teacher")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)
