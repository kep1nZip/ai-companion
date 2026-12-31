"""v4.12 — Playful (jahil, NON-seksual) Persona Mode & Naughty Expression. Tes OFFLINE & hermetik: DB sementara, provider palsu, .env di-mock.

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


DIRECTIVE = "MODE JAHIL"
class FakeProvider(LanguageModelProvider):
    """generate() = jalur Gemini-like; stream() = jalur Local-like. Menyimpan contents yang diterima."""
    def __init__(self, reply="Halo Sensei!"): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply
    def stream(self, contents):
        self.seen.append(contents); yield self.reply


class GenerateOnly(LanguageModelProvider):
    def __init__(self, reply="Halo Sensei!"): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply


def make_companion(db, provider=None, playful=False):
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
    c._playful_mode_enabled = playful
    return c


def texts(contents): return [p.text for m in contents for p in m.parts]
def has_directive(contents): return any(DIRECTIVE in (t or "") for t in texts(contents))
def norm(contents): return re.sub(r"pukul \d\d:\d\d", "pukul HH:MM", json.dumps([(m.role, [p.text for p in m.parts]) for m in contents], ensure_ascii=False))
def rows(db, table):
    c = sqlite3.connect(db)
    try: return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally: c.close()


from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from ui.theme import DARK_STYLESHEET
app.setStyleSheet(DARK_STYLESHEET)
from ui.settings_service import SettingsService
import ui.window as W
from developer.performance_debug import PerformanceTracker
from vision.vision import Vision
import struct, zlib
csrc = (ROOT / "ai" / "companion.py").read_text(encoding="utf-8")
rules_path = ROOT / "prompts" / "playful_rules.txt"
rules = rules_path.read_text(encoding="utf-8"); rules_raw = rules_path.read_bytes()

# ================= T01 default & kontrak toggle =================
check("T01 default konstanta PLAYFUL_MODE_ENABLED_DEFAULT False (opt-in)", K.PLAYFUL_MODE_ENABLED_DEFAULT is False)
clean = subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.PLAYFUL_MODE_ENABLED)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "ARONA_PLAYFUL_MODE_ENABLED"}, capture_output=True, text=True).stdout.strip()
check("T01 tanpa env: settings.PLAYFUL_MODE_ENABLED False", clean == "False")
on = subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.PLAYFUL_MODE_ENABLED)"], cwd=ROOT, env={**os.environ, "ARONA_PLAYFUL_MODE_ENABLED": "true"}, capture_output=True, text=True).stdout.strip()
check("T01 env ARONA_PLAYFUL_MODE_ENABLED=true -> True", on == "True")

with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp).resolve()
    def db(name): return str(TMP / name)
    cd = Companion.__new__(Companion)
    check("T01 Companion baru (atribut kelas default) -> is_playful_mode_enabled() False", cd.is_playful_mode_enabled() is False)
    cd.set_playful_mode_enabled(True); check("T01 set_playful_mode_enabled(True) -> True (live, instance)", cd.is_playful_mode_enabled() is True and Companion._playful_mode_enabled is False)
    cd.set_playful_mode_enabled(0); check("T01 set(0) -> bool False", cd.is_playful_mode_enabled() is False)

    # ================= T02 injeksi prompt =================
    p0 = FakeProvider(); c0 = make_companion(db("t02a.db"), p0, playful=False); c0.chat("Halo Arona")
    check("T02 mode MATI: arahan jahil TIDAK disuntik", not has_directive(p0.seen[-1]))
    p1 = FakeProvider(); c1 = make_companion(db("t02b.db"), p1, playful=True); c1.chat("Halo Arona"); s1 = p1.seen[-1]
    check("T02 mode NYALA: arahan disuntik tepat satu kali, role user", sum(DIRECTIVE in t for t in texts(s1)) == 1 and [m.role for m in s1 if DIRECTIVE in "".join(p.text or "" for p in m.parts)] == ["user"])
    idx = max(i for i, m in enumerate(s1) if DIRECTIVE in "".join(p.text or "" for p in m.parts))
    check("T02 arahan SEBELUM riwayat; pesan Teacher tetap Content user TERAKHIR (kontrak v4.3)", idx < len(s1) - 1 and s1[-1].role == "user" and texts(s1)[-1] == "Halo Arona")
    c1.set_playful_mode_enabled(False); c1.chat("Lagi"); check("T02 toggle dimatikan LIVE -> giliran berikutnya tanpa arahan", not has_directive(p1.seen[-1]))
    c1.set_playful_mode_enabled(True); c1.chat("Lagi 2"); check("T02 dinyalakan LIVE lagi -> arahan kembali", has_directive(p1.seen[-1]))
    ps = FakeProvider(); cs = make_companion(db("t02c.db"), ps, playful=True); "".join(cs.chat_stream("Halo")); check("T02 chat_stream() (jalur Local) juga menyuntik", has_directive(ps.seen[-1]))
    pg = GenerateOnly(); cg = make_companion(db("t02d.db"), pg, playful=True); cg.chat("Halo"); check("T02 jalur generate-only (Gemini-like) juga menyuntik", has_directive(pg.seen[-1]))
    pb = FakeProvider(); cb = make_companion(db("t02e.db"), pb, playful=True); cb.chat("Halo"); n1 = len(pb.seen[-1])
    pn = FakeProvider(); cn = make_companion(db("t02f.db"), pn, playful=False); cn.chat("Halo")
    check("T02 mode nyala hanya menambah tepat 1 Content dibanding mati (perilaku lain identik)", n1 == len(pn.seen[-1]) + 1)

    # ================= T03 isolasi autonomous =================
    p3 = FakeProvider("Sensei, sudah makan?"); c3 = make_companion(db("t03.db"), p3, playful=True)
    c3._conversation.add_user_message("halo"); c3._conversation.add_assistant_message("hai")
    auto = c3._build_autonomous_contents(DEFAULT_BEHAVIOR_STATE, None, None, None)
    check("T03 _build_autonomous_contents (mode nyala) TIDAK memuat arahan jahil", bool(auto) and not has_directive(auto))
    c3._initiative = SimpleNamespace(update=lambda *a, **k: DecisionResult(should_start=True, score=1.0, threshold=0.5), mark_started=lambda: None)
    c3._initiative_evidence_kwargs = lambda s: {}; c3._count_relevant_memories_for_vision = lambda v: 0; c3._detect_conversation_closure = lambda: False
    out = c3.check_autonomous_opportunity()
    check("T03 permintaan provider autonomous SUNGGUHAN (mode nyala) tak memuat arahan jahil", out == "Sensei, sudah makan?" and p3.seen and not any(has_directive(s) for s in p3.seen))
    auto_src = re.search(r"def check_autonomous_opportunity.*?(?=\n    def )", csrc, re.S).group(0) + re.search(r"def _build_autonomous_contents.*?(?=\n    def )", csrc, re.S).group(0)
    check("T03 kode autonomous tak menyebut playful/jahil", not re.search(r"playful|jahil", auto_src, re.I))
    check("T03 playful_rules.txt tak ada di _FILES/load_prompts (system prompt statis bersih)", "playful_rules.txt" not in P._FILES.values() and not any(DIRECTIVE in v for v in P.load_prompts().values()))
    check("T03 hanya satu pemanggil load_playful_rules() di companion.py", csrc.count("load_playful_rules()") == 1)

    # ================= T04 template & loader =================
    check("T04 load_playful_rules() memuat berkas & berawalan penanda", P.load_playful_rules().startswith("[MODE JAHIL"))
    check("T04 template <= 1200 karakter (muat konteks lokal 8k)", 0 < len(P.load_playful_rules()) <= 1200)
    low = rules.lower()
    check("T04 template: jahil/menggoda manis, tetap Sensei, jawaban akurat", all(k in low for k in ("meledek", "sensei", "akurat")))
    check("T04 template: batas TEGAS tidak seksual/vulgar/merendahkan", all(k in low for k in ("tidak seksual", "tidak vulgar", "tidak merendahkan")))
    check("T04 template: aturan keamanan aksi tetap berlaku", "keamanan aksi" in low)
    check("T04 template tanpa kata seksual eksplisit/flirty", not re.search(r"seksi|sensual|flirt|genit|sexy|nsfw|mesum|erotis|nakal dewasa", re.sub(r"tidak seksual|tidak vulgar", "", low)))
    check("T04 template CRLF konsisten & tanpa placeholder", rules_raw.count(b"\r\n") == rules_raw.count(b"\n") and "{" not in rules)
    orig = P.PROMPTS_DIR
    try:
        P.PROMPTS_DIR = TMP / "kosong"
        check("T04 berkas hilang -> load_playful_rules() '' tanpa crash", P.load_playful_rules() == "")
        P.PROMPTS_DIR = TMP
        (TMP / "playful_rules.txt").write_text("[MODE JAHIL] kustom Teacher", encoding="utf-8")
        check("T04 template bisa diedit Teacher (isi kustom terbaca)", P.load_playful_rules() == "[MODE JAHIL] kustom Teacher")
    finally:
        P.PROMPTS_DIR = orig
    with mock.patch.object(comp_mod, "load_playful_rules", lambda: ""):
        pe = FakeProvider(); ce = make_companion(db("t04e.db"), pe, playful=True)
        check("T04 chat dengan berkas kosong/hilang: normal, tanpa arahan, tidak crash", ce.chat("Halo") == "Halo Sensei!" and not has_directive(pe.seen[-1]))

    # ================= T05 ekspresi NAUGHTY =================
    check("T05 enum Expression punya NAUGHTY='naughty' (10 nilai)", Expression.NAUGHTY.value == "naughty" and len(list(Expression)) == 10)
    R = lambda reply, emo=None, mood=None, en=None, pm=False: resolve_expression(reply, emo, mood, en, 20, playful_mode=pm)
    check("T05 default playful_mode=False: tidak pernah naughty (happy tetap happy, tawa iseng tetap neutral)", R("hehe fufu", "happy") == Expression.HAPPY and R("hehe ciieee 😏") == Expression.NEUTRAL and resolve_expression("hehe", None, None, None) == Expression.NEUTRAL)
    check("T05 playful_mode=True: happy/excited/embarrassed -> naughty", all(R("x", e, pm=True) == Expression.NAUGHTY for e in ("happy", "excited", "embarrassed")))
    check("T05 playful_mode=True: isyarat tawa iseng saat netral -> naughty", all(R(t, pm=True) == Expression.NAUGHTY for t in ("hehe", "fufufu~", "ciieee Sensei", "ufufu", "😏")))
    check("T05 playful_mode=True: sad/angry/worried/sleepy/thinking TIDAK ditimpa", R("hehe", "sad", pm=True) == Expression.SAD and R("(red irregular halo) hehe", pm=True) == Expression.ANGRY and R("hehe", mood="lonely", pm=True) == Expression.WORRIED and R("hehe", en=10, pm=True) == Expression.SLEEPY and R("hehe", mood="focused", pm=True) == Expression.THINKING)
    check("T05 playful_mode=True tanpa isyarat & netral -> neutral", R("Baik, sudah selesai.", pm=True) == Expression.NEUTRAL)
    check("T05 kata biasa mengandung 'he' tidak memicu (mis. 'hebat', 'the')", R("hebat sekali, the end", pm=True) == Expression.NEUTRAL)

    # ================= T06 sprite & fallback =================
    def make_png(path):
        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        raw = b"".join(b"\x00" + bytes((200, 120, 160)) * 16 for _ in range(16))
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    from avatar.sprite_resolver import SpriteResolver
    SP = TMP / "sp"; SP.mkdir()
    for m in ("closed", "open"): make_png(SP / f"neutral_{m}.png")
    rs = SpriteResolver(str(SP))
    sel = rs.resolve("naughty", False)
    check("T06 tanpa naughty_*.png: fallback ke neutral_closed (tidak crash)", sel is not None and "neutral_closed" in str(getattr(sel, "path", sel)))
    make_png(SP / "naughty_closed.png"); make_png(SP / "naughty_open.png")
    rs2 = SpriteResolver(str(SP))
    s_c, s_o = rs2.resolve("naughty", False), rs2.resolve("naughty", True)
    check("T06 dengan naughty_closed/open.png: terpilih tepat (mulut tertutup & terbuka)", "naughty_closed" in str(getattr(s_c, "path", s_c)) and "naughty_open" in str(getattr(s_o, "path", s_o)))
    (SP / "naughty_closed.png").write_bytes(b"\xff\xd8\xff\xe0JPEG")
    rs3 = SpriteResolver(str(SP)); s3 = rs3.resolve("naughty", False)
    check("T06 naughty_closed.png palsu (JPEG diberi nama .png) ditolak -> fallback neutral", "neutral_closed" in str(getattr(s3, "path", s3)))

    # ================= T07 Settings & MainWindow =================
    BK = TMP / "bk"
    def build_window(db_, provider=None, svc_playful=False):
        comp = make_companion(db_, provider)
        with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
             mock.patch.object(W, "AVATAR_ASSETS_DIR", str(SPW)), mock.patch.object(W, "AVATAR_PANEL_ENABLED", True), \
             mock.patch.object(W, "AVATAR_WINDOW_X", None), mock.patch.object(W, "AVATAR_WINDOW_Y", None), mock.patch.object(W, "AVATAR_WINDOW_SCALE", 1.0), \
             mock.patch.object(W, "MEMORY_BACKUP_DIR", str(BK)), mock.patch("ui.settings_service.AVATAR_PANEL_ENABLED", True), \
             mock.patch("ui.settings_service.PLAYFUL_MODE_ENABLED", svc_playful):
            win = W.MainWindow(comp, Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m"), PerformanceTracker())
        return win, comp
    SPW = TMP / "spw"; SPW.mkdir()
    for m in ("closed", "open"):
        for e in ("neutral", "naughty"): make_png(SPW / f"{e}_{m}.png")
    def dispose(win):
        win._autonomous_timer.stop(); win._avatar_window.shutdown(); win.hide(); app.processEvents()
    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as wenv:
        win, comp = build_window(db("t07.db"))
        cb_ = win._settings_page._playful_mode_checkbox
        check("T07 [GUI] checkbox ada, label benar, default TIDAK tercentang", "playful" in cb_.text().lower() and cb_.isChecked() is False)
        seen_sig = []; win._settings_page.playful_mode_toggled.connect(seen_sig.append)
        cb_.setChecked(True)
        check("T07 [GUI] centang -> sinyal True, Companion live True, .env ditulis 'true'", seen_sig == [True] and comp.is_playful_mode_enabled() is True and any(c.args == ("ARONA_PLAYFUL_MODE_ENABLED", "true") for c in wenv.call_args_list))
        check("T07 [GUI] SettingsService.playful_mode_enabled ikut True (sesi)", win._settings_page._service.playful_mode_enabled is True)
        win._update_avatar_panel("hehe, ketahuan ya Sensei~", DEFAULT_BEHAVIOR_STATE)
        check("T07 [GUI] mode nyala + balasan iseng -> avatar 'naughty'", win._avatar_panel.expression == "naughty")
        cb_.setChecked(False)
        check("T07 [GUI] hapus centang -> Companion False, .env 'false', avatar kembali TIDAK naughty", comp.is_playful_mode_enabled() is False and any(c.args == ("ARONA_PLAYFUL_MODE_ENABLED", "false") for c in wenv.call_args_list) and win._avatar_panel.expression != "naughty")
        win._update_avatar_panel("hehe, ketahuan ya Sensei~", DEFAULT_BEHAVIOR_STATE)
        check("T07 [GUI] mode mati + balasan iseng -> tidak naughty", win._avatar_panel.expression != "naughty")
        win._settings_page._service.save_playful_mode_enabled = mock.Mock(side_effect=OSError("disk penuh"))
        cb_.setChecked(True)
        check("T07 [GUI] gagal menulis .env: tak crash & toggle tetap berlaku di sesi", comp.is_playful_mode_enabled() is True)
        win._companion.is_playful_mode_enabled = mock.Mock(return_value="ya")
        check("T07 [GUI] nilai non-True dari Companion dianggap MATI (hanya `is True`)", win._playful_mode_active() is False)
        dispose(win)
        winp, compp = build_window(db("t07b.db"), svc_playful=True)
        check("T07 [GUI] preferensi tersimpan True -> checkbox tercentang saat start", winp._settings_page._playful_mode_checkbox.isChecked() is True)
        dispose(winp)

    # ================= T08 pipeline aksi tak berubah =================
    from automation import ALL_ACTION_TYPES
    check("T08 tidak ada jenis aksi baru (tetap 8)", len(ALL_ACTION_TYPES) == 8)
    pol = AutomationPolicy(allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=True, workspaces=(ROOT,))
    pol2 = AutomationPolicy(allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=True, workspaces=(ROOT,))
    cpl = make_companion(db("t08.db"), playful=True); cpl._automation_policy = pol
    check("T08 mode nyala tak mengubah AutomationPolicy (tetap objek & status enabled)", cpl._automation_policy is pol and pol.enabled == pol2.enabled)
    wsrc = (ROOT / "ui" / "window.py").read_text(encoding="utf-8")
    check("T08 ActionConfirmCard tetap dipakai (tak dilewati mode jahil)", "_action_card.show_proposal" in wsrc and "playful" not in re.search(r"def _on_action_outcome.*?(?=\n    def )", wsrc, re.S).group(0).lower())

    # ================= T09 invarian & docs =================
    check("T09 VERSION >= 4.12.0", vtuple(K.VERSION) >= (4, 12, 0))
    check("T09 CONVERSATION_HISTORY_MAX_MESSAGES None (proses bersih)", subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.CONVERSATION_HISTORY_MAX_MESSAGES)"], cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "CONVERSATION_HISTORY_MAX_MESSAGES"}, capture_output=True, text=True).stdout.strip() == "None")
    check("T09 database/memory.db asli, vtube_token.json & .env Teacher tak berubah selama tes ini", sha(REAL_DB) == DB0 and sha(TOKEN) == TOK0 and sha(REAL_ENV) == ENV0)
    readme = (ROOT / "README.md").read_text(encoding="utf-8"); hand = (ROOT / "ARONA_HANDOFF_CONTEXT.md").read_text(encoding="utf-8")
    check("T09 README: v4.12, playful, non-sexual, env var, perintah tes", "v4.12" in readme and "playful" in readme.lower() and "non-sexual" in readme.lower() and "ARONA_PLAYFUL_MODE_ENABLED" in readme and "test_v4_12_playful_persona_naughty_expression.py" in readme)
    check("T09 HANDOFF: v4.12, env var, load_playful_rules, naughty, NOT YET VERIFIED & tes v4.12 tercatat", "v4.12" in hand and all(k in hand for k in ("ARONA_PLAYFUL_MODE_ENABLED", "load_playful_rules", "naughty", "test_v4_12_playful_persona_naughty_expression.py")))
    for f in ("ai/companion.py", "ai/personality.py", "avatar/expression.py", "ui/window.py", "ui/settings.py", "ui/settings_service.py", "config/constants.py", "config/settings.py"):
        text = (ROOT / f).read_text(encoding="utf-8", newline=""); tree = ast.parse(text); dup = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dup += [n for n in set(names) if names.count(n) > 1]
        check(f"T09 {f}: tanpa definisi ganda & CRLF konsisten", not dup and text.count("\r\n") == text.count("\n"))
    skip("T10 Windows main_gui.py: toggle di Settings -> gaya jahil tanpa restart; matikan -> normal; sprite naughty bila PNG ada; restart -> pilihan diingat", "NOT YET VERIFIED — menunggu laporan Teacher")

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️ ", n, "—", why)
print(f"Total: {len(results) + len(skips)} | Passed: {len(results) - failed} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)
