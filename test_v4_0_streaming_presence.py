"""v4.0 — Real-Time Streaming & Live Presence. Tes OFFLINE (tanpa LLM/GPU/mic/VTube).

Satu-satunya soket yang dipakai adalah server HTTP di 127.0.0.1 milik tes ini
sendiri (untuk membuktikan perilaku idle-timeout LocalProvider.stream pada
koneksi nyata). Tidak ada network keluar.

[APP-CONTROLLED] saja; perilaku streaming di mesin Teacher (kelancaran visual,
~3 t/s, sinkron TTS/Live2D) = checklist manual di V4.0_EXECUTION_REPORT.md.
"""
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")

for _name in ("sounddevice", "faster_whisper"):
    try:
        __import__(_name)
    except (ImportError, OSError):
        sys.modules[_name] = types.ModuleType(_name)
if not hasattr(sys.modules["sounddevice"], "InputStream"):
    sd = sys.modules["sounddevice"]
    sd.play = lambda *a, **k: None; sd.wait = lambda: None; sd.stop = lambda: None; sd.InputStream = mock.MagicMock()
if not hasattr(sys.modules["faster_whisper"], "WhisperModel"):
    sys.modules["faster_whisper"].WhisperModel = mock.MagicMock()

from google.genai import types as gtypes
from google.genai.errors import ClientError, ServerError

from ai.companion import Companion, CompanionError, RateLimitError
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.providers.base import (
    LanguageModelProvider, ProviderError, ProviderRateLimitError, ProviderResponseError,
)
from ai.providers.local_provider import LocalProvider, parse_sse_line
from ai.providers.gemini_provider import GeminiProvider
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from database.memory_manager import MemoryManager

ROOT = Path(__file__).resolve().parent
results = []
skips = []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))

# ---------------------------------------------------------------- harness
class FakeProvider(LanguageModelProvider):
    """Provider palsu: `reply` untuk generate(), `chunks` untuk stream()."""
    def __init__(self, reply="halo Teacher", chunks=None, fail_after=None, fail_with=None):
        self.reply, self.chunks = reply, chunks if chunks is not None else [reply]
        self.fail_after, self.fail_with = fail_after, fail_with
        self.seen = []
    def generate(self, contents):
        self.seen.append(contents); return self.reply
    def stream(self, contents):
        self.seen.append(contents)
        for i, c in enumerate(self.chunks):
            if self.fail_after is not None and i == self.fail_after:
                raise self.fail_with
            yield c
        if self.fail_after is not None and self.fail_after >= len(self.chunks):
            raise self.fail_with

class GenerateOnlyDuck:
    """Bukan subclass apa pun, tanpa stream() sama sekali."""
    def __init__(self, reply): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply

class GenerateOnlySub(LanguageModelProvider):
    def __init__(self, reply): self.reply = reply
    def generate(self, contents): return self.reply

def make_companion(db, provider):
    c = Companion.__new__(Companion)
    c._conversation = Conversation(); c._memory_manager = MemoryManager(db_path=db)
    c._recall_decision_history = []; c._memory_decision_history = []; c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder(); c._performance = None; c._last_recall_scores = {}
    c._last_temporal_signals = None; c._last_response_calibration = None
    c._last_conversation_feedback = None; c._last_memory_context_text = ""
    c._gemini = provider; c._ai_provider_name = "local"
    c._vision = None; c._routine = None; c._initiative = None
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    return c

def norm(contents):
    text = json.dumps([(c.role, [p.text for p in c.parts]) for c in contents], ensure_ascii=False)
    return re.sub(r"pukul \d\d:\d\d", "pukul HH:MM", text)

def history_texts(c):
    return [(m.role, m.parts[0].text) for m in c._conversation.get_history()]

