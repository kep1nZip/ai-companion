"""v4.1 — Cross-Session Continuity & Episode Memory. Tes OFFLINE.

Semua DB yang ditulis = DB sementara. database/memory.db asli hanya DIBACA
(salinan ke temp / mode read-only) dan hash-nya dicek tidak berubah selama tes ini.
Tidak ada network; tidak ada LLM. [APP-CONTROLLED] saja; kontinuitas yang
benar-benar "terasa" oleh Arona (LLM) + kecepatan tutup di Windows = manual.
"""
import hashlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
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

import ai.companion as comp_mod
from ai.companion import Companion, CompanionError, RateLimitError
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.episode_memory import (
    EpisodeContext, build_fallback_episode, parse_episode_response, summarize_session,
)
from ai.providers.base import LanguageModelProvider, ProviderError
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from database.memory_manager import MemoryManager
from config import constants as K

# Hermetik: config/settings.py memakai load_dotenv(override=True), jadi .env mesin (mis. Teacher
# sedang mencoba ARONA_CROSS_SESSION_ENABLED=false) tidak boleh memengaruhi tes. Fitur dipatok
# NYALA untuk seluruh tes; perilaku saklar dites eksplisit (T06 + T13 + tes khusus di bawah).
comp_mod.CROSS_SESSION_ENABLED = True
Companion._cross_session_enabled = True

# Hermetik: config/settings.py memakai load_dotenv(override=True), jadi .env mesin (mis. Teacher
# baru mencoba ARONA_CROSS_SESSION_ENABLED=false) akan mematikan fitur yang justru sedang diuji.
# Di proses tes, fitur dipaksa NYALA; kasus "mati" diuji eksplisit (T06/T13), bukan lewat .env.
comp_mod.CROSS_SESSION_ENABLED = True
Companion._cross_session_enabled = True

ROOT = Path(__file__).resolve().parent
REAL_DB = ROOT / "database" / "memory.db"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
REAL_HASH_BEFORE = sha(REAL_DB)

results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))

# ------------------------------------------------------------ harness
class FakeProvider(LanguageModelProvider):
    def __init__(self, reply="ok", summary_reply=None, delay=0.0, error=None):
        self.reply, self.summary_reply, self.delay, self.error = reply, summary_reply, delay, error
        self.seen, self.summary_prompts = [], []
    def _is_summary(self, contents):
        return "TUGAS BARU" in (contents[0].parts[0].text or "")
    def generate(self, contents):
        if self._is_summary(contents):
            self.summary_prompts.append(contents[0].parts[0].text)
            if self.delay: time.sleep(self.delay)
            if self.error: raise self.error
            return self.summary_reply
        self.seen.append(contents); return self.reply

def make_companion(db, chat_provider=None, memory_provider=None):
    c = Companion.__new__(Companion)
    c._conversation = Conversation(); c._memory_manager = MemoryManager(db_path=db)
    c._recall_decision_history = []; c._memory_decision_history = []; c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder(); c._performance = None; c._last_recall_scores = {}
    c._last_temporal_signals = None; c._last_response_calibration = None
    c._last_conversation_feedback = None; c._last_memory_context_text = ""
    c._gemini = chat_provider or FakeProvider(); c._ai_provider_name = "local"
    c._vision = None; c._routine = None; c._initiative = None
    c._memory_provider = memory_provider
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    return c

def talk(c, n_exchanges, topic="parser JSON LeadEstate"):
    for i in range(n_exchanges):
        c._conversation.add_user_message(f"Kita lanjut kerjakan {topic} bagian {i}")
        c._conversation.add_assistant_message(f"Baik, kita bahas {topic} bagian {i}")

def episodes(db): return MemoryManager(db_path=db).get_recent_session_episodes(limit=100, ttl_days=10_000)
def ep_count(db): return MemoryManager(db_path=db).count_session_episodes()
def join_bg(c):
    for t in list(getattr(c, "_episode_threads", [])): t.join(5)
norm = lambda cs: re.sub(r"pukul \d\d:\d\d", "pukul HH:MM", json.dumps([(x.role, [p.text for p in x.parts]) for x in cs], ensure_ascii=False))
GOOD = json.dumps({"summary": "Teacher merapikan modul API auth LeadEstate dan besok mau tes token expiry.", "topics": ["API auth", "token expiry"]})

