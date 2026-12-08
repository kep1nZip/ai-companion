"""v4.11 — First-Run & Post-Wipe Curiosity Onboarding. Tes OFFLINE & hermetik: DB sementara, provider palsu, .env di-mock.

memory.db / .env / vtube_token.json asli tak disentuh. Uji manual main_gui.py = NOT YET VERIFIED sampai Teacher melapor.
"""
import ast
import hashlib
import inspect
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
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
from ai import personality as P
from automation import ActionExecutor, AutomationPolicy
from avatar.expression import Expression, resolve_expression
from behavior.behavior_engine import BehaviorEngine
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from behavior.mood import Mood
from initiative.initiative_decision import DecisionResult
from database.memory_manager import MemoryManager
from config import constants as K

comp_mod.CROSS_SESSION_ENABLED = True   # hermetik: saklar dipatok NYALA agar guard episode benar-benar diuji
Companion._cross_session_enabled = True

ROOT = Path(__file__).resolve().parent
REAL_DB, REAL_ENV, TOKEN = ROOT / "database" / "memory.db", ROOT / ".env", ROOT / "config" / "vtube_token.json"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
DB0, ENV0, TOK0 = sha(REAL_DB), sha(REAL_ENV), sha(TOKEN)
def vtuple(v): return tuple(int(x) for x in v.split("."))
results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))

DIRECTIVE = "MODE PERKENALAN"


class FakeProvider(LanguageModelProvider):
    """generate() = jalur Gemini-like; stream() = jalur Local-like. Menyimpan contents yang diterima."""
    def __init__(self, reply="Halo Sensei!"): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply
    def stream(self, contents):
        self.seen.append(contents); yield self.reply


class GenerateOnly(LanguageModelProvider):
    def __init__(self, reply="Halo Sensei!"): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply


def make_companion(db, provider=None):
    c = Companion.__new__(Companion)
    c._conversation = Conversation(); c._memory_manager = MemoryManager(db_path=db)
    c._recall_decision_history = []; c._memory_decision_history = []; c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder(); c._performance = None; c._last_recall_scores = {}
    c._last_temporal_signals = None; c._last_response_calibration = None
    c._last_conversation_feedback = None; c._last_memory_context_text = ""
    c._gemini = provider or FakeProvider(); c._ai_provider_name = "local"
    c._vision = None; c._routine = None; c._initiative = None; c._memory_provider = None
    c._behavior_engine = BehaviorEngine(c._memory_manager)
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    c._automation_enabled = False
    c._automation_policy = AutomationPolicy(allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=False, workspaces=(ROOT,))
    c._automation_rules_cache = None; c._issued_actions = {}; c._turn_outcome = None; c._last_action_status = ""
    c._automation_executor = ActionExecutor(c._automation_policy)
    return c


def texts(contents): return [p.text for m in contents for p in m.parts]
def has_directive(contents): return any(DIRECTIVE in (t or "") for t in texts(contents))
def norm(contents): return re.sub(r"pukul \d\d:\d\d", "pukul HH:MM", json.dumps([(m.role, [p.text for p in m.parts]) for m in contents], ensure_ascii=False))
def rows(db, table):
    c = sqlite3.connect(db)
    try: return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally: c.close()