with tempfile.TemporaryDirectory() as tmp:
    db = os.path.join(tmp, "t.db")
    seed = MemoryManager(db_path=db)
    seed.save_memory("identity", "User ingin dipanggil dengan sebutan Kepin-Sensei, bukan Teacher.")
    seed.save_memory("project", "Teacher mengerjakan parser JSON untuk LeadEstate")
    for i in range(12):
        seed.save_memory("relationship", f"Teacher menyayangi Arona versi {i}")

    # ---------------- T01 chunk emission & assembly
    p = FakeProvider(chunks=["Ha", "", "lo ", "Kepin", "", "-sensei!"])
    c = make_companion(db, p)
    got = list(c.chat_stream("halo"))
    check("T01 delta berurutan, string kosong tidak di-yield", got == ["Ha", "lo ", "Kepin", "-sensei!"])
    check("T01 full reply tersusun identik & masuk Conversation",
          history_texts(c) == [("user", "halo"), ("model", "Ha" "lo " "Kepin" "-sensei!")])
    pw = FakeProvider(reply="  hi\n", chunks=["  h", "i\n"])
    c1 = make_companion(db, pw); c1.chat("x"); c2 = make_companion(db, pw); list(c2.chat_stream("x"))
    check("T01 spasi/newline awal-akhir identik dengan non-streaming", history_texts(c1)[-1] == history_texts(c2)[-1] == ("model", "  hi\n"))

    # ---------------- T02 context equivalence chat vs chat_stream
    msgs = ["halo", "besok aku mau lanjut parser JSON, jelaskan detail ya", "balik ke parser JSON tadi"]
    pa, pb = FakeProvider("ok"), FakeProvider("ok")
    ca, cb = make_companion(db, pa), make_companion(db, pb)
    for m in msgs:
        ca.chat(m); list(cb.chat_stream(m))
    check("T02 contents identik byte-per-byte (3 giliran: alamat, temporal, reference)",
          [norm(x) for x in pa.seen] == [norm(x) for x in pb.seen] and len(pa.seen) == 3)
    check("T02 memory panggilan 'Kepin-Sensei' ter-pin di jalur stream", "Kepin-Sensei" in cb._last_memory_context_text)

    # ---------------- T03 provider fallback
    cd = make_companion(db, GenerateOnlyDuck("balasan duck"))
    check("T03 provider tanpa stream() (duck) -> 1 chunk penuh", list(cd.chat_stream("hai")) == ["balasan duck"])
    cs = make_companion(db, GenerateOnlySub("balasan sub"))
    check("T03 subclass LanguageModelProvider hanya generate() -> default stream()", list(cs.chat_stream("hai")) == ["balasan sub"])
    class NIStream(GenerateOnlySub):
        def stream(self, contents): raise NotImplementedError
    cn = make_companion(db, NIStream("balasan ni"))
    check("T03 stream() NotImplementedError sebelum chunk -> fallback generate()", list(cn.chat_stream("hai")) == ["balasan ni"])
    check("T03 fallback tetap difinalisasi sekali", cn._schedule_memory_extraction.call_count == 1 and history_texts(cn)[-1] == ("model", "balasan ni"))

    # ---------------- T04 post-stream side effects exactly once, never mid-stream
    c = make_companion(db, FakeProvider(chunks=["a", "b", "c"]))
    mid = []
    for i, d in enumerate(c.chat_stream("halo")):
        mid.append((c._schedule_memory_extraction.call_count, len(c._conversation.get_history())))
    check("T04 selama stream: 0 ekstraksi memory & riwayat hanya berisi pesan Teacher", mid == [(0, 1)] * 3)
    check("T04 setelah stream: ekstraksi dijadwalkan TEPAT 1x", c._schedule_memory_extraction.call_count == 1)
    check("T04 ekstraksi menerima pesan Teacher (bukan potongan)", c._schedule_memory_extraction.call_args.args == ("halo",))
    check("T04 behavior update tepat 1x", c._update_behavior.call_count == 1)
    check("T04 assistant masuk Conversation 1x (utuh 'abc')", [m for m in history_texts(c) if m[0] == "model"] == [("model", "abc")])

    # ---------------- T05 mid-stream failure / empty / cancel
    c = make_companion(db, FakeProvider(chunks=["pot", "ongan"], fail_after=1, fail_with=ProviderError("stall")))
    seen, err = [], None
    try:
        for d in c.chat_stream("halo"): seen.append(d)
    except CompanionError as e:
        err = e
    check("T05 stream putus di tengah -> CompanionError, potongan sebelumnya sempat terkirim", isinstance(err, CompanionError) and seen == ["pot"])
    check("T05 tidak ada riwayat setengah jadi (pesan Teacher di-rollback)", c._conversation.get_history() == [])
    check("T05 tidak ada ekstraksi memory dari teks parsial", c._schedule_memory_extraction.call_count == 0)
    c._gemini = FakeProvider(chunks=["pulih"])
    check("T05 Companion tetap bisa dipakai di giliran berikutnya", list(c.chat_stream("lagi")) == ["pulih"] and len(c._conversation.get_history()) == 2)
    c = make_companion(db, FakeProvider(chunks=["x"], fail_after=0, fail_with=ProviderRateLimitError("429")))
    try: list(c.chat_stream("halo")); rl = False
    except RateLimitError: rl = True
    check("T05 rate limit -> RateLimitError (sama dengan chat())", rl and c._conversation.get_history() == [])
    c = make_companion(db, FakeProvider(chunks=["", "  "]))
    try: list(c.chat_stream("halo")); em = False
    except CompanionError: em = True
    check("T05 balasan kosong/whitespace -> CompanionError + rollback + tanpa ekstraksi",
          em and c._conversation.get_history() == [] and c._schedule_memory_extraction.call_count == 0)
    c = make_companion(db, FakeProvider(chunks=["a", "b", "c"]))
    g = c.chat_stream("halo"); next(g); g.close()
    check("T05 generator ditutup dini = giliran dibatalkan (rollback, tanpa finalisasi)",
          c._conversation.get_history() == [] and c._schedule_memory_extraction.call_count == 0)
    c = make_companion(db, FakeProvider("x"))
    class Boom(FakeProvider):
        def stream(self, contents):
            yield "a"; raise ValueError("bug tak terduga")
    c._gemini = Boom()
    try: list(c.chat_stream("halo"))
    except ValueError: pass
    check("T05 exception non-provider tak terduga: riwayat tetap bersih", c._conversation.get_history() == [])

    # ---------------- T06 LocalProvider SSE parsing + timeout
    P = lambda l: parse_sse_line(l)
    check("T06 parse delta normal", P('data: {"choices":[{"delta":{"content":"Hai"}}]}') == (False, "Hai"))
    check("T06 [DONE] -> done", P("data: [DONE]") == (True, ""))
    check("T06 delta kosong/None/role-only/choices kosong diabaikan",
          all(P(l) == (False, "") for l in (
              'data: {"choices":[{"delta":{"content":""}}]}', 'data: {"choices":[{"delta":{"content":null}}]}',
              'data: {"choices":[{"delta":{"role":"assistant"}}]}', 'data: {"choices":[]}',
              'data: {"usage":{"total_tokens":3}}')))
    check("T06 baris kosong/komentar/JSON rusak/non-data diabaikan",
          all(P(l) == (False, "") for l in ("", ": keep-alive", "event: x", "data: {rusak", "data:")))
    check("T06 reasoning_content diabaikan (hanya content)", P('data: {"choices":[{"delta":{"reasoning_content":"mikir"}}]}') == (False, ""))
    try: P('data: {"error":{"message":"oom"}}'); er = False
    except ProviderError: er = True
    check("T06 frame error di stream -> ProviderError", er)

    lp = LocalProvider(system_prompt="s", model_name="m", timeout=77.0, max_tokens=512)
    to = lp.stream_timeout()
    check("T06 timeout: read = LOCAL_PROVIDER_TIMEOUT (idle), connect/write/pool terpisah",
          to.read == 77.0 and to.connect == 10.0 and to.write == 30.0 and to.pool == 10.0)
    captured = {}
    class FakeResp:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_lines(self):
            yield ""; yield 'data: {"choices":[{"delta":{"role":"assistant"}}]}'
            yield 'data: {"choices":[{"delta":{"content":"Ha"}}]}'; yield ""
            yield 'data: {"choices":[{"delta":{"content":"lo"}}]}'; yield "data: [DONE]"
            yield 'data: {"choices":[{"delta":{"content":"TIDAK BOLEH"}}]}'
    def fake_stream(method, url, **kw): captured.update(kw, method=method, url=url); return FakeResp()
    contents = [gtypes.Content(role="user", parts=[gtypes.Part(text="hi")])]
    with mock.patch("ai.providers.local_provider.httpx.stream", fake_stream):
        out = list(lp.stream(contents))
    check("T06 stream() meng-yield delta bermakna & berhenti di [DONE]", out == ["Ha", "lo"])
    check("T06 payload stream=true + max_tokens + endpoint chat/completions",
          captured["json"]["stream"] is True and captured["json"]["max_tokens"] == 512 and captured["url"].endswith("/chat/completions"))
    check("T06 timeout httpx yang dipakai = stream_timeout()", captured["timeout"] == to)
    class NoStreamResp(FakeResp):
        def iter_lines(self): yield "data: [DONE]"
    with mock.patch("ai.providers.local_provider.httpx.stream", lambda *a, **k: NoStreamResp()):
        try: list(lp.stream(contents)); ee = False
        except ProviderResponseError: ee = True
    check("T06 stream tanpa konten sama sekali -> ProviderResponseError", ee)
    with mock.patch("ai.providers.local_provider.httpx.stream", side_effect=__import__("httpx").ConnectError("x")):
        try: list(lp.stream(contents)); ce = False
        except ProviderError as e: ce = "terhubung" in str(e)
    check("T06 server mati -> ProviderError berpesan jelas", ce)

    # Bukti perilaku idle-timeout pada koneksi NYATA (server lokal milik tes).
    class SSE(BaseHTTPRequestHandler):
        mode = "slow"
        def log_message(self, *a): pass
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            def ev(t): self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n\n").encode()); self.wfile.flush()
            try:
                if SSE.mode == "slow":      # tiap jeda 0.2s < timeout 0.6s, total 1.4s > timeout
                    for i in range(7): ev(f"t{i} "); time.sleep(0.2)
                    self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()
                elif SSE.mode == "stall":   # 1 token lalu diam 1.5s > timeout
                    ev("awal "); time.sleep(1.5)
                elif SSE.mode == "silent":  # tidak ada token pertama
                    time.sleep(1.5)
            except (BrokenPipeError, ConnectionResetError):
                pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), SSE); threading.Thread(target=srv.serve_forever, daemon=True).start()
    live = LocalProvider(system_prompt="s", model_name="m", base_url=f"http://127.0.0.1:{srv.server_port}/v1", timeout=0.6)
    SSE.mode = "slow"; t0 = time.monotonic()
    out = "".join(live.stream(contents)); dt = time.monotonic() - t0
    check("T06 [koneksi nyata] generasi lambat > timeout total TIDAK terputus selama token terus datang",
          out == "t0 t1 t2 t3 t4 t5 t6 " and dt > 0.6)
    SSE.mode = "stall"; got = []
    try:
        for d in live.stream(contents): got.append(d)
        stalled = None
    except ProviderError as e:
        stalled = str(e)
    check("T06 [koneksi nyata] stall > timeout memutus stream (idle timeout), potongan awal sempat diterima",
          got == ["awal "] and stalled is not None and "idle" in stalled)
    SSE.mode = "silent"
    try: list(live.stream(contents)); silent = None
    except ProviderError as e: silent = str(e)
    check("T06 [koneksi nyata] tidak ada token pertama dalam timeout -> 'tidak merespons'", silent is not None and "timeout" in silent)
    srv.shutdown()

    # ---------------- T07 GeminiProvider stream
    def gemini_with(stream_impl):
        with mock.patch("ai.gemini.genai.Client") as cls:
            cls.return_value.models.generate_content_stream = stream_impl
            return GeminiProvider(api_key="x", model_name="m", system_prompt="s")
    mk = lambda text, fr="STOP": types.SimpleNamespace(text=text, candidates=[types.SimpleNamespace(finish_reason=fr)])
    gp = gemini_with(lambda **kw: iter([mk("Ha"), mk(None), mk(""), mk("lo")]))
    check("T07 yield hanya segmen teks tak kosong", list(gp.stream(contents)) == ["Ha", "lo"])
    gp = gemini_with(lambda **kw: iter([mk(None, "SAFETY")]))
    try: list(gp.stream(contents)); ge = False
    except ProviderResponseError: ge = True
    check("T07 stream tanpa teks -> ProviderResponseError", ge)
    def rl(**kw): raise ClientError(429, {"error": {"message": "q"}})
    try: list(gemini_with(rl).stream(contents)); r429 = False
    except ProviderRateLimitError: r429 = True
    check("T07 429 -> ProviderRateLimitError", r429)
    calls = {"n": 0}
    def flaky(**kw):
        calls["n"] += 1
        if calls["n"] == 1: raise ServerError(503, {"error": {"message": "busy"}})
        return iter([mk("pulih")])
    with mock.patch("ai.providers.gemini_provider.time.sleep"):
        check("T07 ServerError sebelum chunk pertama di-retry", list(gemini_with(flaky).stream(contents)) == ["pulih"] and calls["n"] == 2)
    def midfail(**kw):
        yield mk("sebagian")
        raise ServerError(503, {"error": {"message": "busy"}})
    got = []
    with mock.patch("ai.providers.gemini_provider.time.sleep") as sl:
        try:
            for d in gemini_with(midfail).stream(contents): got.append(d)
            mf = False
        except ProviderError: mf = True
    check("T07 ServerError di tengah stream: TIDAK di-retry (tak menggandakan teks), jadi ProviderError", mf and got == ["sebagian"] and not sl.called)

    # ---------------- T08 provider independence
    pl = FakeProvider("sama"); pl.__class__ = type("LocalLikeProvider", (FakeProvider,), {})
    pg = FakeProvider("sama"); pg.__class__ = type("GeminiLikeProvider", (FakeProvider,), {})
    cl = make_companion(db, pl); cg = make_companion(db, pg); cg._ai_provider_name = "gemini"
    for m in msgs: list(cl.chat_stream(m)); list(cg.chat_stream(m))
    check("T08 Local-like vs Gemini-like menerima contents identik", [norm(x) for x in pl.seen] == [norm(x) for x in pg.seen])
    src_prep = inspect.getsource(Companion._prepare_turn); src_stream = inspect.getsource(Companion.chat_stream)
    src_pstream = inspect.getsource(Companion._provider_stream)
    check("T08 jalur konteks/stream Companion tanpa percabangan per-provider",
          not re.search(r"isinstance|LocalProvider|GeminiProvider|== ?[\"'](local|gemini)", src_prep + src_stream + src_pstream)
          and "_ai_provider_name" not in src_prep)
    check("T08 chat() & chat_stream() memakai _prepare_turn/_finalize_turn yang sama",
          all("_prepare_turn(" in inspect.getsource(f) and "_finalize_turn(" in inspect.getsource(f) for f in (Companion.chat, Companion.chat_stream)))

    # ---------------- T12 autonomous flow separation
    auto_src = inspect.getsource(Companion.check_autonomous_opportunity) + inspect.getsource(Companion._build_autonomous_contents)
    check("T12 jalur autonomous tidak menyentuh chat_stream/_prepare_turn/_finalize_turn/_build_contents(",
          not re.search(r"chat_stream|_prepare_turn|_finalize_turn|self\._build_contents\(", auto_src))
    check("T12 chat_stream tidak menyentuh _build_autonomous_contents", "_build_autonomous_contents" not in src_stream + src_prep)

