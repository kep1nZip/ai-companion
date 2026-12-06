"""v4.9 — Window avatar yang bisa diubah ukuran (rasio 300:440 terkunci) & diingat posisi/skalanya. Tes OFFLINE & hermetik.

Sprite = PNG buatan tes di folder sementara; .env = berkas sementara (find_dotenv di-patch). Tak ada
LLM/jaringan/VTube Studio, dan .env / memory.db / vtube_token.json asli tak disentuh.
Uji manual main_gui.py = NOT YET VERIFIED sampai Teacher melapor.
"""
import ast
import hashlib
import inspect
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
from automation import ActionExecutor, AutomationPolicy
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from database.memory_manager import MemoryManager
from config import constants as K

ROOT = Path(__file__).resolve().parent
REAL_DB, REAL_ENV, TOKEN = ROOT / "database" / "memory.db", ROOT / ".env", ROOT / "config" / "vtube_token.json"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
DB0, ENV0, TOK0 = sha(REAL_DB), sha(REAL_ENV), sha(TOKEN)
def src(obj): return inspect.getsource(obj)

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


def make_dir(root, exprs=("neutral", "happy"), rgba=None, w=16, h=16):
    d = Path(root); d.mkdir(parents=True, exist_ok=True)
    for e in exprs:
        for m in ("closed", "open"):
            make_png(d / f"{e}_{m}.png", w=w, h=h, rgba=rgba)
    return d


class StubProvider(LanguageModelProvider):
    def __init__(self, reply): self.reply = reply
    def generate(self, contents): return self.reply


