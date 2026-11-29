"""Regresi: cara memanggil Teacher (nama/panggilan di memory) tidak boleh hilang
dan tidak boleh dikalahkan aturan statis "Always call the user Teacher".

Harness sama dengan test_v3_10_evidence_consistency.py (Companion.__new__, DB sementara).
"""
import inspect
import os
import tempfile

os.environ.setdefault("GEMINI_API_KEY", "x")
from ai.companion import Companion
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from config.constants import EPHEMERAL_CONTEXT_MEMORY_LIMIT
from database.memory_manager import MemoryManager

results = []
def check(name, ok): results.append((name, bool(ok)))

def make(db):
    c = Companion.__new__(Companion)
    c._conversation = Conversation(); c._memory_manager = MemoryManager(db_path=db)
    c._recall_decision_history = []; c._memory_decision_history = []; c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder(); c._performance = None; c._last_recall_scores = {}
    c._last_temporal_signals = None; c._last_response_calibration = None
    c._last_conversation_feedback = None; c._last_memory_context_text = ""
    return c

def memory_text(c, msg):
    c._conversation.add_user_message(msg)
    c._build_contents(msg, DEFAULT_BEHAVIOR_STATE)
    return c._last_memory_context_text

with tempfile.TemporaryDirectory() as tmp:
    def fresh(n): return make(os.path.join(tmp, n + ".db"))

    # Skenario nyata dari database Teacher: banyak memory lain, 2 permintaan panggilan.
    c = fresh("a"); mm = c._memory_manager
    mm.save_memory("identity", "Teacher ingin dipanggil dengan sebutan Sensei.")
    for i in range(14):
        mm.save_memory("relationship", f"Teacher menyayangi Arona versi {i}")
    newest = mm.save_memory("identity", "User ingin dipanggil dengan sebutan Kepin-Sensei, bukan Teacher.")
    for i in range(6):
        mm.save_memory("project", f"Teacher mengerjakan LeadEstate modul {i}")

    for msg in ("halo", "bantu aku debug LeadEstate", "halo arona"):
        t = memory_text(fresh_c := make(os.path.join(tmp, f"a.db")), msg)
        check(f"'{msg}': memory panggilan terbaru ikut terkirim", "Kepin-Sensei" in t)
        check(f"'{msg}': tidak melebihi budget {EPHEMERAL_CONTEXT_MEMORY_LIMIT}", t.count("\n- (") <= EPHEMERAL_CONTEXT_MEMORY_LIMIT)
    t = memory_text(make(os.path.join(tmp, "a.db")), "halo")
    first_item = t.split("\n- ")[1]
    check("yang terbaru (Kepin-Sensei) ada paling atas, bukan 'Sensei' lama", "Kepin-Sensei" in first_item)

    # Tidak ada memory panggilan -> perilaku lama persis (tidak ada yang ditambah).
    c = fresh("b"); c._memory_manager.save_memory("project", "Teacher ngerjain LeadEstate")
    items = c._memory_manager.load_memories(limit=10)
    check("tanpa memory panggilan: daftar tidak berubah", c._with_address_memory(items) == items)

    # Nama saja (tanpa permintaan dipanggil) tidak ter-pin.
    c = fresh("c"); c._memory_manager.save_memory("identity", "Nama Teacher adalah Kepin")
    check("memory nama tanpa kata panggilan tidak ter-pin", c._with_address_memory([]) == [])

    # Marker internal & memory superseded diabaikan.
    c = fresh("d"); mm = c._memory_manager
    mm.save_memory("identity", "__ARONA_INTERNAL_STATE__:dipanggil")
    old = mm.save_memory("identity", "Teacher ingin dipanggil Sensei")
    mm.supersede_memory(old.id, "identity", "Teacher ingin dipanggil Kepin-sensei")
    pinned = c._with_address_memory([])
    check("marker __ARONA_ diabaikan; superseded tidak dipakai", len(pinned) == 1 and "Kepin-sensei" in pinned[0].content)

    # Tidak duplikat bila sudah ada di hasil retrieval.
    c = fresh("e"); m = c._memory_manager.save_memory("identity", "Teacher ingin dipanggil Kepin-sensei")
    out = c._with_address_memory([m])
    check("tidak duplikat bila sudah ada di retrieval", len(out) == 1)

    # Retrieval murni TIDAK dimodifikasi (logika ambiguity tetap memakai hasil asli).
    check("_select_relevant_memories tidak memanggil pin", "_with_address_memory" not in inspect.getsource(Companion._select_relevant_memories))
    # Kedua jalur (chat + autonomous) memakai pin.
    check("jalur chat memakai pin", "_with_address_memory(memories)" in inspect.getsource(Companion._build_contents))
    check("jalur autonomous memakai pin", "_with_address_memory(memories)" in inspect.getsource(Companion._build_autonomous_contents))

# Prompt: tidak lagi memaksa "Always call ... Teacher"; ada aturan presedensi.
prompt = open(os.path.join(os.path.dirname(__file__), "prompts", "identity.txt"), encoding="utf-8").read()
check("prompt tidak lagi 'Always call the user \"Teacher\"'", 'Always call the user "Teacher"' not in prompt)
check("prompt: default Teacher + panggilan yang diminta menang", 'by default' in prompt and 'most recent one wins' in prompt)

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
print(f"Total: {len(results)} | Failed: {failed}")
raise SystemExit(1 if failed else 0)