# ---------------- T13 invariants
from config import settings as S, constants as K
check("T13 CONVERSATION_HISTORY_MAX_MESSAGES tetap None (default)", S.CONVERSATION_HISTORY_MAX_MESSAGES is None)
# v4.1: VERSION naik ke 4.1.0 (spec v4.1 §7); invarian v4.0 = sudah >= 4.0.0 (seri 4.x).
check("T13 VERSION >= 4.0.0 (seri 4.x)", tuple(int(x) for x in K.VERSION.split(".")[:2]) >= (4, 0))
real_db = ROOT / "database" / "memory.db"
if real_db.exists():
    import sqlite3
    with tempfile.TemporaryDirectory() as t2:
        fresh = os.path.join(t2, "f.db"); MemoryManager(db_path=fresh)
        def schema(path, uri=False):
            con = sqlite3.connect(path, uri=uri)
            # v4.1: tabel aditif `session_episodes` (dan indeksnya) dikecualikan —
            # invarian v4.0 yang dijaga = skema `memories` + indeksnya tidak berubah.
            try: return sorted((r[0], r[1]) for r in con.execute("select type,name from sqlite_master where name not like 'sqlite_%' and name not like '%session_episodes%'"))
            finally: con.close()
        check("T13 skema memory.db asli = skema yang dibuat MemoryManager (tidak berubah)",
              schema(f"file:{real_db.as_posix()}?mode=ro", uri=True) == schema(fresh))