with tempfile.TemporaryDirectory() as tmp:
    P = lambda n: os.path.join(tmp, n)

    # ---------------- T01 persistence schema & isolation
    base = P("t01.db")
    if REAL_DB.exists():
        shutil.copy(REAL_DB, base)
        # Simulasi DB lama (v3.x/v4.0): DB asli Teacher yang sudah dipakai v4.1 sudah punya
        # session_episodes; pada SALINAN, tabel itu dibuang dulu agar migrasi aditif teruji.
        _c = sqlite3.connect(base); _c.execute("DROP TABLE IF EXISTS session_episodes"); _c.commit(); _c.close()
        con = sqlite3.connect(base); before_rows = con.execute("select * from memories order by id").fetchall()
        before_cols = [r[1] for r in con.execute("pragma table_info(memories)")]; before_ddl = con.execute("select sql from sqlite_master where name='memories'").fetchone()[0]; con.close()
        had_table = False
    else:
        MemoryManager(db_path=base).save_memory("identity", "Teacher dipanggil Kepin-sensei"); had_table = False
        con = sqlite3.connect(base); before_rows = con.execute("select * from memories order by id").fetchall()
        before_cols = [r[1] for r in con.execute("pragma table_info(memories)")]; before_ddl = con.execute("select sql from sqlite_master where name='memories'").fetchone()[0]; con.close()
        skip("T01 memakai salinan DB asli", "database/memory.db tidak ada; dipakai DB sintetis")
    con = sqlite3.connect(base); had_table = bool(con.execute("select 1 from sqlite_master where name='session_episodes'").fetchone()); con.close()
    mm = MemoryManager(db_path=base); mm = MemoryManager(db_path=base)  # init 2x = idempoten
    con = sqlite3.connect(base)
    after_rows = con.execute("select * from memories order by id").fetchall()
    after_cols = [r[1] for r in con.execute("pragma table_info(memories)")]
    after_ddl = con.execute("select sql from sqlite_master where name='memories'").fetchone()[0]
    ep_cols = [r[1] for r in con.execute("pragma table_info(session_episodes)")]; con.close()
    check("T01 tabel session_episodes belum ada sebelum init (DB lama) lalu dibuat aditif", had_table is False and ep_cols == ["id", "summary", "topics", "turn_count", "created_at"])
    check("T01 baris `memories` identik 100% (isi, id, status) setelah init 2x", after_rows == before_rows and len(after_rows) > 0)
    check("T01 DDL & kolom `memories` tidak berubah", after_cols == before_cols and after_ddl == before_ddl)
    n_mem = len(mm.load_memories(limit=10_000, include_superseded=True))
    for i in range(3): mm.save_session_episode(f"episode rahasia unik {i}", ["x"], 6)
    check("T01 episode tidak muncul di load_memories/search_memory/jumlah memory",
          len(mm.load_memories(limit=10_000, include_superseded=True)) == n_mem and not mm.search_memory("rahasia unik", limit=50)
          and all("rahasia unik" not in m.content for m in mm.load_memories(limit=10_000, include_superseded=True)))
    con = sqlite3.connect(base); same = con.execute("select * from memories order by id").fetchall() == before_rows; con.close()
    check("T01 menyimpan episode tidak menyentuh baris `memories`", same)
    with mock.patch("database.memory_manager.CROSS_SESSION_EPISODE_RETENTION_MAX_ROWS", 2):
        for i in range(5): mm.save_session_episode(f"e{i}", [], 4)
        retained = mm.count_session_episodes(); mem_ok = len(mm.load_memories(limit=10_000, include_superseded=True)) == n_mem
    check("T01 pemangkasan retensi hanya memangkas session_episodes (memories utuh)", retained == 2 and mem_ok)

    # ---------------- T02 min threshold
    for n_msgs, expect in ((0, 0), (2, 0), (3, 0), (4, 1)):
        c = make_companion(P(f"t02_{n_msgs}.db"), memory_provider=None)
        for i in range(n_msgs):
            (c._conversation.add_user_message if i % 2 == 0 else c._conversation.add_assistant_message)(f"pesan {i} tentang parser")
        r = c.finalize_session()
        check(f"T02 {n_msgs} pesan -> {'episode' if expect else 'tidak ada episode'}", ep_count(P(f"t02_{n_msgs}.db")) == expect and (r is not None) == bool(expect))
    c = make_companion(P("t02_noUser.db"))
    for i in range(4): c._conversation.add_assistant_message(f"monolog arona {i}")
    check("T02 segmen tanpa pesan Teacher tidak membuat episode", c.finalize_session() is None and ep_count(P("t02_noUser.db")) == 0)

    # ---------------- T03 LLM summarization
    prov = FakeProvider(summary_reply=GOOD); c = make_companion(P("t03.db"), memory_provider=prov)
    talk(c, 3, "modul API auth LeadEstate")
    ep = c.finalize_session()
    check("T03 ringkasan LLM valid disimpan (summary, topics, turn_count=6, created_at UTC)",
          ep is not None and "API auth" in ep.summary and ep.topics == ("API auth", "token expiry") and ep.turn_count == 6
          and datetime.fromisoformat(ep.created_at).tzinfo is not None)
    check("T03 prompt ke provider memuat transkrip & menyatakan BUKAN ekstraksi fakta", "modul API auth LeadEstate bagian 2" in prov.summary_prompts[0] and "BUKAN ekstraksi fakta" in prov.summary_prompts[0])
    check("T03 tepat 1 panggilan LLM untuk finalisasi", len(prov.summary_prompts) == 1)
    check("T03 pagar ```json ditoleransi", parse_episode_response("```json\n" + GOOD + "\n```") is not None)
    for bad in ('[{"action":"save","content":"x"}]', "bukan json", '{"summary": ""}', '{"summary": 5}', "", "{rusak"):
        check(f"T03 balasan tak valid ditolak ({bad[:14]!r})", parse_episode_response(bad) is None)
    long_sum = parse_episode_response(json.dumps({"summary": "kata " * 400, "topics": ["a"] * 20}))
    check("T03 summary dibatasi CROSS_SESSION_EPISODE_MAX_CHARS & topik dibatasi", len(long_sum[0]) <= K.CROSS_SESSION_EPISODE_MAX_CHARS and len(long_sum[1]) <= K.CROSS_SESSION_MAX_TOPICS)
    c2 = make_companion(P("t03b.db"), memory_provider=FakeProvider(summary_reply='[{"x":1}]')); talk(c2, 2)
    e2 = c2.finalize_session()
    check("T03 balasan LLM tak valid -> fallback deterministik tersimpan", e2 is not None and "ringkasan otomatis" in e2.summary)

    # ---------------- T04 offline / timeout fallback
    for label, mp in (("provider None", None), ("ProviderError", FakeProvider(error=ProviderError("offline"))),
                      ("ConnectionError", FakeProvider(error=ConnectionError("refused")))):
        db = P(f"t04_{label.replace(' ', '')}.db"); c = make_companion(db, memory_provider=mp); talk(c, 2, "migrasi FastAPI")
        t0 = time.monotonic(); ep = c.finalize_session(); dt = time.monotonic() - t0
        check(f"T04 {label}: selesai cepat (<1s) & fallback valid tersimpan", dt < 1.0 and ep is not None and "ringkasan otomatis" in ep.summary and ep.turn_count == 4)
    with mock.patch.object(comp_mod, "CROSS_SESSION_SUMMARY_TIMEOUT_SECONDS", 0.4):
        slow = FakeProvider(summary_reply=GOOD, delay=4.0); c = make_companion(P("t04_slow.db"), memory_provider=slow); talk(c, 2)
        t0 = time.monotonic(); ep = c.finalize_session(); dt = time.monotonic() - t0
    check("T04 LLM lambat: dipotong di batas timeout (bukan menunggu 4s) lalu fallback", 0.35 <= dt < 1.5 and ep is not None and "ringkasan otomatis" in ep.summary)
    odd_inputs = [[("user", "")] * 4, [("user", "x" * 50_000), ("model", "y" * 50_000)] * 2, [("user", "😀 日本語 \n\t"), ("model", "")] * 2]
    ok = True
    for m in odd_inputs:
        try:
            s, t = build_fallback_episode(m); ok &= len(s) <= K.CROSS_SESSION_EPISODE_MAX_CHARS and isinstance(t, list)
        except Exception: ok = False
    check("T04 fallback deterministik tidak pernah raise (kosong/sangat panjang/unicode) & <= batas karakter", ok)
    m = [("user", "Kita merapikan modul parser JSON dan parser JSON ini penting untuk LeadEstate"), ("model", "baik"), ("user", "lanjut parser JSON besok"), ("model", "siap")]
    check("T04 fallback deterministik (input sama -> output sama) & memuat topik + fokus terakhir", build_fallback_episode(m) == build_fallback_episode(m) and "parser" in build_fallback_episode(m)[0].lower() and "lanjut parser JSON besok" in build_fallback_episode(m)[0])
    check("T04 summarize_session sumber 'llm' vs 'fallback' dilaporkan benar", summarize_session(FakeProvider(summary_reply=GOOD), m, 2)[2] == "llm" and summarize_session(None, m, 2)[2] == "fallback")

    # ---------------- T05 idempotent finalization
    db = P("t05.db"); c = make_companion(db, memory_provider=None); talk(c, 3)
    c.finalize_session(); c.finalize_session(); c.finalize_session()
    check("T05 finalize 3x pada segmen sama -> 1 episode", ep_count(db) == 1)
    c.clear_history(); join_bg(c)
    check("T05 clear_history setelah finalisasi -> tidak menggandakan episode", ep_count(db) == 1 and c._conversation.get_history() == [])
    talk(c, 2, "topik kedua tentang FastAPI"); c.clear_history(); join_bg(c)
    check("T05 turn baru setelah clear membentuk episode TERPISAH (non-blocking /clear)", ep_count(db) == 2)
    check("T05 close setelah clear tanpa turn baru -> tidak ada episode ke-3", (c.finalize_session(), ep_count(db))[1] == 2)
    db = P("t05b.db"); c = make_companion(db, memory_provider=None); talk(c, 3); c.clear_history(); join_bg(c); c.finalize_session()
    check("T05 /clear lalu tutup jendela -> tepat 1 episode", ep_count(db) == 1)
    db = P("t05c.db"); c = make_companion(db, memory_provider=None); talk(c, 2); c.finalize_session()
    talk(c, 1); r = c.finalize_session()
    check("T05 sesi lanjut setelah finalisasi: segmen baru < min -> tidak ada episode baru; setelah cukup -> terbentuk", r is None and ep_count(db) == 1 and (talk(c, 1) or c.finalize_session() is not None) and ep_count(db) == 2)
    db = P("t05d.db"); c = make_companion(db, memory_provider=None); talk(c, 3)
    c.finalize_session(blocking=False); join_bg(c); c.finalize_session()
    check("T05 non-blocking lalu blocking pada segmen sama -> 1 episode", ep_count(db) == 1)
    c = make_companion(P("t05e.db"), memory_provider=FakeProvider(summary_reply=GOOD, delay=0.3)); talk(c, 2)
    t0 = time.monotonic(); c.clear_history(); dt = time.monotonic() - t0
    check("T05 /clear tidak memblokir meski LLM lambat (peringkasan di thread latar)", dt < 0.2); join_bg(c)
    check("T05 episode LLM tetap tersimpan dari thread latar", ep_count(P("t05e.db")) == 1)
    c = make_companion(P("t05f.db"), memory_provider=FakeProvider(summary_reply=GOOD, delay=0.5)); talk(c, 2); c.clear_history(); talk(c, 2, "topik B")
    c.finalize_session()  # close sambil thread /clear masih jalan
    check("T05 tutup saat finalisasi /clear masih berjalan: menunggu lalu keduanya tersimpan (2)", ep_count(P("t05f.db")) == 2)

    # ---------------- T06 retrieval bounds / TTL / order
    db = P("t06.db"); mm = MemoryManager(db_path=db); now = datetime.now(timezone.utc)
    iso = lambda **kw: (now - timedelta(**kw)).isoformat()
    for label, age in (("tua-8h", dict(days=8)), ("tua-30h", dict(days=30)), ("3h", dict(days=3)), ("2h", dict(hours=2)), ("10m", dict(minutes=10))):
        mm.save_session_episode(f"ep {label}", ["t"], 6, created_at=iso(**age))
    got = mm.get_recent_session_episodes(limit=K.CROSS_SESSION_EPISODE_LIMIT, ttl_days=K.CROSS_SESSION_EPISODE_TTL_DAYS)
    check("T06 maks LIMIT(2) episode, terbaru dulu", [e.summary for e in got] == ["ep 10m", "ep 2h"] and K.CROSS_SESSION_EPISODE_LIMIT == 2)
    wide = mm.get_recent_session_episodes(limit=10, ttl_days=K.CROSS_SESSION_EPISODE_TTL_DAYS)
    check("T06 episode > TTL(7 hari) tidak pernah ikut", [e.summary for e in wide] == ["ep 10m", "ep 2h", "ep 3h"] and K.CROSS_SESSION_EPISODE_TTL_DAYS == 7)
    check("T06 pembacaan read-only: episode kedaluwarsa tidak dihapus oleh retrieval", mm.count_session_episodes() == 5)
    check("T06 limit 0 / negatif -> kosong", mm.get_recent_session_episodes(0, 7) == [] and mm.get_recent_session_episodes(-1, 7) == [])
    con = sqlite3.connect(db); con.execute("insert into session_episodes(summary,topics,turn_count,created_at) values('rusak','not-json',4,'bukan-tanggal')")
    con.execute("insert into session_episodes(summary,topics,turn_count,created_at) values('tanpa-tz','[]',4,'2026-11-30T10:00:00')"); con.commit(); con.close()
    check("T06 baris created_at rusak / tanpa timezone dilewati tanpa error", [e.summary for e in mm.get_recent_session_episodes(10, 7)] == ["ep 10m", "ep 2h", "ep 3h"])
    c = make_companion(db); ctxs = c._load_recent_episodes(1)
    check("T06 Companion._load_recent_episodes: <=2 episode, EpisodeContext", [e.summary for e in ctxs] == ["ep 10m", "ep 2h"] and all(isinstance(e, EpisodeContext) for e in ctxs))
    check("T06 sesi sudah panjang (> batas riwayat) -> tidak ada injeksi", c._load_recent_episodes(K.CROSS_SESSION_INJECT_MAX_HISTORY_MESSAGES + 1) == [] and c._load_recent_episodes(K.CROSS_SESSION_INJECT_MAX_HISTORY_MESSAGES) != [])
    c._cross_session_enabled = False
    check("T06 ARONA_CROSS_SESSION_ENABLED=false -> tidak memuat & tidak mencatat", c._load_recent_episodes(1) == [] and (talk(c, 3) or c.finalize_session() is None))
    c2 = make_companion(db); c2._memory_manager = mock.Mock(); c2._memory_manager.get_recent_session_episodes.side_effect = sqlite3.OperationalError("locked")
    check("T06 DB error saat memuat episode -> [] (chat tetap jalan)", c2._load_recent_episodes(1) == [])

    # ---------------- T07 empty-section omission & measure_sections truthfulness
    cb = ContextBuilder(); bs = DEFAULT_BEHAVIOR_STATE
    sizes0 = cb.measure_sections(bs)
    check("T07 tanpa episode: measure_sections['episode']==0 & key tetap ada", sizes0["episode"] == 0 and "episode" in sizes0)
    a = re.sub(r"pukul \d\d:\d\d", "", cb.build(bs)); b = re.sub(r"pukul \d\d:\d\d", "", cb.build(bs, episode_context=[])); d = re.sub(r"pukul \d\d:\d\d", "", cb.build(bs, episode_context=None))
    check("T07 episode None/[] -> output build() byte-identik dengan sebelum v4.1 & tanpa section", a == b == d and "Previous Session Continuity" not in a)
    ecs = [EpisodeContext("Teacher merapikan modul API auth.", ("API auth",), 6, (now - timedelta(hours=2)).isoformat()),
           EpisodeContext("Diskusi parser JSON.", (), 4, (now - timedelta(days=3)).isoformat())]
    built = cb.build(bs, episode_context=ecs); sz = cb.measure_sections(bs, episode_context=ecs)
    check("T07 dengan episode: section berlabel + usia relatif + topik ada di build()", "Previous Session Continuity" in built and "~2 jam lalu" in built and "~3 hari lalu" in built and "Topik: API auth." in built)
    check("T07 measure_sections['episode'] == panjang formatter asli (>0)", sz["episode"] == len(cb._format_episodes(ecs)) > 0)
    nz = [v for v in sz.values() if v]
    check("T07 TRUTHFUL: sum(measure_sections) + pemisah == len(build()) persis", sum(sz.values()) + 2 * (len(nz) - 1) == len(cb.build(bs, episode_context=ecs)))
    check("T07 panjang ringkasan dibatasi ulang saat render (baris lama panjang)", len(cb._format_episodes([EpisodeContext("x" * 5000, (), 4, now.isoformat())])) < K.CROSS_SESSION_EPISODE_MAX_CHARS + 400)
    check("T07 created_at tak valid -> tetap render tanpa usia (tidak raise)", "(4 pesan)" in cb._format_episodes([EpisodeContext("ok", (), 4, "ngawur")]))
    ndb = P("t07.db"); c = make_companion(ndb); c._conversation.add_user_message("halo"); cs = c._build_contents("halo", bs)
    check("T07 [Companion] tanpa episode: tidak ada section di contents & cache kosong", "Previous Session Continuity" not in cs[0].parts[0].text and c._last_episode_context == [])
    MemoryManager(db_path=ndb).save_session_episode("Teacher menyiapkan tes token expiry LeadEstate.", ["token expiry"], 6)
    c = make_companion(ndb); c._conversation.add_user_message("halo"); cs = c._build_contents("halo", bs)
    check("T07 [Companion] dengan episode: section ada di ephemeral context & cache terisi", "token expiry LeadEstate" in cs[0].parts[0].text and len(c._last_episode_context) == 1)
    cdbg = c._context_builder.measure_sections(bs, episode_context=c._last_episode_context)
    check("T07 [Companion] ukuran yang dilaporkan dari cache turn terakhir == ukuran section sungguhan", cdbg["episode"] == len(c._context_builder._format_episodes(c._last_episode_context)) > 0)
    src_snap = inspect.getsource(Companion.get_context_debug_snapshot)
    check("T07 Debug snapshot Companion meneruskan episode_context ke measure_sections", "episode_context=self._last_episode_context" in src_snap)

    # ---------------- seed bersama untuk T08-T11
    sdb = P("seed.db"); sm = MemoryManager(db_path=sdb)
    sm.save_memory("identity", "User ingin dipanggil dengan sebutan Kepin-Sensei, bukan Teacher.")
    sm.save_memory("project", "Teacher mengerjakan parser JSON untuk LeadEstate")
    sm.save_session_episode("Teacher sedang debug Flask auth di LeadEstate; token expiry belum dites.", ["Flask auth"], 8, created_at=iso(hours=20))
    sm.save_session_episode("Merancang parser JSON LeadEstate.", ["parser JSON"], 6, created_at=iso(days=2))

    # ---------------- T08 chat vs chat_stream equivalence
    class StreamFake(FakeProvider):
        def stream(self, contents): self.seen.append(contents); yield "o"; yield "k"
    msgs = ["Halo Arona, lanjut yang terakhir yuk", "jelaskan dengan ringkas ya", "balik ke parser JSON tadi"]
    pa, pb = FakeProvider("ok"), StreamFake("ok")
    ca, cb_ = make_companion(sdb, pa), make_companion(sdb, pb)
    for m in msgs: ca.chat(m); list(cb_.chat_stream(m))
    check("T08 chat() & chat_stream() menerima contents identik (3 giliran) termasuk konteks lintas-sesi",
          [norm(x) for x in pa.seen] == [norm(x) for x in pb.seen] and "Flask auth" in pa.seen[0][0].parts[0].text)
    check("T08 injeksi hanya di sesi pendek: giliran ke-4 (riwayat 7 pesan) tanpa episode",
          (ca.chat("giliran empat"), "Previous Session Continuity" not in pa.seen[3][0].parts[0].text)[1] and "Previous Session Continuity" in pa.seen[2][0].parts[0].text)

    # ---------------- T09 provider independence
    pl, pg = FakeProvider("sama"), FakeProvider("sama")
    pl.__class__ = type("LocalLikeProvider", (FakeProvider,), {}); pg.__class__ = type("GeminiLikeProvider", (FakeProvider,), {})
    cl, cg = make_companion(sdb, pl), make_companion(sdb, pg); cg._ai_provider_name = "gemini"
    for m in msgs: cl.chat(m); cg.chat(m)
    check("T09 Local-like vs Gemini-like: contents (termasuk episode) identik", [norm(x) for x in pl.seen] == [norm(x) for x in pg.seen])
    srcs = inspect.getsource(Companion._load_recent_episodes) + inspect.getsource(Companion.finalize_session) + inspect.getsource(Companion._summarize_and_store_episode)
    check("T09 tidak ada percabangan per-provider di jalur episode Companion", not re.search(r"isinstance|LocalProvider|GeminiProvider|_ai_provider_name|== ?[\"'](local|gemini)", srcs))

    # ---------------- T10 precedence & v3.x preservation
    noep_db = P("noep.db"); shutil.copy(sdb, noep_db); MemoryManager(db_path=noep_db).clear_session_episodes()
    base_c = make_companion(noep_db); ep_c = make_companion(sdb)  # memory IDENTIK; beda hanya episode
    umsg = "Sekarang kita migrasi ke FastAPI, ringkas saja ya. Balik ke parser JSON tadi"
    for cc in (base_c, ep_c): cc._conversation.add_user_message(umsg)
    c_base, c_ep = base_c._build_contents(umsg, bs), ep_c._build_contents(umsg, bs)
    eph_with, eph_without = c_ep[0].parts[0].text, c_base[0].parts[0].text
    stripped = re.sub(r"\n\nPrevious Session Continuity\n.*?(?=\n\n[A-Z]|\Z)", "", eph_with, flags=re.S)
    check("T10 satu-satunya beda di ephemeral context = section episode (v3.x tak bergeser)", norm([types.SimpleNamespace(role="user", parts=[types.SimpleNamespace(text=stripped)])]) == norm([types.SimpleNamespace(role="user", parts=[types.SimpleNamespace(text=eph_without)])]))
    check("T10 semua Content lain (memory, riwayat, note reference/feedback) identik dgn tanpa episode", norm(c_ep[1:]) == norm(c_base[1:]) and len(c_ep) == len(c_base))
    check("T10 pesan Teacher saat ini tetap di riwayat & tidak tersentuh episode", c_ep[-1].parts[0].text != "" and umsg in json.dumps([p.text for x in c_ep for p in x.parts], ensure_ascii=False))
    check("T10 section episode dibingkai latar belakang, presedensi Teacher saat ini disebut eksplisit, di blok 'bukan pesan Teacher'",
          "Bila Teacher menyatakan hal berbeda sekarang" in eph_with and eph_with.startswith("[Ephemeral runtime context — bukan pesan Teacher]") and "bukan pesan Teacher" in eph_with.split("Previous Session Continuity")[1][:140])
    mem_text = ep_c._last_memory_context_text
    check("T10 _with_address_memory: 'Kepin-Sensei' tetap ter-pin di memory bersama episode", "Kepin-Sensei" in mem_text)
    cal_section = eph_with.split("Response Calibration", 1)[1] if "Response Calibration" in eph_with else ""
    check("T10 v3.6: section Response Calibration memuat instruksi eksplisit 'ringkas saja' bersama episode", "ringkas saja" in cal_section.lower())
    check("T10 v3.3: note reference ('balik ke ... tadi') tetap terkirim bersama episode",
          any(x.parts[0].text.startswith(("[Catatan internal", "[INSTRUKSI PENTING")) for x in c_ep) and any(x.parts[0].text.startswith(("[Catatan internal", "[INSTRUKSI PENTING")) for x in c_base))

    # ---------------- T11 autonomous flow separation
    auto_src = inspect.getsource(Companion._build_autonomous_contents) + inspect.getsource(Companion.check_autonomous_opportunity)
    check("T11 jalur autonomous tidak menyentuh episode (_load_recent_episodes/EpisodeContext/episode_context)", not re.search(r"episode|_load_recent_episodes|finalize_session", auto_src, re.I))
    check("T11 chat normal memuat episode, autonomous tidak: _build_autonomous_contents tak memanggil ContextBuilder dgn episode", "episode_context" not in auto_src)

    # ---------------- Memory GUI cleanliness (service level)
    from ui.memory_service import MemoryService
    gc = make_companion(sdb); svc = MemoryService(gc)
    listed = " ".join(m.content for m in gc.list_memories(limit=1000))
    check("Memory GUI: daftar memory atomik tidak memuat blob episode", "Flask auth" not in listed and "Merancang parser" not in listed)
    n_ep_before = ep_count(sdb); gc._memory_manager.clear_all()
    check("Memory GUI: 'clear all memories' hanya menghapus `memories` (episode dibiarkan; dicatat sebagai keterbatasan)", ep_count(sdb) == n_ep_before)