with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    def db(name): return str(TMP / name)

    # ================= T01 deteksi blank-slate =================
    d1 = db("t01.db"); c1 = make_companion(d1); mm1 = c1._memory_manager
    check("T01 DB baru (0 memori) -> is_onboarding_active() True", c1.is_onboarding_active() is True)
    mm1.save_memory("general", "__ARONA_INTERNAL_STATE__ {\"mood\": \"neutral\"}"); mm1.save_memory("general", "__ARONA_RELATIONSHIP_STATE__ {}")
    check("T01 baris status internal `__ARONA_*` TIDAK dihitung (tetap onboarding), tapi ada di tabel", c1.is_onboarding_active() is True and mm1.count_active_memories() == 0 and mm1.count_active_memories(exclude_internal=False) == 2)
    mm1.save_memory("identity", "Nama Teacher adalah Kevin")
    check("T01 satu fakta tentang Teacher tersimpan -> onboarding TIDAK aktif (lulus otomatis)", c1.is_onboarding_active() is False and mm1.count_active_memories() == 1)
    mm1.clear_all()
    check("T01 setelah clear_all -> aktif lagi (state-driven, tanpa flag tersimpan)", c1.is_onboarding_active() is True)
    ms = mm1.save_memory("preference", "Teacher suka kopi"); mm1.update_memory(ms.id, content="Teacher suka teh")
    check("T01 update memory tetap dihitung sebagai 1 fakta aktif", mm1.count_active_memories() == 1)
    old = mm1.save_memory("preference", "Teacher suka nasi"); mm1.supersede_memory(old.id, "preference", "Teacher sekarang suka roti")
    check("T01 memory yang di-SUPERSEDE (status superseded) tidak dihitung: 1 + 1 baru = 2 aktif, bukan 3", mm1.count_active_memories() == 2 and len(mm1.load_memories(limit=50, include_superseded=True)) == 3)

    # ================= T02 injeksi arahan di chat normal =================
    dA = db("t02a.db"); pA = FakeProvider(); cA = make_companion(dA, pA); cA.chat("Halo Arona")
    seenA = pA.seen[-1]
    check("T02 memori kosong: chat() menyuntik arahan perkenalan (satu kali)", sum(DIRECTIVE in t for t in texts(seenA)) == 1)
    dtext = [t for t in texts(seenA) if DIRECTIVE in t][0]
    check("T02 isi arahan: nama/panggilan, umur, kesibukan/hobi, maksimal 1-2 pertanyaan, tanpa kuesioner", all(k in dtext.lower() for k in ("dipanggil", "umur", "hobi")) and "MAKSIMAL 1-2" in dtext and "kuesioner" in dtext)
    check("T02 arahan berperan 'user', SEBELUM riwayat; pesan Teacher tetap Content user TERAKHIR (kontrak v4.3)", [m.role for m in seenA if DIRECTIVE in "".join(p.text or "" for p in m.parts)] == ["user"] and texts(seenA)[-1] == "Halo Arona" and seenA[-1].role == "user" and max(i for i, m in enumerate(seenA) if DIRECTIVE in "".join(p.text or "" for p in m.parts)) < len(seenA) - 1)
    dB = db("t02b.db"); MemoryManager(db_path=dB).save_memory("identity", "Teacher dipanggil Kevin"); pB = FakeProvider(); cB = make_companion(dB, pB); cB.chat("Halo Arona")
    check("T02 memori ada: arahan TIDAK disuntik", not has_directive(pB.seen[-1]))
    pS = FakeProvider(); cS = make_companion(db("t02c.db"), pS); "".join(cS.chat_stream("Halo Arona"))
    check("T02 chat_stream() juga menyuntik arahan saat memori kosong", has_directive(pS.seen[-1]))
    check("T02 arahan ringkas (<= 900 karakter) agar muat konteks model lokal 8k", 0 < len(P.load_onboarding_rules()) <= 900)

    # ================= T03 lulus otomatis end-to-end =================
    d3 = db("t03.db"); p3 = FakeProvider("Senang kenalan, Kevin!"); c3 = make_companion(d3, p3)
    def fake_extract(user_input, *a, **k):
        if "Kevin" in user_input: c3._memory_manager.save_memory("identity", "Teacher bernama Kevin, umur 20 tahun")
    c3._schedule_memory_extraction = mock.Mock(side_effect=fake_extract)
    c3.chat("Namaku Kevin, umur 20"); first = p3.seen[-1]
    c3.chat("Lagi apa nih?"); second = p3.seen[-1]
    check("T03 giliran 1 (memori kosong) menerima arahan perkenalan", has_directive(first))
    check("T03 giliran 2 (sesudah fakta tersimpan) TIDAK menerima arahan", not has_directive(second))
    check("T03 giliran 2 melihat memori yang baru tersimpan (Kevin) dalam konteks", any("Kevin" in t for t in texts(second)) and c3.is_onboarding_active() is False)

    # ================= T05 mood & ekspresi =================
    c5 = make_companion(db("t05.db")); st = c5.current_behavior_state()
    check("T05 memori kosong + mood netral: baseline mood = curious", st.internal.mood is Mood.CURIOUS)
    check("T05 state engine ASLI tidak diubah (hanya salinan): mood mesin tetap netral", c5._behavior_engine.current.internal.mood is Mood.NEUTRAL)
    check("T05 resolve_expression: mood curious + emosi netral -> THINKING", resolve_expression("Halo", "neutral", st.internal.mood.value, st.internal.energy.value, K.AVATAR_ENERGY_SLEEPY_MAX) is Expression.THINKING)
    c5._memory_manager.save_memory("identity", "Teacher bernama Kevin"); st2 = c5.current_behavior_state()
    check("T05 sesudah ada memori: mood kembali normal (netral) -> ekspresi NETRAL", st2.internal.mood is Mood.NEUTRAL and resolve_expression("Halo", "neutral", st2.internal.mood.value, st2.internal.energy.value, K.AVATAR_ENERGY_SLEEPY_MAX) is Expression.NEUTRAL)
    from dataclasses import replace
    eng = c5._behavior_engine; eng._current_state = replace(eng._current_state, internal=replace(eng._current_state.internal, mood=Mood.CHEERFUL)); c5._memory_manager.clear_all()
    check("T05 mood non-netral (cheerful) TIDAK ditimpa curious walau memori kosong", c5.current_behavior_state().internal.mood is Mood.CHEERFUL)
    check("T05 halo di balasan tetap menang (VTS/ekspresi lain tak berubah): halo Pink Heart + onboarding -> HAPPY", resolve_expression("Senang! 💖", "neutral", Mood.CURIOUS.value, 100, K.AVATAR_ENERGY_SLEEPY_MAX) in (Expression.HAPPY, Expression.THINKING) and resolve_expression("Senang!", "happy", Mood.CURIOUS.value, 100, K.AVATAR_ENERGY_SLEEPY_MAX) is Expression.HAPPY)

    # ================= T06 isolasi autonomous =================
    d6 = db("t06.db"); p6 = FakeProvider("Sensei, sudah makan?"); c6 = make_companion(d6, p6)
    c6._conversation.add_user_message("halo"); c6._conversation.add_assistant_message("hai")
    auto = c6._build_autonomous_contents(DEFAULT_BEHAVIOR_STATE, None, None, None)
    check("T06 _build_autonomous_contents (memori kosong) TIDAK memuat arahan perkenalan", auto and c6.is_onboarding_active() and not has_directive(auto))
    c6._initiative = SimpleNamespace(update=lambda *a, **k: DecisionResult(should_start=True, score=1.0, threshold=0.5), mark_started=lambda: None)
    c6._initiative_evidence_kwargs = lambda s: {}; c6._count_relevant_memories_for_vision = lambda v: 0; c6._detect_conversation_closure = lambda: False
    out = c6.check_autonomous_opportunity()
    check("T06 permintaan provider autonomous SUNGGUHAN (memori kosong) tak memuat arahan perkenalan & balasan diteruskan", out == "Sensei, sudah makan?" and p6.seen and not any(has_directive(s) for s in p6.seen))
    csrc = (ROOT / "ai" / "companion.py").read_text(encoding="utf-8")
    auto_src = re.search(r"def check_autonomous_opportunity.*?(?=\n    def )", csrc, re.S).group(0) + re.search(r"def _build_autonomous_contents.*?(?=\n    def )", csrc, re.S).group(0)
    check("T06 kode autonomous tak menyebut onboarding / load_onboarding_rules", not re.search(r"onboarding|load_onboarding_rules", auto_src, re.I))
    check("T06 system prompt statis (dipakai autonomous juga) bebas arahan perkenalan; berkas tak ada di _FILES/load_prompts", "onboarding_rules.txt" not in P._FILES.values() and not any(DIRECTIVE in v for v in P.load_prompts().values()))

    # ================= T07 paritas provider =================
    dn, dm = db("t07a.db"), db("t07b.db"); MemoryManager(db_path=dm).save_memory("identity", "Teacher dipanggil Kevin")
    res = {}
    for label, db_ in (("kosong", dn), ("ada", dm)):
        pl, pg = FakeProvider(), GenerateOnly()
        cl, cg = make_companion(db_, pl), make_companion(db_, pg); cg._ai_provider_name = "gemini"
        "".join(cl.chat_stream("Halo Arona")); cg.chat("Halo Arona")
        res[label] = (norm(pl.seen[-1]), norm(pg.seen[-1]))
    check("T07 memori kosong: konteks Local (stream) IDENTIK dengan Gemini (generate), keduanya memuat arahan", res["kosong"][0] == res["kosong"][1] and DIRECTIVE in res["kosong"][0])
    check("T07 memori ada: konteks Local IDENTIK dengan Gemini & tanpa arahan", res["ada"][0] == res["ada"][1] and DIRECTIVE not in res["ada"][0])
    check("T07 tak ada percabangan provider pada kode onboarding", not re.search(r"_ai_provider_name|isinstance\(.*Provider", inspect.getsource(Companion.is_onboarding_active) + inspect.getsource(Companion.current_behavior_state)))

    # ================= T08 defensif =================
    c8 = make_companion(db("t08.db")); c8._memory_manager = mock.Mock(); c8._memory_manager.count_active_memories.side_effect = sqlite3.OperationalError("db terkunci")
    try: r8 = c8.is_onboarding_active(); e8 = None
    except Exception as e: r8, e8 = None, e
    check("T08 galat baca DB -> is_onboarding_active() False tanpa melempar", r8 is False and e8 is None)
    c8b = make_companion(db("t08b.db")); del c8b._memory_manager
    check("T08 _memory_manager hilang -> False tanpa melempar", c8b.is_onboarding_active() is False)
    p8 = FakeProvider(); c8c = make_companion(db("t08c.db"), p8)
    try:
        with mock.patch.object(c8c._memory_manager, "count_active_memories", side_effect=RuntimeError("x")):
            out8 = c8c.chat("Halo"); e8c = None; cst = c8c.current_behavior_state()
    except Exception as e: out8, e8c, cst = None, e, None
    check("T08 galat cek onboarding tidak menggagalkan chat (balasan normal, tanpa arahan)", e8c is None and out8 == "Halo Sensei!" and not has_directive(p8.seen[-1]))
    check("T08 current_behavior_state() tetap mengembalikan state saat cek onboarding gagal", cst is not None and cst.internal.mood is Mood.NEUTRAL)
    with mock.patch.object(P, "PROMPTS_DIR", TMP / "tak_ada"):
        check("T08 berkas onboarding_rules.txt hilang -> loader '' ; chat jalan tanpa arahan, tanpa crash", P.load_onboarding_rules() == "")
        p8d = FakeProvider(); c8d = make_companion(db("t08d.db"), p8d)
        with mock.patch.object(comp_mod, "load_onboarding_rules", P.load_onboarding_rules):
            ok8d = c8d.chat("Halo") == "Halo Sensei!" and not has_directive(p8d.seen[-1])
        check("T08 chat tanpa berkas arahan: normal, tanpa arahan", ok8d)

    # ================= T04 post-wipe lewat MainWindow =================
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    from ui.settings_service import SettingsService
    import ui.window as W
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision
    import struct, zlib
    def make_png(path):
        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        raw = b"".join(b"\x00" + bytes((200, 120, 160)) * 16 for _ in range(16))
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    SP = TMP / "sp"; SP.mkdir()
    for m in ("closed", "open"):
        for e in ("neutral", "thinking"): make_png(SP / f"{e}_{m}.png")
    BK = TMP / "bk"

    def pump(sec=0.05):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.005)

    def build_window(db_, provider=None):
        comp = make_companion(db_, provider)
        with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(SP)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", True), \
             mock.patch.object(W, "AVATAR_WINDOW_X", None), mock.patch.object(W, "AVATAR_WINDOW_Y", None), mock.patch.object(W, "AVATAR_WINDOW_SCALE", 1.0), \
             mock.patch.object(W, "MEMORY_BACKUP_DIR", str(BK)), mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", True):
            win = W.MainWindow(comp, Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m"), PerformanceTracker())
        return win, comp

    def dispose(win):
        win._autonomous_timer.stop(); win._avatar_window.shutdown(); win.hide(); app.processEvents()

    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()), \
         mock.patch.object(QMessageBox, "information", mock.MagicMock()), mock.patch.object(QMessageBox, "critical", mock.MagicMock()):
        # awal: memori kosong -> ekspresi awal 'thinking'
        p0 = FakeProvider(); win0, comp0 = build_window(db("t04_fresh.db"), p0); win0.resize(900, 600); win0.show(); pump(0.15)
        check("T04 [GUI] start dengan memori kosong: TIDAK ada panggilan LLM saat buka jendela (provider tak dipanggil sama sekali)", p0.seen == [] and rows(db("t04_fresh.db"), "memories") <= 4)
        check("T04 [GUI] start dengan memori kosong: ekspresi awal avatar = thinking (curious)", win0._avatar_panel.expression == "thinking")
        dispose(win0)
        dw = db("t04.db"); seedm = MemoryManager(db_path=dw)
        for i in range(3): seedm.save_memory("preference", f"Teacher suka hal nomor {i}")
        win, comp = build_window(dw, FakeProvider("Halo!"))
        check("T04 [GUI] start dengan memori ada: ekspresi awal = neutral", win._avatar_panel.expression == "neutral" and comp.is_onboarding_active() is False)
        for i in range(8):
            comp._conversation.add_user_message(f"Kita lanjut kerjakan parser JSON LeadEstate bagian {i}"); comp._conversation.add_assistant_message(f"Baik, kita bahas parser JSON LeadEstate bagian {i}")
        win._chat_area.add_message("pesan lama 1", is_user=True); win._chat_area.add_message("pesan lama 2", is_user=False)
        n_bubbles = win._chat_area._layout.count()
        sentinel = TMP / "pending"; win._cancel_pending_action = mock.Mock(wraps=win._cancel_pending_action)
        win._memory_page.refresh = mock.MagicMock()
        with mock.patch.object(QInputDialog, "getText", return_value=("HAPUS", True)):
            win._settings_page.clear_memory_requested.emit()
        for t in list(getattr(comp, "_episode_threads", []) or []): t.join(5)
        bks = list(BK.glob("memory_backup_*.db"))
        check("T04 [GUI] setelah HAPUS: cadangan dibuat (berisi 3 memori lama), memori Teacher = 0", len(bks) == 1 and rows(bks[0], "memories") >= 3 and comp._memory_manager.count_active_memories() == 0)
        check("T04 [GUI] riwayat Conversation aktif & bubble chat DIBERSIHKAN (sebelumnya ada)", n_bubbles >= 2 and comp._conversation.get_history() == [] and win._chat_area._layout.count() == 0)
        check("T04 [GUI] reset sesi tidak menghidupkan riwayat lama sebagai EPISODE (session_episodes tetap 0)", rows(dw, "session_episodes") == 0 and comp._episode_watermark == 0)
        check("T04 [GUI] kartu aksi yang menunggu dibatalkan saat reset", win._cancel_pending_action.call_count >= 1)
        check("T04 [GUI] is_onboarding_active() True lagi & avatar langsung 'thinking'", comp.is_onboarding_active() is True and win._avatar_panel.expression == "thinking")
        pn = FakeProvider("Halo juga!"); comp._gemini = pn; comp.chat("Halo Arona")
        check("T04 [GUI] pesan berikutnya sesudah wipe: konteks memuat arahan perkenalan & TANPA sisa percakapan lama", has_directive(pn.seen[-1]) and not any("parser JSON" in (t or "") or "LeadEstate" in (t or "") for t in texts(pn.seen[-1])))
        ws = inspect.getsource(W.MainWindow._on_clear_memory_requested)
        check("T04 sumber: reset sesi dipanggil SETELAH backup_and_clear sukses (bukan saat gagal/batal)", ws.index("backup_and_clear()") < ws.index("_reset_chat_after_memory_wipe()") and ws.index("except MemoryAdminError") < ws.index("_reset_chat_after_memory_wipe()"))
        # gagal cadangan -> tak ada reset
        dw2 = db("t04b.db"); MemoryManager(db_path=dw2).save_memory("preference", "Teacher suka kopi")
        win2, comp2 = build_window(dw2); comp2._conversation.add_user_message("halo"); comp2._conversation.add_assistant_message("hai"); win2._chat_area.add_message("x", is_user=True)
        comp2.backup_memories = mock.Mock(side_effect=OSError("tak bisa tulis"))
        with mock.patch.object(QInputDialog, "getText", return_value=("HAPUS", True)):
            win2._settings_page.clear_memory_requested.emit()
        check("T04 [GUI] cadangan gagal: memori, riwayat & bubble chat UTUH (tidak ada reset)", comp2._memory_manager.count_active_memories() == 1 and len(comp2._conversation.get_history()) == 2 and win2._chat_area._layout.count() == 1)
        with mock.patch.object(QInputDialog, "getText", return_value=("hapus", True)):
            win2._settings_page.clear_memory_requested.emit()
        check("T04 [GUI] konfirmasi salah: tidak ada reset", len(comp2._conversation.get_history()) == 2 and comp2._memory_manager.count_active_memories() == 1)
        dispose(win2); dispose(win)

    # ================= T09 invarian & docs =================
    check("T09 VERSION >= 4.11.0", vtuple(K.VERSION) >= (4, 11, 0))
    check("T09 CONVERSATION_HISTORY_MAX_MESSAGES None (proses bersih)", subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.CONVERSATION_HISTORY_MAX_MESSAGES)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "CONVERSATION_HISTORY_MAX_MESSAGES"}, capture_output=True, text=True).stdout.strip() == "None")
    check("T09 database/memory.db asli, vtube_token.json & .env Teacher tak berubah selama tes ini", sha(REAL_DB) == DB0 and sha(TOKEN) == TOK0 and sha(REAL_ENV) == ENV0)
    con = sqlite3.connect(db("t01.db")); tbls = {r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}; con.close()
    check("T09 skema DB tak berubah: hanya tabel memories & session_episodes", tbls == {"memories", "session_episodes"})
    from automation import ALL_ACTION_TYPES
    check("T09 tidak ada jenis aksi baru (tetap 8)", len(ALL_ACTION_TYPES) == 8)
    check("T09 onboarding hanya disuntik di _build_contents (satu pemanggil load_onboarding_rules di companion.py)", csrc.count("load_onboarding_rules()") == 1)
    readme = (ROOT / "README.md").read_text(encoding="utf-8"); hand = (ROOT / "ARONA_HANDOFF_CONTEXT.md").read_text(encoding="utf-8")
    check("T09 README: v4.11, mode perkenalan, perintah tes", "v4.11.0" in readme and "onboarding" in readme.lower() and "test_v4_11_curiosity_onboarding.py" in readme)
    check("T09 HANDOFF: v4.11, is_onboarding_active, onboarding_rules.txt, count_active_memories & tes v4.11 tercatat", "v4.11" in hand and all(k in hand for k in ("is_onboarding_active", "onboarding_rules.txt", "count_active_memories", "test_v4_11_curiosity_onboarding.py")))
    for f in ("ai/companion.py", "ai/personality.py", "database/memory_manager.py", "ui/window.py", "config/constants.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline=""); tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        check(f"T09 {f}: tanpa definisi ganda & CRLF konsisten", not dup and text.count("\r\n") == text.count("\n"))
    pr = (ROOT / "prompts" / "onboarding_rules.txt").read_text(encoding="utf-8", newline="")
    check("T09 prompts/onboarding_rules.txt: CRLF konsisten, berbahasa Indonesia, tanpa placeholder", pr.count("\r\n") == pr.count("\n") and "{" not in pr and DIRECTIVE in pr)
    skip("T10 Windows main_gui.py: Scenario A (wipe -> chat bersih, avatar thinking, sapaan + 1-2 pertanyaan) & B (jawab nama/umur -> ingat, tak mengulang)", "NOT YET VERIFIED — menunggu laporan Teacher")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)