else:
    skip("T13 skema memory.db asli", "database/memory.db tidak ada di mesin ini")

# ---------------- T11 (bagian config + persistence)
# Hermetik: config/settings.py memakai load_dotenv(override=True), jadi .env mesin (mis. Teacher
# sudah menekan 🔕 -> ARONA_INITIATIVE_ENABLED=false) akan menimpa env tes. Subproses di bawah
# mematikan load_dotenv supaya yang diuji murni parsing default/nilai env.
def env_run(extra):
    env = {k: v for k, v in os.environ.items() if k != "ARONA_INITIATIVE_ENABLED"}; env.update(extra); env["GEMINI_API_KEY"] = "x"
    r = subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config.settings as s; print(s.INITIATIVE_ENABLED)"], cwd=ROOT, env=env, capture_output=True, text=True)
    return r.stdout.strip()
check("T11 default ARONA_INITIATIVE_ENABLED -> True", env_run({}) == "True")
check("T11 'false'/'0'/'off' -> False", all(env_run({"ARONA_INITIATIVE_ENABLED": v}) == "False" for v in ("false", "0", "off")))
check("T11 'true' -> True", env_run({"ARONA_INITIATIVE_ENABLED": "true"}) == "True")
from ui.settings_service import SettingsService
with tempfile.TemporaryDirectory() as t3:
    envf = os.path.join(t3, ".env"); Path(envf).write_text("GEMINI_API_KEY=x\nARONA_SPEECH_ENABLED=true\n")
    with mock.patch("ui.settings_service.find_dotenv", return_value=envf):
        SettingsService().save_initiative_enabled(False)
        t = Path(envf).read_text()
        check("T11 save_initiative_enabled(False) menulis ARONA_INITIATIVE_ENABLED=false ke .env", re.search(r"ARONA_INITIATIVE_ENABLED=.?false.?", t) is not None)
        check("T11 setting suara tidak tersentuh (independen)", "ARONA_SPEECH_ENABLED=true" in t.replace("'", "").replace('"', ""))
        SettingsService().save_initiative_enabled(True)
        check("T11 save True menimpa nilai (tanpa duplikat kunci)", Path(envf).read_text().count("ARONA_INITIATIVE_ENABLED") == 1 and "true" in Path(envf).read_text().split("ARONA_INITIATIVE_ENABLED")[1].split("\n")[0])