# ---------------- Saklar OFF end-to-end (skenario manual F): tidak mencatat & tidak memuat, tanpa panggilan LLM
with tempfile.TemporaryDirectory() as tmp_off:
    odb = os.path.join(tmp_off, "off.db"); MemoryManager(db_path=odb).save_session_episode("episode lama", ["x"], 6)
    offp = FakeProvider(summary_reply=GOOD); co = make_companion(odb, memory_provider=offp); co._cross_session_enabled = False
    talk(co, 3); r = co.finalize_session(); co.clear_history(); join_bg(co)
    co._conversation.add_user_message("halo"); cs_off = co._build_contents("halo", DEFAULT_BEHAVIOR_STATE)
    check("OFF: tidak mencatat episode, tidak memanggil LLM ringkasan, tidak menyuntik episode lama",
          r is None and ep_count(odb) == 1 and not offp.summary_prompts and "Previous Session Continuity" not in cs_off[0].parts[0].text)

# ---------------- T12 neutral error wording (ChatWorker)
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from ui.chat_worker import ChatWorker
def run_worker(exc):
    comp = mock.Mock(); comp.chat_stream.side_effect = exc
    w = ChatWorker(comp, "hai"); out = []; w.error_occurred.connect(lambda m, rl: out.append((m, rl))); w.run(); return out[0]
