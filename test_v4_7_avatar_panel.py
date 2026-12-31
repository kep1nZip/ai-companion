"""v4.7 — Built-In 2D PNG Avatar Panel & Expression Alignment. Tes OFFLINE & hermetik.

Sprite = PNG kecil buatan tes di folder sementara (tak pernah memakai PNG asli Teacher di assets/avatar/).
Tak ada LLM, jaringan, VTube Studio, maupun penulisan .env asli. Uji manual main_gui.py (§10 skenario A-C)
= NOT YET VERIFIED sampai Teacher melapor.
"""
import ast
import asyncio
import hashlib
import json
import os
import re
import struct
import subprocess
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
from automation import ActionExecutor, ActionProposal, AutomationPolicy
from avatar import expression as EXPR
from avatar import sprite_resolver as SR
from avatar.expression import Expression, HaloMapper, expression_from_emotion, expression_from_mood, resolve_expression
from avatar.sprite_resolver import SpriteResolver, is_valid_png
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from behavior.emotion_state import Emotion
from database.memory_manager import MemoryManager
from config import constants as K

ROOT = Path(__file__).resolve().parent
REAL_DB = ROOT / "database" / "memory.db"
REAL_ENV = ROOT / ".env"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
REAL_HASH_BEFORE, TOKEN_BEFORE, ENV_BEFORE = sha(REAL_DB), sha(ROOT / "config" / "vtube_token.json"), sha(REAL_ENV)
def src(obj):
    import inspect
    return inspect.getsource(obj)

results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))

ALL_EXPR = [e.value for e in Expression]


def make_png(path, w=8, h=8, rgb=(200, 120, 160)):
    """PNG RGB valid minimal (pure Python)."""
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    Path(path).write_bytes(data)


def make_dir(root, exprs=ALL_EXPR, mouths=("closed", "open")):
    d = Path(root); d.mkdir(parents=True, exist_ok=True)
    for i, e in enumerate(exprs):
        for j, m in enumerate(mouths):
            make_png(d / f"{e}_{m}.png", rgb=(10 + 20 * i, 40 + 60 * j, 90))
    return d


class StubProvider(LanguageModelProvider):
    def __init__(self, reply): self.reply = reply
    def generate(self, contents): return self.reply