# ---------------- GUI (T09, T10, T11 gating)
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QFrame
app = QApplication.instance() or QApplication([])
from ui.theme import DARK_STYLESHEET
app.setStyleSheet(DARK_STYLESHEET)
import ui.window as W
from ui.chat import ChatArea
from developer.performance_debug import PerformanceTracker
from vision.vision import Vision

from PySide6.QtCore import QEvent
def flush_deletes():
    app.processEvents(); QApplication.sendPostedEvents(None, QEvent.DeferredDelete); app.processEvents()

def pump(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        app.processEvents(); time.sleep(0.01)
    app.processEvents(); return cond()

# --- T09a: ChatArea langsung
area = ChatArea(); area.resize(700, 500); area.show(); app.processEvents()
area.add_message("pesan teacher", is_user=True)
area.start_streaming_message(); app.processEvents()
arona_bubbles = lambda: [f for f in area.findChildren(QFrame) if f.objectName() == "aronaBubble"]
lbl_before = arona_bubbles()[0].findChild(QLabel, "bubbleLabel")
times = lambda: [l for l in arona_bubbles()[0].findChildren(QLabel) if l.objectName() == "bubbleTime"]
check("T09 satu bubble Arona dibuat saat start; timestamp tersembunyi selama stream", len(arona_bubbles()) == 1 and not times()[0].isVisible())
for ch in ["Halo ", "", "Kepin-", "sensei, ", "ini kalimat yang cukup panjang supaya bubble melebar sampai batas maksimum 460 piksel dan membungkus baris. " * 2]:
    area.append_streaming_chunk(ch); app.processEvents()
lbl_after = arona_bubbles()[0].findChild(QLabel, "bubbleLabel")
check("T09 chunk ditambahkan di tempat: tetap 1 bubble & label sama (tidak dibuat ulang)", len(arona_bubbles()) == 1 and lbl_before is lbl_after)
check("T09 teks = gabungan chunk (chunk kosong diabaikan)", lbl_after.text().startswith("Halo Kepin-sensei, ini kalimat"))
check("T09 lebar bubble mengikuti aturan maks (label <=460, bubble <=500)", lbl_after.minimumWidth() <= 460 and arona_bubbles()[0].maximumWidth() == 500 and arona_bubbles()[0].width() <= 500)
area.finish_streaming_message(timestamp=__import__("datetime").datetime(2026, 11, 30, 9, 5, 7)); app.processEvents()
check("T09 finish: bubbleTime HH:MM tampil + tooltip tanggal", times()[0].isVisible() and times()[0].text() == "09:05" and times()[0].toolTip() == "30/11/2026 09:05:07")
_txt_done = lbl_after.text(); area.append_streaming_chunk("TAMBAHAN"); app.processEvents()
check("T09 setelah finish tidak ada stream aktif; append berikutnya no-op", not area.has_streaming_message() and lbl_after.text() == _txt_done)
area.start_streaming_message(); area.abort_streaming_message(); flush_deletes()
check("T09 abort (belum ada teks) membuang bubble", len(arona_bubbles()) == 1)
area.start_streaming_message(); area.clear_messages(); flush_deletes()
check("T09 clear_messages saat stream aktif tidak crash & mereset state", not area.has_streaming_message())
area.close()

# --- T09b/T10/T11: MainWindow + ChatWorker sungguhan
with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
     mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
     mock.patch("ui.settings_service.SettingsService.save_speech_enabled", mock.MagicMock()), \
     mock.patch("ui.settings_service.SettingsService.save_initiative_enabled", mock.MagicMock()) as save_init:
    perf = PerformanceTracker()
    vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m")
    comp = Companion(vision=vision, performance_tracker=perf, provider=mock.MagicMock(), memory_provider=mock.MagicMock(),
                     ai_model_name="mock", memory_model_name="mock")
    # Hermetik: nilai awal tombol inisiatif tidak boleh bergantung pada .env mesin.
    with mock.patch.object(W, "INITIATIVE_ENABLED", True):
        win = W.MainWindow(comp, vision, perf)
    win.resize(900, 600); win.show(); app.processEvents()
    win._on_navigate("chat")
    bubbles = lambda: [f for f in win._chat_area.findChildren(QFrame) if f.objectName() == "aronaBubble"]
    vm = win._voice_manager
    vm._tts = mock.Mock(); vm._tts.synthesize.return_value = b"\x00\x00" * 10; vm._player = mock.Mock()

    order = []
    def good_stream(user_input):
        for part in ["Halo, ", "Kepin-sensei", "! Ini jawabannya."]:
            order.append(("chunk", vm._tts.synthesize.call_count)); time.sleep(0.07); yield part
    def send(text, stream_fn):
        comp.chat_stream = stream_fn
        win._input_box.setText(text); win._handle_send()
        return pump(lambda: win._input_box.isEnabled() and (win._worker is None or win._worker.isFinished()))

    # T10a: suara MATI -> teks mengalir, TTS tidak dipanggil
    vm.set_speech_enabled(False); win._speak_worker = None
    ok = send("jelaskan JWT", good_stream)
    check("T09 [GUI] 1 bubble Arona terisi penuh lewat ChatWorker; input & tombol Send aktif lagi",
          ok and len(bubbles()) == 1 and bubbles()[0].findChild(QLabel, "bubbleLabel").text() == "Halo, Kepin-sensei! Ini jawabannya."
          and win._input_box.isEnabled() and win._send_button.isEnabled())
    tl = [l for l in bubbles()[0].findChildren(QLabel) if l.objectName() == "bubbleTime"][0]
    check("T09 [GUI] timestamp HH:MM tampil setelah selesai", tl.isVisible() and re.fullmatch(r"\d\d:\d\d", tl.text()) is not None)
    check("T10 suara mati: teks selesai, TTS tidak dipanggil, tidak ada SpeakWorker", vm._tts.synthesize.call_count == 0 and win._speak_worker is None)

    # T10b: suara NYALA -> TTS tepat 1x, utuh, SESUDAH semua chunk
    vm.set_speech_enabled(True); order.clear(); vm._tts.synthesize.reset_mock()
    win._chat_area.clear_messages(); flush_deletes()
    ok = send("lagi", good_stream)
    pump(lambda: win._speak_worker is not None and win._speak_worker.isFinished())
    check("T10 suara nyala: TTS dipanggil tepat 1x dengan balasan LENGKAP", vm._tts.synthesize.call_count == 1 and vm._tts.synthesize.call_args.args == ("Halo, Kepin-sensei! Ini jawabannya.",))
    check("T10 TTS tidak pernah dipanggil selama chunk masih datang", all(n == 0 for _, n in order) and len(order) == 3)
    check("T10 audio-ready/playback untuk balasan utuh (1x)", vm._player.play.call_count == 1)

    # Stream putus di tengah (GUI)
    win._chat_area.clear_messages(); flush_deletes(); vm.set_speech_enabled(False)
    def broken(user_input):
        yield "Separuh jalan"; time.sleep(0.1); raise CompanionError("stall")
    ok = send("putus", broken)
    texts = [b.findChild(QLabel, "bubbleLabel").text() for b in bubbles()]
    check("T09 [GUI] stream putus: input aktif lagi, teks parsial bertanda, bubble error muncul, tanpa crash",
          ok and win._input_box.isEnabled() and len(texts) == 2 and texts[0].startswith("Separuh jalan") and "[balasan terputus]" in texts[0] and "Error: stall" in texts[1])
    win._chat_area.clear_messages(); flush_deletes()
    def broken0(user_input):
        raise RateLimitError("429"); yield
    ok = send("putus0", broken0)
    texts = [b.findChild(QLabel, "bubbleLabel").text() for b in bubbles()]
    check("T09 [GUI] error sebelum token pertama: placeholder dibuang, hanya bubble error", ok and len(texts) == 1 and "lelah" in texts[0] and win._input_box.isEnabled())
    win._chat_area.clear_messages(); flush_deletes()
    def weird(user_input):
        raise RuntimeError("bug"); yield
    ok = send("aneh", weird)
    check("T09 [GUI] exception tak terduga di worker tidak mengunci input", ok and win._input_box.isEnabled() and len(bubbles()) == 1)

    # T11 gating + toggle (GUI)
    check("T11 default tombol inisiatif nyala & tooltip", win._initiative_enabled is True and win._initiative_button.text() == "💬")
    speech_before = vm.speech_enabled
    win._handle_initiative_toggle(); app.processEvents()
    check("T11 klik mematikan: state, ikon, tersimpan (False), suara TIDAK berubah",
          win._initiative_enabled is False and win._initiative_button.text() == "🔕" and save_init.call_args.args == (False,) and vm.speech_enabled is speech_before)
    with mock.patch.object(W, "AutonomousWorker") as AW:
        win._input_box.setEnabled(True)
        win._handle_autonomous_check()
        check("T11 inisiatif mati: siklus cek dilewati (tanpa AutonomousWorker/Initiative)", not AW.called)
        win._handle_initiative_toggle(); app.processEvents()
        win._handle_autonomous_check()
        check("T11 dinyalakan lagi: siklus cek berjalan normal & tersimpan (True)", AW.called and win._initiative_button.text() == "💬" and save_init.call_args.args == (True,))
    from ui.settings_service import SettingsSaveError
    with mock.patch.object(win._settings_service, "save_initiative_enabled", side_effect=SettingsSaveError("x")):
        win._handle_initiative_toggle()
    check("T11 gagal simpan .env: tetap berlaku di sesi, tidak crash", win._initiative_enabled is False)
    win.close()

# ---------------- report
failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips:
    print("⏭️  SKIP", n, "-", why)
print(f"Total: {len(results)} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)