for exc, rl in ((CompanionError("koneksi putus"), False), (RateLimitError("429"), True), (RuntimeError("bug"), False)):
    msg, got_rl = run_worker(exc)
    check(f"T12 {type(exc).__name__}: pesan error netral (tanpa 'Teacher') & flag rate-limit benar", "Teacher" not in msg and got_rl is rl and (rl or str(exc) in msg))
check("T12 tidak ada literal 'Teacher' tersisa di ui/chat_worker.py", "Teacher" not in (ROOT / "ui" / "chat_worker.py").read_text(encoding="utf-8").replace("Teacher saat ini", ""))

# ---------------- GUI lifecycle
import ui.window as W
from developer.performance_debug import PerformanceTracker
from vision.vision import Vision
with tempfile.TemporaryDirectory() as tmp2:
    gdb = os.path.join(tmp2, "gui.db")
    with mock.patch.object(MemoryManager.__init__, "__defaults__", (Path(gdb),)), \
         mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
         mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
         mock.patch("ui.settings_service.SettingsService.save_speech_enabled", mock.MagicMock()):
        from ui.theme import DARK_STYLESHEET; app.setStyleSheet(DARK_STYLESHEET)
        perf = PerformanceTracker()
        vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m")
        gp = FakeProvider("balasan", summary_reply=GOOD)
        comp = Companion(vision=vision, performance_tracker=perf, provider=gp, memory_provider=gp, ai_model_name="mock", memory_model_name="mock")
        comp._schedule_memory_extraction = mock.Mock()
        win = W.MainWindow(comp, vision, perf); win.show(); app.processEvents()
        for i in range(2):
            comp.chat(f"pesan {i} tentang modul API auth"); 
        calls = []
        real_finalize = comp.finalize_session
        comp.finalize_session = lambda *a, **k: (calls.append((a, k)), real_finalize(*a, **k))[1]
        win._handle_clear_chat(); join_bg(comp); app.processEvents()
        check("GUI: menu Clear -> segmen dicatat sebagai episode (via clear_history, non-blocking) & chat area kosong", ep_count(gdb) == 1 and calls and calls[0][1] == {"blocking": False})
        for i in range(2): comp.chat(f"lanjut {i} pembahasan token expiry")
        t0 = time.monotonic(); win.close(); dt = time.monotonic() - t0
        check("GUI: closeEvent memanggil finalize_session -> episode ke-2 tersimpan sebelum keluar", ep_count(gdb) == 2 and any(c[1] == {} for c in calls[1:]))
        check("GUI: tutup jendela dengan provider online cepat", dt < 3.0)
    with mock.patch.object(MemoryManager.__init__, "__defaults__", (Path(os.path.join(tmp2, "gui2.db")),)), \
         mock.patch.object(W, "AvatarWorker", mock.MagicMock()), mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()):
        off = FakeProvider("balasan", error=ConnectionError("LM Studio mati"))
        comp2 = Companion(vision=vision, performance_tracker=perf, provider=off, memory_provider=off, ai_model_name="mock", memory_model_name="mock")
        comp2._schedule_memory_extraction = mock.Mock()
        win2 = W.MainWindow(comp2, vision, perf)
        for i in range(2): comp2.chat(f"pesan {i} soal parser")
        t0 = time.monotonic(); win2.close(); dt = time.monotonic() - t0
        eps = episodes(os.path.join(tmp2, "gui2.db"))
        check("GUI: LLM offline -> tutup jendela cepat (<3s) & episode fallback tersimpan", dt < 3.0 and len(eps) == 1 and "ringkasan otomatis" in eps[0].summary)
    with mock.patch.object(MemoryManager.__init__, "__defaults__", (Path(os.path.join(tmp2, "gui3.db")),)), \
         mock.patch.object(W, "AvatarWorker", mock.MagicMock()), mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()):
        comp3 = Companion(vision=vision, performance_tracker=perf, provider=FakeProvider("x"), memory_provider=FakeProvider("x"), ai_model_name="m", memory_model_name="m")
        win3 = W.MainWindow(comp3, vision, perf)
        comp3.finalize_session = mock.Mock(side_effect=RuntimeError("disk penuh")); shut = mock.Mock(); comp3.shutdown = shut
        win3.close()
        check("GUI: finalize_session melempar error -> cleanup tetap lanjut (shutdown tetap dipanggil)", shut.called)