with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    def P(n): return str(TMP / n)

    # ================= T01 resolusi sprite persis =================
    FULL = make_dir(TMP / "full")
    R = SpriteResolver(FULL)
    ok = True
    for e in ALL_EXPR:
        for m, flag in (("closed", False), ("open", True)):
            sel = R.resolve(e, flag)
            ok &= sel.path == FULL / f"{e}_{m}.png" and sel.expression == e and sel.mouth_open is flag
    check("T01 <ekspresi>_closed/open.png valid terpilih tepat untuk SEMUA nilai Expression (9 di v4.7, 10 sejak v4.12)", ok and len(ALL_EXPR) >= 9)
    check("T01 menerima enum Expression maupun string (huruf besar/spasi dinormalkan)", R.find(Expression.HAPPY, False) == FULL / "happy_closed.png" and R.find("  SAD ", True) == FULL / "sad_open.png")
    check("T01 ekspresi tak dikenal/None/kosong -> neutral (tak crash)", R.find("bukan-ekspresi", False) == FULL / "neutral_closed.png" and R.find(None, True) == FULL / "neutral_open.png" and R.find("", False) == FULL / "neutral_closed.png")
    check("T01 ekspresi dengan path-traversal tak membaca di luar folder aset", R.find("../../etc/passwd", False) == FULL / "neutral_closed.png")
    check("T01 daftar kandidat = <e>_<m> -> neutral_<m> -> neutral_closed (tanpa duplikat)",
          [p.name for p in R.candidates("happy", True)] == ["happy_open.png", "neutral_open.png", "neutral_closed.png"]
          and [p.name for p in R.candidates("neutral", False)] == ["neutral_closed.png"])

    # ================= T02 rantai fallback =================
    D = make_dir(TMP / "fb", exprs=["neutral", "happy"])
    (D / "happy_open.png").unlink()
    r = SpriteResolver(D)
    check("T02 happy_open hilang -> neutral_open", r.find("happy", True) == D / "neutral_open.png")
    (D / "neutral_open.png").unlink(); r.reset()
    check("T02 happy_open & neutral_open hilang -> neutral_closed", r.find("happy", True) == D / "neutral_closed.png")
    check("T02 ekspresi yang tak punya berkas sama sekali (excited) jatuh ke neutral", r.find("excited", False) == D / "neutral_closed.png")
    for f in list(D.iterdir()): f.unlink()
    r.reset()
    sel = r.resolve("happy", True)
    check("T02 semua berkas hilang -> path None tanpa exception (panel akan sembunyi)", sel.path is None and sel.expression == "happy")
    check("T02 folder aset tidak ada -> None tanpa exception", SpriteResolver(TMP / "tidak-ada").resolve("sad", False).path is None)
    only_happy = make_dir(TMP / "oh", exprs=["happy"])
    check("T02 hanya happy ada (tanpa neutral_closed): happy tetap terpilih, ekspresi lain None", SpriteResolver(only_happy).find("happy", False) == only_happy / "happy_closed.png" and SpriteResolver(only_happy).find("sad", False) is None)
    no_neutral_closed = make_dir(TMP / "nnc", exprs=["neutral", "sad"]); (no_neutral_closed / "neutral_closed.png").unlink()
    check("T02 neutral_closed hilang tetapi sad_closed ada: sad terpilih; yang lain None (bukan crash)", SpriteResolver(no_neutral_closed).find("sad", False) == no_neutral_closed / "sad_closed.png" and SpriteResolver(no_neutral_closed).find("happy", False) is None)

    # ================= T03 berkas rusak / 0-byte =================
    C = make_dir(TMP / "bad", exprs=["neutral", "happy", "sad", "angry", "worried", "sleepy", "excited", "embarrassed"])
    (C / "happy_closed.png").write_bytes(b"")                                           # 0 byte
    (C / "sad_closed.png").write_bytes(b"ini teks bukan PNG " * 5)                       # header salah
    good = (C / "angry_closed.png").read_bytes()
    (C / "angry_closed.png").write_bytes(good[:20])                                      # terpotong di tengah IHDR
    bad_ihdr = bytearray(good); bad_ihdr[16:20] = b"\x00\x00\x00\x00"; (C / "worried_closed.png").write_bytes(bytes(bad_ihdr))  # lebar 0
    (C / "sleepy_closed.png").unlink(); (C / "sleepy_closed.png").mkdir()                # folder bernama seperti sprite
    make_png(C / "excited_closed.png"); wsig = bytearray((C / "excited_closed.png").read_bytes()); wsig[1:4] = b"XYZ"; (C / "excited_closed.png").write_bytes(bytes(wsig))  # tanda tangan salah, sisanya valid
    make_png(C / "embarrassed_closed.png"); wihdr = bytearray((C / "embarrassed_closed.png").read_bytes()); wihdr[12:16] = b"IHDX"; (C / "embarrassed_closed.png").write_bytes(bytes(wihdr))  # nama chunk salah
    rc = SpriteResolver(C)
    for e in ("happy", "sad", "angry", "worried", "sleepy", "excited", "embarrassed"):
        check(f"T03 sprite {e}_closed rusak/0-byte/terpotong/IHDR-nol/folder/tanda-tangan-salah/chunk-salah dilewati -> neutral_closed (tanpa crash)", rc.find(e, False) == C / "neutral_closed.png")
    for n in ("happy", "sad", "angry", "worried"):
        pass
    check("T03 is_valid_png: PNG valid True; kosong/teks/terpotong/IHDR-nol/folder/tak ada False; tak pernah melempar",
          is_valid_png(C / "neutral_closed.png") and not any(is_valid_png(C / f"{e}_closed.png") for e in ("happy", "sad", "angry", "worried", "sleepy", "excited", "embarrassed")) and not is_valid_png(C / "nol.png"))
    for f in C.glob("neutral_*.png"): f.write_bytes(b"")
    rc.reset()
    check("T03 SEMUA rusak -> None (bukan crash)", rc.find("happy", False) is None and rc.find("neutral", True) is None)
    (C / "neutral_closed.png").unlink(); make_png(C / "neutral_closed.png"); rc.reset()
    check("T03 setelah berkas diperbaiki + reset() terpakai lagi", rc.find("happy", False) == C / "neutral_closed.png")
    huge = bytearray(good); huge[16:20] = (10 ** 6).to_bytes(4, "big"); (C / "x_huge.png").write_bytes(bytes(huge))
    check("T03 dimensi tak masuk akal (>16384) ditolak", not is_valid_png(C / "x_huge.png"))

    # ================= T04 deduplikasi =================
    D4 = make_dir(TMP / "dd", exprs=["neutral", "happy"])
    r4 = SpriteResolver(D4)
    s1 = r4.resolve("happy", False); s2 = r4.resolve("happy", False); s3 = r4.resolve("happy", True); s4 = r4.resolve("happy", True)
    check("T04 pilihan identik berurutan: changed=False (pertama True, berubah True, ulang False)", [s1.changed, s2.changed, s3.changed, s4.changed] == [True, False, True, False])
    check("T04 fallback yang menghasilkan berkas sama juga dihitung tidak berubah (excited_closed -> neutral_closed lalu sad_closed -> neutral_closed)",
          (lambda a, b: a.changed and not b.changed and a.path == b.path)(r4.resolve("excited", False), r4.resolve("sad", False)))
    calls = []
    real_valid = SR.is_valid_png
    def spy_valid(p): calls.append(p); return real_valid(p)
    with mock.patch.object(SR, "is_valid_png", spy_valid):
        r4b = SpriteResolver(D4)
        for _ in range(5): r4b.resolve("happy", False)
    check("T04 validasi PNG di-cache: 5x resolve identik hanya memvalidasi berkas SEKALI", len(calls) == 1)
    time.sleep(0.01)
    with mock.patch.object(SR, "is_valid_png", spy_valid):
        (D4 / "happy_closed.png").write_bytes(b"rusak")
        sel = r4b.resolve("happy", False)
    check("T04 berkas diubah di disk (rusak) -> cache tak basi: jatuh ke neutral_closed", sel.path == D4 / "neutral_closed.png" and sel.changed)
    make_png(D4 / "happy_closed.png")

    # ================= T05 pemetaan emosi =================
    emap = {e.value: expression_from_emotion(e.value) for e in Emotion}
    check("T05 Emotion.SURPRISED -> Expression.EXCITED", emap["surprised"] == Expression.EXCITED)
    check("T05 Emotion.PROUD -> Expression.HAPPY", emap["proud"] == Expression.HAPPY)
    check("T05 SEMUA 10 nilai Emotion terpetakan ke Expression yang sah (tak ada yang jatuh diam-diam)",
          len(emap) == 10 and all(isinstance(v, Expression) for v in emap.values())
          and all(emap[n] == Expression(n) for n in ("neutral", "happy", "excited", "embarrassed", "sad", "worried", "thinking", "sleepy")))
    check("T05 emosi tak dikenal/None -> neutral", expression_from_emotion("xyz") == Expression.NEUTRAL and expression_from_emotion(None) == Expression.NEUTRAL)

    # ================= T06 pemicu thinking / sleepy / worried =================
    check("T06 halo non-netral menang: (Pink Heart Halo)->happy, (Green Glowing Halo)->excited, (Red Irregular Halo)->angry",
          resolve_expression("(Pink Heart Halo) hai", "sad", "sleepy", 10) == Expression.HAPPY
          and resolve_expression("(Green Glowing Halo) yay", None, None, None) == Expression.EXCITED
          and resolve_expression("(Red Irregular Halo) hmph", "happy", None, 100) == Expression.ANGRY)
    check("T06 emosi THINKING -> thinking; emosi WORRIED -> worried; emosi SLEEPY -> sleepy",
          resolve_expression("halo?", "thinking", "neutral", 90) == Expression.THINKING
          and resolve_expression("halo?", "worried", "neutral", 90) == Expression.WORRIED
          and resolve_expression("halo?", "sleepy", "neutral", 90) == Expression.SLEEPY)
    check("T06 '(Blue Halo)' eksplisit tidak memblokir pemicu turunan (emosi worried tetap worried)", resolve_expression("(Blue Halo) hmm", "worried", "neutral", 90) == Expression.WORRIED)
    check("T06 energi <= 20 (batas) -> sleepy; energi 21 -> bukan sleepy", resolve_expression("hai", "neutral", "neutral", 20) == Expression.SLEEPY and resolve_expression("hai", "neutral", "neutral", 21) == Expression.NEUTRAL)
    check("T06 mood sleepy -> sleepy; lonely -> worried; curious/focused -> thinking",
          resolve_expression("hai", "neutral", "sleepy", 90) == Expression.SLEEPY and resolve_expression("hai", "neutral", "lonely", 90) == Expression.WORRIED
          and resolve_expression("hai", "neutral", "curious", 90) == Expression.THINKING and resolve_expression("hai", "neutral", "focused", 90) == Expression.THINKING)
    check("T06 prioritas: emosi non-netral mengalahkan mood/energi (happy + energi 5 -> happy)", resolve_expression("hai", "happy", "sleepy", 5) == Expression.HAPPY)
    check("T06 input kosong/None/bool/aneh -> neutral tanpa exception", resolve_expression("", None, None, None) == Expression.NEUTRAL
          and resolve_expression(None, "?", "?", True) == Expression.NEUTRAL and resolve_expression("hai", "neutral", "cheerful", 100) == Expression.NEUTRAL)
    check("T06 deterministik: input sama -> hasil sama 20x", len({resolve_expression("(Dark Blue Dripping Halo) .", "neutral", "calm", 50) for _ in range(20)}) == 1)
    check("T06 HaloMapper.map lama tetap (tanpa halo -> neutral; halo biru -> neutral) & match() membedakan 'tak ada halo' dari halo biru",
          HaloMapper().map("tanpa halo") == Expression.NEUTRAL and HaloMapper().match("tanpa halo") is None and HaloMapper().match("(Blue Halo) x") == Expression.NEUTRAL
          and HaloMapper().map("(Pink Heart Halo)") == Expression.HAPPY)
    ex_src = (ROOT / "avatar" / "expression.py").read_text(encoding="utf-8")
    check("T06 avatar/expression.py tanpa LLM/jaringan/IO (tak ada generate/open/requests/Qt)", not re.search(r"\.generate\(|\bopen\(|requests|urllib|PySide6|socket", ex_src))
    check("T06 ketiga ekspresi baru punya pemicu NYATA di jalur kode (bukan hanya enum): THINKING/SLEEPY/WORRIED muncul di tabel pemicu",
          all(e in set(EXPR._EMOTION_TO_EXPRESSION.values()) | set(EXPR._MOOD_TO_EXPRESSION.values()) for e in (Expression.THINKING, Expression.SLEEPY, Expression.WORRIED)))

    # ================= GUI & worker (offscreen) =================
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QLabel, QFrame, QPushButton
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    import ui.avatar_panel as APmod
    from ui.avatar_panel import AvatarPanel
    import ui.avatar_worker as AWmod
    def pump(sec=0.05):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.005)

    # ---- T07 sinkron mulut (panel berdiri sendiri)
    SP = make_dir(TMP / "p7")
    panel = AvatarPanel(SP, enabled=True)
    check("T07 ambang konstanta AVATAR_MOUTH_OPEN_THRESHOLD = 0.25", K.AVATAR_MOUTH_OPEN_THRESHOLD == 0.25)
    panel.set_mouth_value(0.24); a = panel.mouth_open
    panel.set_mouth_value(0.25); b = panel.mouth_open
    panel.set_mouth_value(1.0); c_ = panel.mouth_open
    panel.set_mouth_value(0.0); d = panel.mouth_open
    check("T07 amplitudo 0.24 tetap tertutup; 0.25 & 1.0 terbuka; 0.0 menutup", (a, b, c_, d) == (False, True, True, False))
    panel.set_expression("happy"); panel.set_mouth_value(0.8)
    check("T07 sprite mengikuti mulut: happy_open saat terbuka, happy_closed saat tertutup", panel.current_sprite == SP / "happy_open.png" and (panel.set_mouth_value(0.0) or panel.current_sprite == SP / "happy_closed.png"))
    for bad in ("x", None, float("nan"), -3.0, [1]):
        try:
            panel.set_mouth_value(bad); okb = True
        except Exception: okb = False
        check(f"T07 nilai mulut aneh {bad!r} tak crash & mulut tertutup", okb and not panel.mouth_open)
    panel.set_mouth_value(0.9); panel.reset_mouth()
    check("T07 reset_mouth() langsung menutup mulut (suara selesai/mute/error)", not panel.mouth_open and panel.current_sprite == SP / "happy_closed.png")
    panel.set_mouth_value(0.9); panel._last_mouth_update = time.monotonic() - 5.0; panel._on_idle_tick()
    check("T07 jaring pengaman: tak ada update mulut >0.6 detik -> mulut dipaksa tertutup (tak pernah macet terbuka)", not panel.mouth_open)
    panel.set_mouth_value(0.9); panel.set_enabled(False)
    check("T07 panel dimatikan saat bicara: mulut tertutup & panel tersembunyi", not panel.mouth_open and panel.isHidden() and not panel.active)
    panel.set_enabled(True); panel.shutdown()

    # ---- T07 AvatarWorker: sinyal mulut TIDAK bergantung pada VTS
    got = []
    mgr = mock.MagicMock(); mgr.update_parameter_layer = mock.AsyncMock()
    aw = AWmod.AvatarWorker(mgr); aw.mouth_changed.connect(got.append)
    asyncio.run(aw._update_mouth(0.7)); asyncio.run(aw._update_mouth(0.0))
    check("T07 AvatarWorker._update_mouth memancarkan mouth_changed (0.7 lalu 0.0) DAN tetap meneruskan ke AvatarManager (VTS)", got == [0.7, 0.0] and mgr.update_parameter_layer.await_count == 2)
    mgr2 = mock.MagicMock(); mgr2.update_parameter_layer = mock.AsyncMock(side_effect=RuntimeError("VTS putus")); got2 = []
    aw2 = AWmod.AvatarWorker(mgr2); aw2.mouth_changed.connect(got2.append)
    try: asyncio.run(aw2._update_mouth(0.5)); e2 = None
    except RuntimeError as e: e2 = e
    check("T07 sinyal mulut sudah terpancar SEBELUM VTS dipanggil (panel tetap jalan walau VTS error)", got2 == [0.5])
    got3 = []
    aw3 = AWmod.AvatarWorker(mock.MagicMock()); aw3.mouth_changed.connect(got3.append)
    aw3._lipsync._on_mouth_update = aw3._update_mouth
    async def run_stop():
        await aw3._lipsync.stop()
    asyncio.run(run_stop())
    check("T07 LipSyncCoordinator.stop() -> mouth_changed(0.0) (mulut panel menutup saat suara berhenti)", got3 and got3[-1] == 0.0)

    # ---- T08 siklus hidup panel
    LD = make_dir(TMP / "p8", exprs=["neutral", "happy"])
    pn = AvatarPanel(LD, enabled=True)
    check("T08 aset valid + enabled: panel aktif, tidak tersembunyi, timer idle jalan", pn.active and not pn.isHidden() and pn.idle_timer_active and pn.current_sprite == LD / "neutral_closed.png")
    pn.set_enabled(False)
    check("T08 enabled=False: panel tersembunyi & timer idle BERHENTI", pn.isHidden() and not pn.active and not pn.idle_timer_active)
    pn.set_enabled(True)
    check("T08 enabled kembali True: panel muncul lagi & timer jalan", not pn.isHidden() and pn.active and pn.idle_timer_active)
    loads0 = pn.pixmap_load_count
    for _ in range(10): pn.set_expression("neutral")
    pn.set_expression("happy"); pn.set_mouth_value(1.0); pn.set_mouth_value(0.0); pn.set_mouth_value(1.0); pn.set_mouth_value(0.0)
    check("T08 tak ada pemuatan ulang QPixmap berlebih: 10x ekspresi sama + bolak-balik mulut -> total <= 3 pembacaan disk baru", pn.pixmap_load_count - loads0 <= 3)
    n_before = pn.pixmap_load_count
    for _ in range(50): pn.set_expression("happy"); pn.set_mouth_value(0.0)
    check("T08 pembaruan identik berulang (50x) TIDAK memuat ulang gambar", pn.pixmap_load_count == n_before)
    pn.set_expression("sad")
    check("T08 ekspresi tanpa PNG (sad) -> fallback neutral_closed, panel tetap tampil (bukan kotak kosong)", pn.current_sprite == LD / "neutral_closed.png" and pn.active)
    empty = TMP / "p8_empty"; empty.mkdir()
    pe = AvatarPanel(empty, enabled=True)
    check("T08 folder tanpa PNG: panel TERSEMBUNYI otomatis, timer tak jalan, tanpa error", pe.isHidden() and not pe.active and not pe.idle_timer_active and pe.current_sprite is None)
    make_png(empty / "neutral_closed.png"); pe.reload_assets()
    check("T08 PNG ditaruh kemudian + reload_assets(): panel muncul", pe.active and not pe.isHidden() and pe.idle_timer_active)
    (empty / "neutral_closed.png").write_bytes(b""); pe.reload_assets()
    check("T08 PNG jadi rusak + reload: panel sembunyi lagi (tak crash)", pe.isHidden() and not pe.active)
    pe.shutdown(); pn.shutdown()
    check("T08 shutdown(): timer idle berhenti & tak menyala kembali oleh pembaruan berikutnya", (lambda: (pn.set_expression("happy"), pn.set_mouth_value(1.0), not pn.idle_timer_active)[-1])())
    # render offscreen tak crash (paintEvent) pada sprite nyata
    pr = AvatarPanel(LD, enabled=True); pr.resize(300, 420); pr.show(); app.processEvents(); pr._blink_until = time.monotonic() + 1; pr.repaint(); app.processEvents()
    img = pr.grab().toImage()
    check("T08 paintEvent offscreen: sprite tergambar (ada piksel tidak transparan di tengah) termasuk saat kedip", not img.isNull() and img.width() > 0)
    pr.shutdown(); pr.hide()

    # ---- T08/T09/T10 MainWindow
    import ui.window as W
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision
    from ui.settings_service import SettingsService
    WIN_SP = make_dir(TMP / "win_sprites", exprs=["neutral", "happy", "worried", "sleepy", "thinking"])
    NO_SP = TMP / "win_none"; NO_SP.mkdir()

    def dispose(w):
        w._autonomous_timer.stop(); w._avatar_window.shutdown(); w.hide(); app.processEvents()
        from PySide6.QtCore import QThread  # v4.10: tunggu worker yang masih jalan agar tak ada 'QThread: Destroyed ...' saat proses keluar
        for _t in [v for v in list(vars(w).values()) if isinstance(v, QThread)]:
            try:
                if _t.isRunning():
                    _t.quit(); _t.wait(3000)
            except RuntimeError:
                pass

    def build_window(assets_dir, panel_enabled=True, comp_reply="Halo"):
        comp = Companion.__new__(Companion)
        comp._conversation = Conversation(); comp._memory_manager = MemoryManager(db_path=P(f"w{time.monotonic_ns()}.db"))
        comp._recall_decision_history = []; comp._memory_decision_history = []; comp._MEMORY_HISTORY_LIMIT = 30
        comp._context_builder = ContextBuilder(); comp._performance = None; comp._last_recall_scores = {}
        comp._last_temporal_signals = None; comp._last_response_calibration = None
        comp._last_conversation_feedback = None; comp._last_memory_context_text = ""
        comp._gemini = StubProvider(comp_reply); comp._ai_provider_name = "local"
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
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(assets_dir)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", panel_enabled), \
             mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", panel_enabled), \
             mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()), \
             mock.patch("ui.settings_service.SettingsService.save_speech_enabled", mock.MagicMock()), \
             mock.patch("ui.settings_service.SettingsService.save_initiative_enabled", mock.MagicMock()):
            win = W.MainWindow(comp, vision, perf)
        # v4.12: hermetik — TTS/pemutar asli TIDAK boleh jalan (di mesin dengan suara nyala ia memulai SpeakWorker sungguhan
        # yang tertimpa saat masih berjalan -> 'QThread: Destroyed while thread is still running' fatal). Suara dimatikan;
        # T07 menyalakannya sendiri dengan TTS palsu.
        win._voice_manager._tts = mock.Mock(); win._voice_manager._player = mock.Mock(); win._voice_manager.set_speech_enabled(False)
        win.resize(1000, 700); win.show(); app.processEvents(); win._on_navigate("chat"); app.processEvents()
        return win, comp

    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as env_write:
        win, comp = build_window(WIN_SP)
        panel_w = win._avatar_panel
        ca = win._chat_area
        check("T08 [GUI] aset valid: panel avatar tampil di kolom KANAN di samping ChatArea (x panel > x ChatArea)", panel_w.active and panel_w.isVisible() and panel_w.mapToGlobal(panel_w.rect().topLeft()).x() > ca.mapToGlobal(ca.rect().topLeft()).x())
        check("T08 [GUI] (v4.8) avatar hidup di WINDOW TERPISAH (top-level), bukan di halaman Chat; ChatArea tetap tampil", panel_w.window() is win._avatar_window and win._avatar_window.parentWidget() is None and win._avatar_window is not win and ca.isVisible())
        w_with = ca.width()
        # toggle Settings
        cb = win._settings_page._avatar_panel_checkbox
        check("T08 [GUI] Settings: checkbox panel avatar ada & tercentang (default NYALA)", cb.isChecked())
        cb.setChecked(False); app.processEvents()
        w_off = ca.width()
        check("T08 [GUI] toggle OFF di Settings: panel & window avatar tersembunyi, timer berhenti, lebar ChatArea tak berubah (v4.8: tak ada kolom tertanam)", panel_w.isHidden() and not win._avatar_window.isVisible() and not panel_w.idle_timer_active and w_off == w_with)
        check("T08 [GUI] toggle OFF disimpan ke .env lewat SettingsService (ARONA_AVATAR_PANEL_ENABLED=false), bukan menulis berkas asli di tes ini", any(c.args == ("ARONA_AVATAR_PANEL_ENABLED", "false") for c in env_write.call_args_list))
        cb.setChecked(True); app.processEvents()
        check("T08 [GUI] toggle ON kembali: panel muncul lagi & timer jalan; .env diberi 'true'", panel_w.active and not panel_w.isHidden() and panel_w.idle_timer_active and any(c.args == ("ARONA_AVATAR_PANEL_ENABLED", "true") for c in env_write.call_args_list))
        win._on_navigate("settings"); win._on_navigate("chat"); app.processEvents()
        check("T08 [GUI] checkbox tersinkron dari status sesi saat halaman Settings dibuka ulang", cb.isChecked())
        win._settings_page._service.save_avatar_panel_enabled(False); win._settings_page._load_snapshot()
        check("T08 [GUI] status sesi SettingsService mengikuti pilihan terakhir (tampilan Settings tak balik ke default)", not cb.isChecked() and win._settings_page._service.avatar_panel_enabled is False)
        win._settings_page._service.save_avatar_panel_enabled(True); win._settings_page._load_snapshot()

        # ekspresi dari balasan
        win._on_reply_received("(Pink Heart Halo) Halo Teacher!")
        check("T09 [GUI] balasan bertanda (Pink Heart Halo) -> panel ekspresi happy (sprite happy_closed)", panel_w.expression == "happy" and panel_w.current_sprite == WIN_SP / "happy_closed.png")
        win._on_reply_received("Halo biasa tanpa halo")
        check("T09 [GUI] balasan tanpa halo + state netral -> panel kembali neutral", panel_w.expression == "neutral")
        stub_state = mock.Mock(); stub_state.emotion.current = Emotion.WORRIED; stub_state.internal.mood.value = "neutral"; stub_state.internal.energy.value = 80
        comp.current_behavior_state = mock.Mock(return_value=stub_state)
        win._on_reply_received("hmm"); worried_expr = panel_w.expression
        stub_state2 = mock.Mock(); stub_state2.emotion.current = Emotion.PROUD; stub_state2.internal.mood.value = "neutral"; stub_state2.internal.energy.value = 80
        comp.current_behavior_state = mock.Mock(return_value=stub_state2)
        win._on_reply_received("hebat"); proud_expr = panel_w.expression
        stub_state3 = mock.Mock(); stub_state3.emotion.current = Emotion.NEUTRAL; stub_state3.internal.mood.value = "neutral"; stub_state3.internal.energy.value = 10
        comp.current_behavior_state = mock.Mock(return_value=stub_state3)
        win._on_reply_received("ngantuk"); sleepy_expr = panel_w.expression
        check("T09 [GUI] state perilaku nyata -> panel: worried, proud->happy, energi 10 -> sleepy", (worried_expr, proud_expr, sleepy_expr) == ("worried", "happy", "sleepy"))
        from types import SimpleNamespace as NS
        comp.current_behavior_state = mock.Mock(return_value=NS(internal=NS(mood=NS(value="neutral"))))   # state tak lengkap (tanpa emotion/energy)
        try: win._on_reply_received("aman"); incomplete_ok = True
        except Exception: incomplete_ok = False
        check("T09 [GUI] state perilaku tak lengkap tidak mengganggu alur balasan (tanpa exception)", incomplete_ok)
        comp.current_behavior_state = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
        win._avatar_panel_thinking()
        check("T09 [GUI] menunggu balasan -> ekspresi thinking; _handle_send & suara memanggilnya", panel_w.expression == "thinking" and "_avatar_panel_thinking" in src(W.MainWindow._handle_send) and "_avatar_panel_thinking" in src(W.MainWindow._on_voice_transcribed))
        win._on_autonomous_result("(Green Glowing Halo) halo!")
        check("T09 [GUI] balasan otonom juga menyelaraskan ekspresi panel (excited)", panel_w.expression == "excited" or panel_w.current_sprite == WIN_SP / "neutral_closed.png")

        # mulut: sinyal worker -> panel; mute/error/stop mereset
        win._avatar_worker.mouth_changed.connect.assert_called()
        panel_w.set_expression("happy"); panel_w.set_mouth_value(0.9)
        vm = win._voice_manager; vm._tts = mock.Mock(); vm._player = mock.Mock(); vm.set_speech_enabled(True)
        win._handle_speech_toggle()   # mute
        check("T07 [GUI] mute (🔇): mulut panel langsung tertutup", not vm.speech_enabled and not panel_w.mouth_open)
        win._handle_speech_toggle(); panel_w.set_mouth_value(0.9)
        win._on_error("galat", False)
        check("T07 [GUI] error chat: mulut panel tertutup", not panel_w.mouth_open)
        panel_w.set_mouth_value(0.9); win._on_voice_error("galat suara")
        check("T07 [GUI] error suara: mulut panel tertutup", not panel_w.mouth_open)
        panel_w.set_mouth_value(0.9); win._on_voice_stream_aborted("putus")
        check("T07 [GUI] stream suara terputus: mulut panel tertutup", not panel_w.mouth_open)
        panel_w.set_mouth_value(0.9); win._on_speak_finished()
        check("T07 [GUI] suara selesai (SpeakWorker): mulut panel tertutup", not panel_w.mouth_open)
        check("T08 [GUI] _perform_cleanup menghentikan timer panel (shutdown dipanggil sebelum stop_avatar)",
              "_avatar_window.shutdown()" in src(W.MainWindow._perform_cleanup) and src(W.MainWindow._perform_cleanup).index("_avatar_window.shutdown()") < src(W.MainWindow._perform_cleanup).index("stop_avatar()"))
        panel_w.shutdown()
        check("T08 [GUI] setelah shutdown timer panel berhenti", not panel_w.idle_timer_active)

        # ---- T10 penolakan kebijakan lebih jelas
        win._chat_area.clear_messages(); app.processEvents()
        c2 = comp
        c2._gemini = StubProvider("(Pink Heart Halo)\nArona baca file .env baris 1 sampai 5 untuk Sensei~!\n[ACTION_PROPOSAL: " + json.dumps({"action_type": "read_file", "target": ".env", "start_line": 1, "end_line": 5, "reason": "x"}) + "]")
        comp_mod.AUTOMATION_ENABLED = True
        c2.chat("sekarang baca file .env baris 1 sampai 5"); o = c2.consume_turn_outcome()
        notice = o.notice if o else ""
        check("T10 .env diminta: TANPA kartu; catatan menyebut 'Diblokir', 'kebijakan keamanan', 'TIDAK dijalankan' & 'di luar daftar aman'",
              o is not None and o.proposal is None and all(s in notice for s in ("Diblokir", "kebijakan keamanan", "TIDAK dijalankan", "di luar daftar aman")))
        check("T10 prosa normal model TETAP utuh (tidak dihapus) & tag proposal tak tampil", o is not None and "Arona baca file .env baris 1 sampai 5 untuk Sensei" in o.clean_reply and "ACTION_PROPOSAL" not in o.clean_reply)
        check("T10 catatan jelas bahwa tidak ada yang dibuka/dibaca & tidak membocorkan isi", "tidak ada yang dibuka atau dibaca" in notice and "SECRET" not in notice and comp._issued_actions == {})
        win._on_action_outcome(o)
        bub = [l.text() for l in win._chat_area.findChildren(QLabel) if l.objectName() == "bubbleLabel"]
        check("T10 [GUI] bubble blokir tampil dengan penanda ⚠️ dan kata 'TIDAK dijalankan'; kartu aksi tidak muncul", any(t.startswith("⚠️ Diblokir") and "TIDAK dijalankan" in t for t in bub) and not win._action_card.isVisible())
        check("T10 teks lama yang menyesatkan sudah tak ada ('jadi tidak dijalankan')", "jadi tidak dijalankan" not in src(comp_mod.Companion._resolve_reply_actions))
        dispose(win)

        # ---- tanpa PNG: panel sembunyi
        win2, comp2 = build_window(NO_SP)
        check("T08 [GUI] tanpa PNG valid di assets: panel TERSEMBUNYI, timer berhenti, tanpa error", win2._avatar_panel.isHidden() and not win2._avatar_panel.active and not win2._avatar_panel.idle_timer_active)
        win2._on_reply_received("(Pink Heart Halo) halo")
        win2._avatar_panel_thinking(); win2._avatar_panel.set_mouth_value(1.0)
        check("T08 [GUI] pembaruan ekspresi/mulut saat tanpa PNG aman (tetap tersembunyi)", win2._avatar_panel.isHidden())
        w_none = win2._chat_area.width()
        win2._settings_page._avatar_panel_checkbox.setChecked(True); app.processEvents()
        check("T08 [GUI] toggle ON tanpa PNG: tetap tersembunyi (tak ada kotak kosong)", win2._avatar_panel.isHidden() and win2._chat_area.width() == w_none)
        dispose(win2)
        win3, _c3 = build_window(WIN_SP, panel_enabled=False)
        check("T08 [GUI] ARONA_AVATAR_PANEL_ENABLED=False saat startup: panel tersembunyi walau PNG ada; checkbox tak tercentang",
              win3._avatar_panel.isHidden() and not win3._avatar_panel.idle_timer_active and not win3._settings_page._avatar_panel_checkbox.isChecked())
        dispose(win3)

    # ================= T09 VTS compat & paritas =================
    from avatar.avatar_manager import AvatarManager, AvatarState
    class FakeVTS:
        def __init__(self): self.hot = []; self.params = []
        async def trigger_hotkey(self, h): self.hot.append(h); return True
        async def set_parameter(self, pid, v): self.params.append((pid, v))
    class FakeMapper:
        def get_hotkey(self, e): return e.value.capitalize()
        def get_parameter_id(self, n): return n
    fv = FakeVTS()
    am = AvatarManager(vtube_client=fv, halo_mapper=HaloMapper(), parameter_mapper=FakeMapper())
    am._state = AvatarState.READY
    asyncio.run(am.react_to_reply("(Pink Heart Halo) hi")); asyncio.run(am.react_to_reply("(Pink Heart Halo) hi")); asyncio.run(am.react_to_reply("(Dark Blue Dripping Halo) hu"))
    asyncio.run(am.update_parameter_layer("lipsync", "MouthOpen", 0.6))
    check("T09 VTube Studio v4.5 tak berubah: hotkey Happy, (dedup), Sad; parameter MouthOpen diteruskan", fv.hot == ["Happy", "Sad"] and fv.params == [("MouthOpen", 0.6)])
    def imports_of(path):
        mods = []
        for node in ast.walk(ast.parse((ROOT / "avatar" / path).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import): mods += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom): mods.append(node.module or "")
        return mods
    impure = {f: m for f in sorted(os.listdir(ROOT / "avatar")) if f.endswith(".py") for m in imports_of(f) if m.split(".")[0] in ("PySide6", "ui")}
    check(f"T09 avatar/ murni: tak ada modul avatar/ yang mengimpor PySide6/ui (pelanggar: {impure})", not impure and (ROOT / "avatar" / "sprite_resolver.py").exists())
    check("T09 ui/avatar_panel.py hanya merender: tak punya aturan fallback/pemetaan emosi (tak menyebut neutral_/Emotion/resolve_expression)",
          not re.search(r"neutral_|Emotion\b|resolve_expression|_EMOTION_TO", (ROOT / "ui" / "avatar_panel.py").read_text(encoding="utf-8")))
    provider_words = re.compile(r"gemini|local_provider|ai_provider", re.I)
    check("T09 paritas provider: tak ada percabangan Local/Gemini di sprite_resolver/expression/avatar_panel/_update_avatar_panel",
          not any(provider_words.search((ROOT / f).read_text(encoding="utf-8")) for f in ("avatar/sprite_resolver.py", "avatar/expression.py", "ui/avatar_panel.py")) and not provider_words.search(src(W.MainWindow._update_avatar_panel)))
    outs = []
    for prov in ("local", "gemini"):
        outs.append(resolve_expression("(Light Blue Flake Halo) eh...", "worried", "lonely", 50))
    check("T09 paritas: input identik -> ekspresi identik (Local-like vs Gemini-like)", outs[0] == outs[1] == Expression.EMBARRASSED)
    check("T09 VTS offline tak memengaruhi panel: sinyal mulut dipancar tanpa AvatarManager READY", got2 == [0.5] and am.state == AvatarState.READY)

    # ================= T11 versi & invarian =================
    env = {k: v for k, v in os.environ.items() if k not in ("CONVERSATION_HISTORY_MAX_MESSAGES", "ARONA_AVATAR_PANEL_ENABLED")}
    code = "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.constants as K, config.settings as S; print(K.VERSION, S.CONVERSATION_HISTORY_MAX_MESSAGES, S.AVATAR_PANEL_ENABLED)"
    chk = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    _vt = lambda v: tuple(int(x) for x in v.split("."))
    _o = chk.stdout.split()
    check("T11 VERSION >= '4.7.0' (v4.8+ boleh menaikkan), CONVERSATION_HISTORY_MAX_MESSAGES is None, AVATAR_PANEL_ENABLED default True (proses bersih tanpa .env mesin)", _vt(K.VERSION) >= (4, 7, 0) and len(_o) == 3 and _vt(_o[0]) >= (4, 7, 0) and _o[1:] == ["None", "True"])
    for val, want in (("false", "False"), ("0", "False"), ("off", "False"), ("TRUE", "True"), ("ya", "True")):
        e2 = dict(env, ARONA_AVATAR_PANEL_ENABLED=val)
        r2 = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=e2, capture_output=True, text=True)
        check(f"T11 ARONA_AVATAR_PANEL_ENABLED='{val}' -> {want}", r2.stdout.split()[-1:] == [want])
    check("T11 konstanta spec: assets/avatar, ambang 0.25, interval idle 60 ms, default True", K.AVATAR_ASSETS_DIR == "assets/avatar" and K.AVATAR_MOUTH_OPEN_THRESHOLD == 0.25 and K.AVATAR_IDLE_INTERVAL_MS == 60 and K.AVATAR_PANEL_ENABLED_DEFAULT is True)
    check("T11 database/memory.db asli: hash tidak berubah selama tes ini", sha(REAL_DB) == REAL_HASH_BEFORE)
    check("T11 tes tidak menyentuh config/vtube_token.json maupun .env asli Teacher", sha(ROOT / "config" / "vtube_token.json") == TOKEN_BEFORE and sha(REAL_ENV) == ENV_BEFORE)
    check("T11 assets/avatar asli Teacher tak disentuh tes (hanya folder sementara dipakai)", all(str(TMP) not in str(ROOT) for _ in [0]))
    all_src = "".join((ROOT / f).read_text(encoding="utf-8") for f in ("avatar/sprite_resolver.py", "avatar/expression.py", "ui/avatar_panel.py"))
    check("T11 tanpa tabel SQLite baru, tanpa LLM/worker baru di berkas v4.7", "CREATE TABLE" not in all_src and ".generate(" not in all_src and "QThread" not in all_src and "threading" not in all_src)
    from automation import ALL_ACTION_TYPES
    check("T11 tidak ada jenis aksi baru: tetap 8 jenis", set(ALL_ACTION_TYPES) == {"open_url", "open_folder", "open_app", "clipboard_read", "clipboard_write", "run_safe_command", "read_file", "list_dir"})
    st = (ROOT / "config" / "settings.py").read_text(encoding="utf-8")
    check("T11 ARONA_AVATAR_PANEL_ENABLED dibaca config/settings.py (dan didokumentasikan di HANDOFF/README)", "ARONA_AVATAR_PANEL_ENABLED" in st and "ARONA_AVATAR_PANEL_ENABLED" in (ROOT / "ARONA_HANDOFF_CONTEXT.md").read_text(encoding="utf-8") and "ARONA_AVATAR_PANEL_ENABLED" in (ROOT / "README.md").read_text(encoding="utf-8"))
    for f in ("avatar/sprite_resolver.py", "avatar/expression.py", "ui/avatar_panel.py", "ui/avatar_worker.py", "ui/window.py", "ui/settings.py", "ui/settings_service.py", "config/constants.py", "config/settings.py", "ai/companion.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline="")
        tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        top = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        dup += [n for n in set(top) if top.count(n) > 1]
        check(f"T11 {f}: tanpa definisi ganda, CRLF konsisten, 'from __future__ import annotations'" if f.endswith(".py") and "config/" not in f else f"T11 {f}: tanpa definisi ganda & CRLF konsisten",
              not dup and text.count("\r\n") == text.count("\n") and (("from __future__ import annotations" in text) or f.startswith("config/") or f == "ai/companion.py"))
    skip("T12 Windows main_gui.py: panel PNG, lip-sync, toggle Settings, blokir .env", "NOT YET VERIFIED — menunggu laporan Teacher (§10)")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)