with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QEnterEvent, QGuiApplication, QMouseEvent, QWheelEvent
    from PySide6.QtWidgets import QApplication, QLineEdit, QWidget
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    import ui.avatar_window as AWmod
    from ui.avatar_window import AvatarWindow
    from ui.avatar_panel import AvatarPanel
    from ui.settings_service import SettingsService, SettingsSaveError
    import avatar.window_geometry as G
    import config.settings as S

    def pump(sec=0.05):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.005)

    def mouse(kind, local, glob, button=Qt.LeftButton, buttons=Qt.LeftButton):
        return QMouseEvent(kind, QPointF(*local), QPointF(*glob), button, buttons, Qt.NoModifier)

    def wheel(dy, pos=(50, 50)):
        return QWheelEvent(QPointF(*pos), QPointF(*pos), QPoint(0, 0), QPoint(0, dy), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)

    def press_drag_release(w, local, start_glob, end_glob):
        app.sendEvent(w, mouse(QEvent.MouseButtonPress, local, start_glob))
        app.sendEvent(w, mouse(QEvent.MouseMove, local, end_glob, Qt.NoButton))
        app.sendEvent(w, mouse(QEvent.MouseButtonRelease, local, end_glob, Qt.LeftButton, Qt.NoButton))

    SP = make_dir(TMP / "sp")
    SP_TALL = make_dir(TMP / "sp_tall", w=30, h=44)
    area = QGuiApplication.primaryScreen().availableGeometry()
    AREA = (area.x(), area.y(), area.width(), area.height())

    # ================= T01 skala & rasio (helper murni + window) =================
    ok_ratio = True
    for i in range(50, 201):
        s = i / 100
        w, h = G.compute_avatar_size(s)
        ok_ratio &= (w, h) == (round(300 * s), round(440 * s)) and abs(w / h - 300 / 440) < 0.012
    check("T01 [murni] 151 skala 0.50..2.00: ukuran == (round(300*s), round(440*s)) & rasio 300:440 terjaga", ok_ratio)
    check("T01 [murni] di bawah batas -> 0.50 (150x220); di atas batas -> 2.00 (600x880); rentang nyata", G.compute_avatar_size(0.01) == (150, 220) and G.compute_avatar_size(-3) == (150, 220) and G.compute_avatar_size(99) == (600, 880) and G.compute_avatar_size(1.0) == (300, 440))
    check("T01 [murni] skala tak valid (None, teks, NaN, inf) -> 1.0", all(G.clamp_avatar_scale(v) == 1.0 for v in (None, "abc", float("nan"), float("inf"), float("-inf"), [], object())))
    acc = 1.0
    for _ in range(10): acc = G.clamp_avatar_scale(acc + K.AVATAR_WINDOW_SCALE_STEP)
    check("T01 [murni] 10 langkah +0.10 dari 1.0 = tepat 2.0 (tak menumpuk galat float)", acc == 2.0 and G.clamp_avatar_scale(1.1 + 0.1 + 0.1) == 1.3)
    check("T01 konstanta v4.9: min .50, maks 2.00, langkah .10, grip 18, debounce 350, 3 preset 75/100/135", (K.AVATAR_WINDOW_MIN_SCALE, K.AVATAR_WINDOW_MAX_SCALE, K.AVATAR_WINDOW_SCALE_STEP, K.AVATAR_RESIZE_GRIP_SIZE, K.AVATAR_PERSIST_DEBOUNCE_MS) == (0.5, 2.0, 0.1, 18, 350) and [p for _, p in K.AVATAR_SIZE_PRESETS] == [0.75, 1.0, 1.35])
    sizes = []
    for s_in in (0.01, 0.5, 1.0, 1.35, 2.0, 9.0, "x", None):
        w_ = AvatarWindow(SP, enabled=True, initial_scale=s_in); sizes.append((w_.width(), w_.height())); w_.shutdown()
    check("T01 window: initial_scale di-clamp (0.01->150x220, 9->600x880, 'x'/None->300x440, default 300x440)", sizes == [(150, 220), (150, 220), (300, 440), (405, 594), (600, 880), (600, 880), (300, 440), (300, 440)])

    # ================= T02 roda mouse =================
    aw = AvatarWindow(SP_TALL, enabled=True); aw.set_host_visible(True); pump(0.05)
    aw.move(250, 50)
    app.sendEvent(aw, wheel(120)); pump(0.02)
    check("T02 roda +1 notch: skala 1.10 -> 330x484; bawah-tengah tetap (x-15, y-44)", aw.scale == 1.1 and (aw.width(), aw.height()) == (330, 484) and (aw.pos().x(), aw.pos().y()) == (235, 6))
    app.sendEvent(aw, wheel(-240)); pump(0.02)
    check("T02 roda -2 notch: skala 0.90 -> 270x396", aw.scale == 0.9 and (aw.width(), aw.height()) == (270, 396))
    app.sendEvent(aw, wheel(60)); pump(0.02)
    check("T02 setengah notch (delta 60): +0.05 -> 0.95", aw.scale == 0.95 and (aw.width(), aw.height()) == (round(300 * 0.95), round(440 * 0.95)))
    ev0 = wheel(0); app.sendEvent(aw, ev0)
    check("T02 delta 0 diabaikan (skala tetap)", aw.scale == 0.95 and not ev0.isAccepted())
    for _ in range(30): app.sendEvent(aw, wheel(120))
    check("T02 roda terus ke atas: berhenti di 2.00 (600x880), tak melebihi", aw.scale == 2.0 and (aw.width(), aw.height()) == (600, 880))
    for _ in range(60): app.sendEvent(aw, wheel(-120))
    pump(0.05)
    check("T02 roda terus ke bawah: berhenti di 0.50 (150x220), tak kurang", aw.scale == 0.5 and (aw.width(), aw.height()) == (150, 220))
    check("T02 setelah resize panel mengisi window penuh (AvatarPanel ikut berubah ukuran)", (aw.panel.width(), aw.panel.height()) == (150, 220))
    ok_fit = True
    for sc in (0.5, 0.75, 1.0, 1.35, 2.0):
        aw.set_scale(sc); pump(0.03); aw.grab()
        sc_pm = aw.panel._scaled
        ok_fit &= sc_pm is not None and sc_pm.width() <= aw.panel.width() and sc_pm.height() <= aw.panel.height() and abs(sc_pm.width() / sc_pm.height() - 30 / 44) < 0.03 and (sc_pm.width() == aw.panel.width() or sc_pm.height() >= aw.panel.height() - 2 * (K.AVATAR_IDLE_BOB_PIXELS + 2) - 1)
    check("T02 sprite 30x44 diskalakan mulus ke tiap ukuran: tak gepeng (rasio sumber), tak terpotong, memenuhi window", ok_fit)
    aw.set_scale(1.0); aw.move(250, 50); pump(0.03)
    check("T02 panel anak transparan terhadap mouse (roda/geser/hover langsung ke window; kasus nyata kursor di atas sprite)", aw.childAt(50, 50) is None and aw.childAt(150, 300) is None and aw.panel.testAttribute(Qt.WA_TransparentForMouseEvents))
    aw.shutdown()

    # ================= T03 pojok vs badan =================
    pw = AvatarWindow(SP, enabled=True); pw.set_host_visible(True); pump(0.05)
    pw.move(100, 100)
    press_drag_release(pw, (290, 430), (390, 530), (450, 590))
    exp = round(1 + (60 / 300 + 60 / 440) / 2, 2)
    check("T03 tarik pojok kanan-bawah (+60,+60): skala proporsional, ukuran = compute_avatar_size, kiri-atas tak bergeser", pw.scale == exp and (pw.width(), pw.height()) == G.compute_avatar_size(exp) and (pw.pos().x(), pw.pos().y()) == (100, 100))
    check("T03 rasio 300:440 terkunci setelah tarik pojok", abs(pw.width() / pw.height() - 300 / 440) < 0.01)
    pw.set_scale(1.0); pw.move(100, 100); pump(0.03)
    press_drag_release(pw, (50, 50), (150, 150), (230, 210))
    check("T03 tarik BADAN (di luar pojok): window bergeser (+80,+60) & ukuran tak berubah", (pw.pos().x(), pw.pos().y()) == (180, 160) and (pw.width(), pw.height()) == (300, 440) and pw.scale == 1.0)
    pw.move(100, 100)
    press_drag_release(pw, (281, 430), (381, 530), (401, 550))
    check("T03 batas pojok: x=281 (tepat di luar grip 18px) = GESER, bukan resize", pw.scale == 1.0 and (pw.pos().x(), pw.pos().y()) == (120, 120))
    pw.move(100, 100)
    press_drag_release(pw, (282, 422), (382, 522), (402, 542))
    check("T03 batas pojok: (282,422) (sudut grip) = RESIZE, posisi tetap", pw.scale > 1.0 and (pw.pos().x(), pw.pos().y()) == (100, 100))
    pw.set_scale(1.0); pw.move(100, 100)
    press_drag_release(pw, (299, 439), (399, 539), (-5000, -5000))
    check("T03 tarik pojok jauh ke kiri-atas: skala berhenti di 0.50", pw.scale == 0.5 and (pw.width(), pw.height()) == (150, 220))
    press_drag_release(pw, (149, 219), (249, 319), (9000, 9000))
    check("T03 tarik pojok jauh ke kanan-bawah: skala berhenti di 2.00", pw.scale == 2.0 and (pw.width(), pw.height()) == (600, 880))
    pw.set_scale(1.0); pw.move(100, 100); before = (pw.pos(), pw.scale)
    app.sendEvent(pw, mouse(QEvent.MouseButtonPress, (290, 430), (390, 530), Qt.RightButton, Qt.RightButton))
    app.sendEvent(pw, mouse(QEvent.MouseMove, (290, 430), (600, 700), Qt.NoButton, Qt.RightButton))
    check("T03 klik kanan di pojok tidak me-resize/menggeser", (pw.pos(), pw.scale) == before)
    app.sendEvent(pw, mouse(QEvent.MouseButtonRelease, (290, 430), (600, 700), Qt.RightButton, Qt.NoButton))
    pw.set_scale(1.0); pw.move(100, 100); pump(0.03)
    check("T03 kursor di badan & di pojok sprite: tak ada widget anak yang mencegat mouse (window yang menangani)", pw.childAt(50, 50) is None and pw.childAt(290, 430) is None)
    pw.shutdown()

    # ================= T04 penanda pojok hanya saat hover =================
    TR = make_dir(TMP / "tr", exprs=("neutral",), rgba=(255, 80, 120, 255))
    tw = AvatarWindow(TR, enabled=True); tw.set_host_visible(True); pump(0.1)
    check("T04 awal: tidak hover, penanda tersembunyi", not tw.hovered and not tw.grip_visible)
    def grip_alpha():
        tw.panel._on_idle_tick(); pump(0.03)
        img = tw.grab().toImage()
        g = K.AVATAR_RESIZE_GRIP_SIZE
        return max(img.pixelColor(x, y).alpha() for x in range(img.width() - g, img.width()) for y in range(img.height() - g, img.height()))
    a_idle = grip_alpha()
    app.sendEvent(tw, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    a_hover = grip_alpha()
    check("T04 enterEvent -> hover True, penanda aktif & BENAR-BENAR tergambar di pojok (alpha > 0)", tw.hovered and tw.grip_visible and a_hover > 0)
    check("T04 saat diam (belum hover) pojok 100% bersih: alpha 0 (tanpa bingkai/penanda)", a_idle == 0)
    app.sendEvent(tw, QEvent(QEvent.Leave))
    a_after = grip_alpha()
    check("T04 leaveEvent -> hover False, penanda hilang & pojok kembali alpha 0", (not tw.hovered) and (not tw.grip_visible) and a_after == 0)
    app.sendEvent(tw, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    app.sendEvent(tw, mouse(QEvent.MouseButtonPress, (290, 430), (390, 530)))
    app.sendEvent(tw, QEvent(QEvent.Leave))
    still = tw.hovered
    app.sendEvent(tw, mouse(QEvent.MouseButtonRelease, (290, 430), (390, 530), Qt.LeftButton, Qt.NoButton))
    check("T04 kursor keluar SAAT menarik pojok: penanda bertahan sampai tombol dilepas, lalu hilang", still and not tw.hovered and not tw.grip_visible)
    app.sendEvent(tw, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5))); tw.hide(); pump(0.02)
    check("T04 window disembunyikan saat hover: status hover & penanda direset", not tw.hovered and not tw.grip_visible)
    tw.shutdown()

    # ================= T05 menu klik-kanan =================
    class FakeMenu:
        choose = None   # awalan teks yang dipilih; None = menutup tanpa memilih
        last_texts = []
        def __init__(self, parent=None): self._acts = []
        def addAction(self, text): a = (text, object()); self._acts.append(a); return a[1]
        def addSeparator(self): return None
        def exec(self, pos):
            FakeMenu.last_texts = [t for t, _ in self._acts]
            return next((o for t, o in self._acts if FakeMenu.choose and t.startswith(FakeMenu.choose)), None)
    class Ev:
        def globalPos(self): return QPoint(0, 0)
    mw = AvatarWindow(SP, enabled=True); mw.set_host_visible(True); pump(0.05)
    hide_sig = []; mw.hide_requested.connect(lambda: hide_sig.append(1))
    def pick(prefix):
        FakeMenu.choose = prefix
        with mock.patch.object(AWmod, "QMenu", FakeMenu): mw.contextMenuEvent(Ev())
    pick("Kecil")
    check("T05 menu berisi tepat: Kecil (75%), Normal (100%), Besar (135%), Reset posisi & ukuran, Sembunyikan (berurutan)", FakeMenu.last_texts == ["Kecil (75%)", "Normal (100%)", "Besar (135%)", "Reset posisi & ukuran", "Sembunyikan avatar (aktifkan lagi di Settings)"])
    check("T05 'Kecil (75%)' -> 225x330", mw.scale == 0.75 and (mw.width(), mw.height()) == (225, 330))
    pick("Besar")
    check("T05 'Besar (135%)' -> 405x594", mw.scale == 1.35 and (mw.width(), mw.height()) == (405, 594))
    pick("Normal")
    check("T05 'Normal (100%)' -> 300x440", mw.scale == 1.0 and (mw.width(), mw.height()) == (300, 440))
    mw.move(10, 20); mw.set_scale(1.5)
    pick("Reset")
    dx = AREA[0] + AREA[2] - 300 - K.AVATAR_WINDOW_MARGIN; dy = AREA[1] + AREA[3] - 440 - K.AVATAR_WINDOW_MARGIN
    check("T05 'Reset posisi & ukuran' -> skala 1.0 (300x440) & pojok kanan-bawah default", mw.scale == 1.0 and (mw.width(), mw.height()) == (300, 440) and (mw.pos().x(), mw.pos().y()) == (dx, dy))
    g0 = (mw.pos().x(), mw.pos().y(), mw.scale)
    pick("Sembunyikan")
    check("T05 'Sembunyikan' -> hide_requested sekali, geometri tak berubah", hide_sig == [1] and (mw.pos().x(), mw.pos().y(), mw.scale) == g0)
    pick(None)
    check("T05 menutup menu tanpa memilih -> tak ada perubahan & tak ada sinyal", hide_sig == [1] and (mw.pos().x(), mw.pos().y(), mw.scale) == g0)
    mw.shutdown()

    # ================= T06 persistensi .env =================
    ENV = TMP / "test.env"
    ENV.write_text("AI_PROVIDER='local'\nFOO=bar\n", encoding="utf-8")
    def read_env():
        from dotenv import dotenv_values
        return dotenv_values(str(ENV))
    calls = []
    with mock.patch("ui.settings_service.find_dotenv", return_value=str(ENV)):
        svc = SettingsService()
        def persist(x, y, s):
            calls.append((x, y, s)); svc.save_avatar_window_geometry(x, y, s)
        pa = AvatarWindow(SP, enabled=True, persist=persist); pa.set_host_visible(True); pump(0.05)
        pa.move(100, 100)
        press_drag_release(pa, (50, 50), (150, 150), (170, 170))
        for _ in range(5): app.sendEvent(pa, wheel(120))
        pump(0.05)
        check("T06 debounce: beberapa geser/roda beruntun TIDAK menulis .env seketika (ada perubahan tertunda)", calls == [] and pa.persist_pending and "ARONA_AVATAR_WINDOW_X" not in read_env())
        pump(0.55)
        final = (pa.pos().x(), pa.pos().y(), pa.scale)
        check("T06 setelah jeda 350ms: TEPAT satu penulisan dengan geometri akhir", calls == [final] and not pa.persist_pending)
        env = read_env()
        check("T06 .env berisi ARONA_AVATAR_WINDOW_X/Y/SCALE yang tepat; baris lain (AI_PROVIDER, FOO) tak rusak", (env.get("ARONA_AVATAR_WINDOW_X"), env.get("ARONA_AVATAR_WINDOW_Y"), env.get("ARONA_AVATAR_WINDOW_SCALE")) == (str(final[0]), str(final[1]), f"{final[2]:.2f}") and env.get("AI_PROVIDER") == "local" and env.get("FOO") == "bar")
        x_, y_ = S._optional_int(env["ARONA_AVATAR_WINDOW_X"]), S._optional_int(env["ARONA_AVATAR_WINDOW_Y"])
        sc_ = S._float_or_default(env["ARONA_AVATAR_WINDOW_SCALE"], 1.0)
        pa.shutdown()
        pb = AvatarWindow(SP, enabled=True, initial_pos=(x_, y_), initial_scale=sc_); pb.set_host_visible(True); pump(0.05)
        check("T06 restart (window baru dari nilai .env): posisi & skala persis dipulihkan", (pb.pos().x(), pb.pos().y(), pb.scale) == final and (pb.width(), pb.height()) == G.compute_avatar_size(final[2]))
        check("T06 memulihkan TIDAK memicu penulisan ulang (tak ada perubahan tertunda)", not pb.persist_pending)
        pb.shutdown()
        svc.save_avatar_window_geometry(-30, 40, 0.75)
        env = read_env()
        check("T06 koordinat negatif (monitor kiri) tersimpan & terbaca balik", S._optional_int(env["ARONA_AVATAR_WINDOW_X"]) == -30 and S._optional_int(env["ARONA_AVATAR_WINDOW_Y"]) == 40 and env["ARONA_AVATAR_WINDOW_SCALE"] == "0.75")
        before_txt = ENV.read_text(encoding="utf-8")
        bad = []
        for args in (("a", 1, 1.0), (1, None, 1.0), (1, 2, "z"), (1, 2, float("nan")), (1, 2, float("inf"))):
            try: svc.save_avatar_window_geometry(*args); bad.append(args)
            except SettingsSaveError: pass
        check("T06 service menolak geometri tak valid (SettingsSaveError) tanpa menyentuh berkas", not bad and ENV.read_text(encoding="utf-8") == before_txt)
        rec = []
        ps = AvatarWindow(SP, enabled=True, persist=lambda x, y, s: rec.append((x, y, s))); ps.set_host_visible(True); pump(0.03)
        ps.set_scale(1.2); n_pending = ps.persist_pending; ps._flush_persist()
        ps.move(33, 44); ps.reset_geometry(); pend_reset = ps.persist_pending; ps._flush_persist()
        check("T06 preset/roda & reset_geometry sama-sama menjadwalkan simpan; flush menulis geometri akhir (reset = skala 1.0 + posisi default)", n_pending and pend_reset and len(rec) == 2 and rec[0][2] == 1.2 and rec[1] == (AREA[0] + AREA[2] - 300 - K.AVATAR_WINDOW_MARGIN, AREA[1] + AREA[3] - 440 - K.AVATAR_WINDOW_MARGIN, 1.0))
        ps.set_scale(1.0); ps._flush_persist(); ps.move(33, 44); ps.reset_geometry()
        check("T06 reset_geometry saat skala sudah 1.0 tetap menjadwalkan simpan (posisi kembali default)", ps.persist_pending)
        ps.shutdown()
    def boom(*a): raise SettingsSaveError("disk penuh")
    pe = AvatarWindow(SP, enabled=True, persist=boom); pe.set_host_visible(True); pump(0.03)
    pe.set_scale(1.3); pump(0.5)
    check("T06 gagal menulis .env tidak melempar ke UI (window tetap hidup & bisa dipakai)", pe.isVisible() and not pe.persist_pending)
    pe.shutdown()

    # ================= T07 penjepitan ke layar =================
    sc = [(0, 0, 1920, 1080)]
    C = G.clamp_window_position
    check("T07 [murni] posisi sah dipertahankan", C(100, 100, 300, 440, sc) == (100, 100))
    check("T07 [murni] x=9999,y=9999 -> ditarik penuh ke pojok kanan-bawah layar (1620,640)", C(9999, 9999, 300, 440, sc) == (1620, 640))
    check("T07 [murni] x=-5000,y=-5000 -> (0,0)", C(-5000, -5000, 300, 440, sc) == (0, 0))
    check("T07 [murni] sebagian di luar tapi >=60px terlihat (x=-200) dipertahankan; hanya 50px (x=-250) -> ditarik masuk", C(-200, 100, 300, 440, sc) == (-200, 100) and C(-250, 100, 300, 440, sc) == (0, 100))
    check("T07 [murni] ambang tepat 60px: x=1860 (60 terlihat) tetap; x=1861 (59) ditarik", C(1860, 100, 300, 440, sc) == (1860, 100) and C(1861, 100, 300, 440, sc) == (1620, 100))
    check("T07 [murni] vertikal: y=5000 -> y=640; y=-900 -> y=0", C(100, 5000, 300, 440, sc) == (100, 640) and C(100, -900, 300, 440, sc) == (100, 0))
    dual = [(-1920, 0, 1920, 1080), (0, 0, 1920, 1080)]
    check("T07 [murni] dua monitor: posisi di monitor kiri (-1000,100) dipertahankan", C(-1000, 100, 300, 440, dual) == (-1000, 100))
    check("T07 [murni] monitor kiri DICABUT: (-1000,100) -> ditarik ke layar yang tersisa (0,100)", C(-1000, 100, 300, 440, [(0, 0, 1920, 1080)]) == (0, 100))
    check("T07 [murni] monitor di kanan dicabut: (2500,300) -> (1620,300)", C(2500, 300, 300, 440, [(0, 0, 1920, 1080)]) == (1620, 300))
    check("T07 [murni] melintang dua layar (x=1800) dipertahankan; urutan daftar layar tak berpengaruh", C(1800, 100, 300, 440, [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]) == (1800, 100) == C(1800, 100, 300, 440, [(1920, 0, 1920, 1080), (0, 0, 1920, 1080)]))
    check("T07 [murni] window lebih besar dari layar -> kiri-atas layar; tanpa layar -> fallback; tanpa keduanya -> apa adanya", C(5000, 5000, 600, 880, [(0, 0, 500, 700)]) == (0, 0) and C(50, 50, 600, 880, [(0, 0, 500, 700)]) == (50, 50) and C(9999, 9999, 300, 440, [], (0, 0, 800, 600)) == (500, 160) and C(7, 8, 300, 440, []) == (7, 8))
    ab = [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]
    check("T07 [murni] window sepenuhnya di monitor KEDUA (x=2500) dipertahankan (semua layar diperiksa); jauh di kiri -> layar terdekat (-1920,100)", C(2500, 300, 300, 440, ab) == (2500, 300) and C(-5000, 100, 300, 440, dual) == (-1920, 100))
    check("T07 [murni] sebagian di monitor KEDUA (x=3770, 70px terlihat) dipertahankan; 50px (x=3790) ditarik ke layar kedua penuh (3540)", C(3770, 300, 300, 440, ab) == (3770, 300) and C(3790, 300, 300, 440, ab) == (3540, 300))
    check("T07 [murni] persegi layar rusak (lebar 0) diabaikan", C(9999, 9999, 300, 440, [(0, 0, 0, 0), (0, 0, 1000, 800)]) == (700, 360))
    for label, pos in (("(9999,9999)", (9999, 9999)), ("(-5000,-5000)", (-5000, -5000))):
        w7 = AvatarWindow(SP, enabled=True, initial_pos=pos); w7.set_host_visible(True); pump(0.05)
        inside = w7.isVisible() and AREA[0] <= w7.pos().x() <= AREA[0] + AREA[2] - w7.width() and AREA[1] <= w7.pos().y() <= AREA[1] + AREA[3] - w7.height()
        check(f"T07 window: posisi tersimpan {label} -> dipulihkan PENUH di dalam layar nyata, tanpa error", inside and not w7.persist_pending)
        w7.shutdown()
    w8 = AvatarWindow(SP, enabled=True, initial_pos=(-1000, 100))
    with mock.patch.object(AvatarWindow, "_screen_rects", lambda self: dual):
        w8.set_host_visible(True); pump(0.03)
    check("T07 window: monitor kiri ada -> posisi (-1000,100) dipakai apa adanya", (w8.pos().x(), w8.pos().y()) == (-1000, 100)); w8.shutdown()
    w9 = AvatarWindow(SP, enabled=True, initial_pos=(-1000, 100))
    with mock.patch.object(AvatarWindow, "_screen_rects", lambda self: [(0, 0, 800, 800)]):
        w9.set_host_visible(True); pump(0.03)
    check("T07 window: monitor kiri tak ada -> ditarik masuk ke layar tersisa (0,100)", (w9.pos().x(), w9.pos().y()) == (0, 100)); w9.shutdown()
    dflt = (AREA[0] + AREA[2] - 300 - K.AVATAR_WINDOW_MARGIN, AREA[1] + AREA[3] - 440 - K.AVATAR_WINDOW_MARGIN)
    ok_bad = True
    for bad_pos in (None, ("a", "b"), (None, 5), (5, None), (), "xy", (1,), 5):
        wb = AvatarWindow(SP, enabled=True, initial_pos=bad_pos); wb.set_host_visible(True); pump(0.02)
        ok_bad &= (wb.pos().x(), wb.pos().y()) == dflt and wb.scale == 1.0; wb.shutdown()
    check("T07 posisi tersimpan tidak lengkap/rusak -> penempatan default kanan-bawah", ok_bad)
    wr = AvatarWindow(SP, enabled=True, initial_pos=(60, 70)); wr.set_host_visible(True); pump(0.03)
    wr.hide(); wr._sync_visibility(); wr.move(15, 25); wr.hide(); wr._sync_visibility()
    check("T07 posisi tersimpan hanya dipakai pada tampil PERTAMA (hide/show tak mengembalikan)", (wr.pos().x(), wr.pos().y()) == (15, 25)); wr.shutdown()
    wp = AvatarWindow(SP, enabled=True); wp.set_host_visible(True); pump(0.03)
    wp.move(AREA[2] - 120, 100); wp.set_scale(2.0); pump(0.03)
    check("T07 resize (roda/preset) di dekat tepi layar: window tetap terlihat >=60px (dijaga _keep_on_screen)", wp.pos().x() <= AREA[0] + AREA[2] - 60 and wp.pos().y() <= AREA[1] + AREA[3] - 60); wp.shutdown()

    wq = AvatarWindow(SP, enabled=True); wq.set_host_visible(True); pump(0.03)
    wq.set_scale(2.0); wq.move(AREA[0] + AREA[2] - 80, 100); wq.set_scale(0.5); pump(0.03)
    check("T07 mengecil di tepi kanan (jangkar bawah-tengah mendorong keluar layar): window ditarik kembali, terlihat >=60px", wq.pos().x() <= AREA[0] + AREA[2] - 60); wq.shutdown()

    # ================= T08 .env rusak / kosong =================
    cases = {"": None, "   ": None, "abc": None, "nan": None, "inf": None, "-inf": None, "12.7": 12, " -40 ": -40, "1e3": 1000, "0": 0, "7": 7}
    check("T08 _optional_int: kosong/teks/NaN/inf -> None; '12.7'->12; ' -40 '->-40; '1e3'->1000", all(S._optional_int(k) == v for k, v in cases.items()) and S._optional_int(None) is None)
    sc_cases = {"": 1.0, "abc": 1.0, "nan": 1.0, "inf": 1.0, "0.8": 0.8, " 1.5 ": 1.5, "-3": -3.0, "99": 99.0}
    check("T08 _float_or_default: kosong/teks/NaN/inf -> 1.0; angka valid apa adanya (dijepit di window)", all(S._float_or_default(k, 1.0) == v for k, v in sc_cases.items()) and S._float_or_default(None, 1.0) == 1.0)
    check("T08 skala di luar batas dari .env (-3, 0, 99) dijepit window ke 0.5/0.5/2.0", [G.clamp_avatar_scale(v) for v in (-3.0, 0.0, 99.0)] == [0.5, 0.5, 2.0])
    def run_settings(env_extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ARONA_AVATAR_WINDOW")}
        env.update(env_extra)
        code = "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.AVATAR_WINDOW_X, S.AVATAR_WINDOW_Y, S.AVATAR_WINDOW_SCALE)"
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()
    check("T08 proses bersih: tak diset -> 'None None 1.0'; diset -> terbaca; rusak -> default", run_settings({}) == "None None 1.0" and run_settings({"ARONA_AVATAR_WINDOW_X": "120", "ARONA_AVATAR_WINDOW_Y": "-8", "ARONA_AVATAR_WINDOW_SCALE": "1.35"}) == "120 -8 1.35" and run_settings({"ARONA_AVATAR_WINDOW_X": "zzz", "ARONA_AVATAR_WINDOW_Y": "", "ARONA_AVATAR_WINDOW_SCALE": "oops"}) == "None None 1.0")
    wm = AvatarWindow(SP, enabled=True, initial_pos=(S._optional_int("zzz"), S._optional_int("5")), initial_scale=S._float_or_default("oops", 1.0)); wm.set_host_visible(True); pump(0.03)
    check("T08 window dari .env rusak: skala 1.0 (300x440) & posisi default kanan-bawah", wm.scale == 1.0 and (wm.width(), wm.height()) == (300, 440) and (wm.pos().x(), wm.pos().y()) == dflt); wm.shutdown()

    # ================= T09 fokus & shutdown =================
    host = QWidget(); le = QLineEdit(host); host.resize(300, 100); host.show(); host.activateWindow(); le.setFocus(); pump(0.05)
    fa = AvatarWindow(SP, enabled=True); fa.set_host_visible(True); pump(0.05); fa.move(400, 300)
    fl = fa.windowFlags()
    def interact():
        press_drag_release(fa, (290, 430), (690, 730), (720, 760)); app.sendEvent(fa, wheel(120)); app.sendEvent(fa, wheel(-120))
        press_drag_release(fa, (50, 50), (450, 350), (470, 360)); fa.set_scale(1.35); fa.reset_geometry(); pump(0.03)
    focus_before = (app.activeWindow(), app.focusWidget(), le.hasFocus())   # offscreen: platform bisa mengaktifkan window yang baru tampil, jadi yang diuji = TIDAK ADA perubahan akibat interaksi
    interact()
    focus_after = (app.activeWindow(), app.focusWidget(), le.hasFocus())
    fl2 = fa.windowFlags()
    check("T09 resize/geser/preset/reset TIDAK mengubah jendela aktif/fokus; flag DoesNotAcceptFocus & ShowWithoutActivating utuh", focus_before == focus_after and bool(fl2 & Qt.WindowDoesNotAcceptFocus) and fa.testAttribute(Qt.WA_ShowWithoutActivating) and fl == fl2)
    check("T09 sumber: tak ada activateWindow/setFocus/raise_/grabKeyboard di avatar_window.py", not re.search(r"activateWindow|setFocus|raise_\(|grabKeyboard|requestActivate", (ROOT / "ui" / "avatar_window.py").read_text(encoding="utf-8")))
    check("T09 flag v4.8 utuh: Tool|Frameless|StaysOnTop|DoesNotAcceptFocus + latar transparan + QuitOnClose off", (fl2 & Qt.WindowType_Mask) == Qt.Tool and bool(fl2 & Qt.FramelessWindowHint) and bool(fl2 & Qt.WindowStaysOnTopHint) and fa.testAttribute(Qt.WA_TranslucentBackground) and not fa.testAttribute(Qt.WA_QuitOnClose))
    fa.shutdown(); host.close()
    got = []
    fs = AvatarWindow(SP, enabled=True, persist=lambda x, y, s: got.append((x, y, s))); fs.set_host_visible(True); pump(0.05)
    fs.move(210, 130); fs.set_scale(1.2)
    check("T09 sebelum shutdown: perubahan tertunda belum tertulis", got == [] and fs.persist_pending)
    fs.shutdown()
    check("T09 shutdown() menulis SEKARANG perubahan tertunda (sinkron, tanpa menunggu debounce) dengan geometri akhir", got == [(fs.pos().x(), fs.pos().y(), 1.2)] and not fs.persist_pending and not fs.isVisible())
    fs.shutdown(); pump(0.5)
    check("T09 shutdown berulang / sesudah debounce: tak ada penulisan ganda; timer berhenti", len(got) == 1 and not fs._persist_timer.isActive())
    app.sendEvent(fs, wheel(120)); press_drag_release(fs, (50, 50), (150, 150), (170, 170)); pump(0.5)
    check("T09 setelah shutdown: interaksi tak menjadwalkan simpan lagi", len(got) == 1 and not fs.persist_pending)
    fz = AvatarWindow(SP, enabled=True, persist=lambda *a: got.append("z")); fz.set_host_visible(True); fz.shutdown()
    check("T09 shutdown tanpa perubahan: tak menulis apa pun", "z" not in got)
    fb = AvatarWindow(SP, enabled=True, persist=boom); fb.set_host_visible(True); fb.set_scale(1.4)
    try: fb.shutdown(); ok_b = True
    except Exception: ok_b = False
    check("T09 shutdown aman walau penulisan gagal (tidak melempar, window tertutup)", ok_b and not fb.isVisible())

    # ================= T09b MainWindow =================
    import ui.window as W
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision
    WIN_SP = make_dir(TMP / "win_sp", exprs=("neutral", "happy"))

    def build_window(assets_dir, geom=(None, None, 1.0)):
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
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(assets_dir)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", True), \
             mock.patch.object(W, "AVATAR_WINDOW_X", geom[0]), mock.patch.object(W, "AVATAR_WINDOW_Y", geom[1]), \
             mock.patch.object(W, "AVATAR_WINDOW_SCALE", geom[2]), \
             mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", True):
            win = W.MainWindow(comp, vision, perf)
        return win

    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as env_write:
        win = build_window(WIN_SP, geom=(33, 44, 0.75))
        aw9 = win._avatar_window
        check("T09b MainWindow meneruskan skala .env ke window avatar (0.75 -> 225x330)", aw9.scale == 0.75 and (aw9.width(), aw9.height()) == (225, 330))
        win.resize(900, 600); win.show(); pump(0.1)
        check("T09b posisi tersimpan (33,44) dipulihkan saat jendela utama tampil", aw9.isVisible() and (aw9.pos().x(), aw9.pos().y()) == (33, 44))
        app.sendEvent(aw9, wheel(120)); pump(0.03)
        check("T09b perubahan belum langsung ke .env (debounce)", not any(str(c.args[0]).startswith("ARONA_AVATAR_WINDOW") for c in env_write.call_args_list))
        win._companion = mock.MagicMock(); win._vision = mock.MagicMock()
        win._perform_cleanup(); pump(0.03)
        keys = {c.args[0]: c.args[1] for c in env_write.call_args_list if str(c.args[0]).startswith("ARONA_AVATAR_WINDOW")}
        check("T09b _perform_cleanup mem-flush ke SettingsService: X, Y, SCALE=0.85 tertulis (lewat service; .env asli tak disentuh)", set(keys) == {"ARONA_AVATAR_WINDOW_X", "ARONA_AVATAR_WINDOW_Y", "ARONA_AVATAR_WINDOW_SCALE"} and keys["ARONA_AVATAR_WINDOW_SCALE"] == "0.85" and not aw9.isVisible())
        cs = src(W.MainWindow._perform_cleanup)
        check("T09b sumber: cleanup tetap memanggil _avatar_window.shutdown() sebelum stop_avatar() (shutdown yang mem-flush)", cs.index("_avatar_window.shutdown()") < cs.index("stop_avatar()"))
        win._autonomous_timer.stop(); win.hide(); app.processEvents()
        win_d = build_window(WIN_SP)
        check("T09b tanpa nilai .env: skala 1.0 (300x440)", win_d._avatar_window.scale == 1.0 and (win_d._avatar_window.width(), win_d._avatar_window.height()) == (300, 440))
        win_d._autonomous_timer.stop(); win_d._avatar_window.shutdown(); win_d.hide()

    # ================= T10 invarian =================
    check("T10 VERSION >= 4.9.0", tuple(int(x) for x in K.VERSION.split(".")) >= (4, 9, 0))
    check("T10 CONVERSATION_HISTORY_MAX_MESSAGES None (proses bersih)", subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.CONVERSATION_HISTORY_MAX_MESSAGES)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "CONVERSATION_HISTORY_MAX_MESSAGES"}, capture_output=True, text=True).stdout.strip() == "None")
    check("T10 database/memory.db asli, vtube_token.json & .env Teacher tak berubah selama tes ini", sha(REAL_DB) == DB0 and sha(TOKEN) == TOK0 and sha(REAL_ENV) == ENV0)
    av_files = [f for f in os.listdir(ROOT / "avatar") if f.endswith(".py")]
    check("T10 avatar/ tetap murni: tak ada import PySide6/ui (AST) & window_geometry hanya math/typing/config", all(not any(isinstance(n, (ast.Import, ast.ImportFrom)) and re.match(r"(PySide6|ui)\b", (n.module if isinstance(n, ast.ImportFrom) else n.names[0].name) or "") for n in ast.walk(ast.parse((ROOT / "avatar" / f).read_text(encoding="utf-8")))) for f in av_files) and "window_geometry.py" in av_files)
    wsrc = (ROOT / "ui" / "avatar_window.py").read_text(encoding="utf-8")
    check("T10 ui/avatar_window.py: tanpa LLM/DB/thread/jaringan/pemilihan sprite; hanya QTimer", not re.search(r"\.generate\(|sqlite|CREATE TABLE|QThread|threading|requests|socket|neutral_|resolve_expression|Emotion\b", wsrc) and "QTimer" in wsrc)
    from automation import ALL_ACTION_TYPES
    check("T10 tidak ada jenis aksi baru (tetap 8); VTube Studio v4.5 tak mengenal AvatarWindow/AvatarPanel", len(ALL_ACTION_TYPES) == 8 and not any(("AvatarWindow" in (ROOT / "avatar" / f).read_text(encoding="utf-8") or "AvatarPanel" in (ROOT / "avatar" / f).read_text(encoding="utf-8")) for f in ("vtube.py", "avatar_manager.py") if (ROOT / "avatar" / f).exists()))
    check("T10 sprite_resolver/expression/avatar_panel tak diubah perilakunya (panel tetap tanpa kode resize/persist)", "persist" not in (ROOT / "ui" / "avatar_panel.py").read_text(encoding="utf-8") and "resize" not in (ROOT / "avatar" / "sprite_resolver.py").read_text(encoding="utf-8").lower())
    readme = (ROOT / "README.md").read_text(encoding="utf-8"); hand = (ROOT / "ARONA_HANDOFF_CONTEXT.md").read_text(encoding="utf-8")
    envs = ("ARONA_AVATAR_WINDOW_X", "ARONA_AVATAR_WINDOW_Y", "ARONA_AVATAR_WINDOW_SCALE")
    check("T10 README: versi 4.9.0, fitur resize/ingat posisi, 3 env var & perintah tes v4.9", "v4.9" in readme and all(e in readme for e in envs) and "test_v4_9_avatar_window_resize_persist.py" in readme)
    check("T10 HANDOFF: v4.9, 3 env var, window_geometry & tes v4.9 tercatat", "v4.9" in hand and all(e in hand for e in envs) and "window_geometry" in hand and "test_v4_9_avatar_window_resize_persist.py" in hand)
    for f in ("ui/avatar_window.py", "ui/window.py", "config/constants.py", "config/settings.py", "ui/settings_service.py", "avatar/window_geometry.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline="")
        tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        top = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
        check(f"T10 {f}: tanpa definisi ganda & CRLF konsisten", not dup and len(top) == len(set(top)) and text.count("\r\n") == text.count("\n"))
    skip("T11 Windows main_gui.py: resize roda/pojok/preset, penanda hover, posisi & skala bertahan setelah restart, Reset", "NOT YET VERIFIED — menunggu laporan Teacher")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)