# ---------------- T13 invariants
from config import settings as S
check("T13 CONVERSATION_HISTORY_MAX_MESSAGES tetap None", S.CONVERSATION_HISTORY_MAX_MESSAGES is None)
check("T13 VERSION = 4.1.0", K.VERSION == "4.1.0")
check("T13 batas spec: LIMIT=2, TTL=7, MIN=4, MAX_CHARS=600, TIMEOUT=8.0",
      (K.CROSS_SESSION_EPISODE_LIMIT, K.CROSS_SESSION_EPISODE_TTL_DAYS, K.CROSS_SESSION_MIN_MESSAGES, K.CROSS_SESSION_EPISODE_MAX_CHARS, K.CROSS_SESSION_SUMMARY_TIMEOUT_SECONDS) == (2, 7, 4, 600, 8.0))
def env_run(extra):
    env = {k: v for k, v in os.environ.items() if k != "ARONA_CROSS_SESSION_ENABLED"}; env.update(extra); env["GEMINI_API_KEY"] = "x"
    return subprocess.run([sys.executable, "-c", "import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config.settings as s; print(s.CROSS_SESSION_ENABLED)"], cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()
check("T13 ARONA_CROSS_SESSION_ENABLED: default True; false/0/off -> False", env_run({}) == "True" and all(env_run({"ARONA_CROSS_SESSION_ENABLED": v}) == "False" for v in ("false", "0", "off")))
check("T13 tidak ada pemanggilan LLM episode di jalur chat/chat_stream", not re.search(r"summarize_session|finalize_session|_summarize_and_store", inspect.getsource(Companion.chat) + inspect.getsource(Companion.chat_stream) + inspect.getsource(Companion._prepare_turn) + inspect.getsource(Companion._finalize_turn)))
check("T13 database/memory.db asli: hash tidak berubah selama tes ini", sha(REAL_DB) == REAL_HASH_BEFORE)

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️  SKIP", n, "-", why)
print(f"Total: {len(results)} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)