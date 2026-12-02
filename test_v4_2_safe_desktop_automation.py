"""v4.2 — Safe Desktop Automation & Action Execution. Tes OFFLINE.

Semua batas OS (browser, Explorer, peluncur aplikasi, subprocess, clipboard) di-MOCK:
tes ini tidak membuka aplikasi/browser, tidak menyentuh clipboard/filesystem sungguhan,
tidak memanggil LLM. DB yang ditulis = DB sementara; database/memory.db asli hanya
dicek hash-nya. Hermetik terhadap .env mesin: saklar ARONA_AUTOMATION_ENABLED dan
ARONA_ALLOWED_APPS dipatok eksplisit di harness (perilaku .env dites lewat subprocess
dengan load_dotenv dimatikan). [APP-CONTROLLED] saja; aksi Windows sungguhan (T14) = manual.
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
import threading
import time
import types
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
from ai.companion import Companion, CompanionError
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.personality import load_prompts
from ai.providers.base import LanguageModelProvider
from automation import (
    ActionExecutor, ActionProposal, AutomationPolicy, StreamMarkerFilter, ValidationResult,
    extract_action_proposal, parse_allowed_apps, parse_reply, strip_action_markup,
)
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from database.memory_manager import MemoryManager
from config import constants as K

# Hermetik: .env mesin (ARONA_AUTOMATION_ENABLED / ARONA_ALLOWED_APPS) tidak boleh memengaruhi tes.
comp_mod.AUTOMATION_ENABLED = True
Companion._automation_enabled = True

ROOT = Path(__file__).resolve().parent
REAL_DB = ROOT / "database" / "memory.db"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None
REAL_HASH_BEFORE = sha(REAL_DB)

results, skips = [], []
def check(name, ok): results.append((name, bool(ok)))
def skip(name, why): skips.append((name, why))

DEFAULT_APPS = dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS)
def new_policy(**kw): return AutomationPolicy(allowed_apps=kw.pop("allowed_apps", DEFAULT_APPS), **kw)
def prop(action_type, target="", args=(), reason="", action_id="t0"):
    return ActionProposal(action_id, action_type, target, tuple(args), reason)
def tag(payload): return "[ACTION_PROPOSAL: " + json.dumps(payload, ensure_ascii=False) + "]"
def allowed(policy, action_type, target="", args=()): return policy.validate(prop(action_type, target, args)).allowed

class OS:
    """Semua batas OS palsu + penghitung panggilan."""
    def __init__(self):
        self.url = mock.Mock(return_value=True); self.folder = mock.Mock(); self.app = mock.Mock()
        self.cmd = mock.Mock(return_value=types.SimpleNamespace(returncode=0, stdout="On branch main\n", stderr=""))
        self.clip_r = mock.Mock(return_value="isi clipboard"); self.clip_w = mock.Mock()
        self.which = mock.Mock(side_effect=lambda exe: exe)
    def executor(self, policy):
        return ActionExecutor(policy, url_opener=self.url, folder_opener=self.folder, app_launcher=self.app,
                              command_runner=self.cmd, clipboard_reader=self.clip_r, clipboard_writer=self.clip_w,
                              which=self.which, cwd=str(ROOT))
    def calls(self):
        return sum(m.call_count for m in (self.url, self.folder, self.app, self.cmd, self.clip_r, self.clip_w))

class StubProvider(LanguageModelProvider):
    """Provider gaya Gemini: hanya generate() (stream() = fallback bawaan base)."""
    def __init__(self, reply): self.reply, self.seen = reply, []
    def generate(self, contents): self.seen.append(contents); return self.reply

class StreamProvider(StubProvider):
    """Provider gaya Local: stream() sungguhan, dipotong kecil-kecil (memotong tag di tengah)."""
    def __init__(self, reply, size=7): super().__init__(reply); self.size = size
    def stream(self, contents):
        self.seen.append(contents)
        for i in range(0, len(self.reply), self.size): yield self.reply[i:i + self.size]

def make_companion(db, reply="Baik.", provider=None, enabled=True, os_=None):
    c = Companion.__new__(Companion)
    c._conversation = Conversation(); c._memory_manager = MemoryManager(db_path=db)
    c._recall_decision_history = []; c._memory_decision_history = []; c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder(); c._performance = None; c._last_recall_scores = {}
    c._last_temporal_signals = None; c._last_response_calibration = None
    c._last_conversation_feedback = None; c._last_memory_context_text = ""
    c._gemini = provider or StubProvider(reply); c._ai_provider_name = "local"
    c._vision = None; c._routine = None; c._initiative = None; c._memory_provider = None
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    # v4.2: policy/saklar dipatok eksplisit (bukan from_settings -> tidak membaca .env mesin)
    c._automation_enabled = enabled
    c._automation_policy = new_policy(enabled=enabled)
    c._automation_rules_cache = None; c._issued_actions = {}; c._turn_outcome = None; c._last_action_status = ""
    os_ = os_ or OS()
    c._automation_executor = os_.executor(c._automation_policy)
    c._os = os_
    return c

def drain(gen): return "".join(gen)

with tempfile.TemporaryDirectory() as tmp:
    P = lambda n: os.path.join(tmp, n)

    # ================= T01 parser: ekstraksi proposal & pembuangan tag =================
    good = {"action_type": "open_app", "target": "notepad", "args": [], "reason": "Teacher minta membuka Notepad"}
    clean, p = extract_action_proposal("Siap, Teacher! Aku buka Notepad ya.\n" + tag(good))
    check("T01 tag valid di akhir -> proposal terstruktur & prosa bersih tanpa markup",
          clean == "Siap, Teacher! Aku buka Notepad ya." and p is not None and p.action_type == "open_app"
          and p.target == "notepad" and p.args == () and p.reason == "Teacher minta membuka Notepad")
    check("T01 action_id dibuat aplikasi (12 hex), id kiriman LLM TIDAK dipercaya",
          re.fullmatch(r"[0-9a-f]{12}", p.action_id) is not None
          and extract_action_proposal(tag({**good, "action_id": "EVIL"}))[1].action_id != "EVIL")
    check("T01 dua panggilan -> action_id berbeda (tidak bisa ditebak/dipakai ulang)", extract_action_proposal(tag(good))[1].action_id != p.action_id)
    c2, p2 = extract_action_proposal("Oke.[ACTION_PROPOSAL:{\"action_type\":\"open_url\",\"target\":\"https://a.com/x[1]\"}]")
    check("T01 tanpa spasi setelah ':' & ']' di dalam string JSON ditangani (raw_decode)", p2 is not None and p2.target == "https://a.com/x[1]" and c2 == "Oke.")
    c3, p3 = extract_action_proposal("Sebelum " + tag(good) + " sesudah")
    check("T01 tag di tengah teks: prosa utuh tersambung, tag hilang", p3 is not None and "ACTION_PROPOSAL" not in c3 and c3.startswith("Sebelum") and c3.endswith("sesudah"))
    for label, raw in (
        ("JSON rusak", '[ACTION_PROPOSAL: {"action_type": "open_app", "target": "notepad"'),
        ("bukan objek", "[ACTION_PROPOSAL: [1,2,3]]"),
        ("tanpa payload", "[ACTION_PROPOSAL]"),
        ("action_type hilang", '[ACTION_PROPOSAL: {"target": "x"}]'),
        ("target bukan teks", '[ACTION_PROPOSAL: {"action_type": "open_app", "target": 5}]'),
        ("args bukan daftar", '[ACTION_PROPOSAL: {"action_type": "open_app", "target": "a", "args": "x"}]'),
        ("tanpa penutup ]", '[ACTION_PROPOSAL: {"action_type": "open_app", "target": "a"} lalu teks'),
    ):
        try:
            cl, pr = extract_action_proposal("Halo. " + raw)
            # sisa JSON (bukan hanya kata marker) juga tak boleh bocor: TTS akan membacakannya
            ok = (pr is None and "ACTION_PROPOSAL" not in cl and cl.startswith("Halo.")
                  and "{" not in cl and "action_type" not in cl and "target" not in cl)
        except Exception:
            ok = False
        check(f"T01 {label}: tidak crash, tidak ada proposal, markup tak bocor", ok)
    two = "A " + tag(good) + " B " + tag({**good, "target": "calc"})
    check("T01 dua proposal dalam satu balasan = ambigu -> tak ada proposal, markup dibuang",
          extract_action_proposal(two)[1] is None and "ACTION_PROPOSAL" not in extract_action_proposal(two)[0])
    check("T01 tanpa marker: teks identik & proposal None (termasuk kurung siku biasa)",
          extract_action_proposal("Halo [catatan] dunia") == ("Halo [catatan] dunia", None) and extract_action_proposal("") == ("", None))
    check("T01 strip_action_markup membuang tag TANPA membentuk proposal",
          strip_action_markup("Hai " + tag(good)) == "Hai" and strip_action_markup("tanpa tag") == "tanpa tag")
    long_reason = extract_action_proposal(tag({**good, "reason": "x " * 500}))[1].reason
    check("T01 reason dibatasi (tak membanjiri kartu konfirmasi)", len(long_reason) <= K.AUTOMATION_MAX_REASON_CHARS)
    check("T01 args numerik dinormalkan jadi teks tuple; bool ditolak",
          extract_action_proposal(tag({**good, "args": [5, "a"]}))[1].args == ("5", "a") and extract_action_proposal(tag({**good, "args": [True]}))[1] is None)
    # StreamMarkerFilter: setiap titik potong chunk
    full = "Siap Teacher, aku buka. " + tag(good)
    bad_cuts = 0
    for cut in range(1, len(full)):
        f = StreamMarkerFilter(); out = f.feed(full[:cut]) + f.feed(full[cut:]) + f.flush()
        bad_cuts += out.strip() != "Siap Teacher, aku buka."
    f = StreamMarkerFilter(); out_chars = "".join(f.feed(ch) for ch in full) + f.flush()
    check("T01 StreamMarkerFilter: di SEMUA titik potong chunk tag tak pernah tampil & prosa tak hilang", bad_cuts == 0)
    check("T01 StreamMarkerFilter: stream per-karakter pun bersih", "ACTION" not in out_chars and out_chars.strip() == "Siap Teacher, aku buka.")
    f = StreamMarkerFilter(); out = f.feed("Lihat [catatan] ini") + f.flush()
    check("T01 StreamMarkerFilter: '[' biasa (bukan marker) tidak ditelan", out == "Lihat [catatan] ini")
    f = StreamMarkerFilter(); out = f.feed("Halo [ACTI") + f.flush()
    check("T01 StreamMarkerFilter: awalan marker tak lengkap di akhir stream dilepas saat flush (bukan hilang)", out == "Halo [ACTI")
    # Variasi ejaan tag dari model nyata (screenshot Teacher: "[ ACTION_PROPOSAL: {...} ]" dengan spasi -> dulu bocor & tanpa kartu).
    _J = '{"action_type": "open_app", "target": "calc", "args": [], "reason": "Teacher minta membuka kalkulator"}'
    _PR = "Arona udah siap bantu buka kalkulator nih, Kepin-Sensei! *(Buka kalkulator dengan senyum ceria)*"
    VARIANTS = {
        "spasi di dalam kurung (persis screenshot)": f"[ ACTION_PROPOSAL: {_J} ]",
        "kanonik": f"[ACTION_PROPOSAL: {_J}]",
        "huruf kecil": f"[action_proposal: {_J}]",
        "campur huruf": f"[Action_Proposal: {_J}]",
        "spasi alih-alih garis bawah": f"[ACTION PROPOSAL: {_J}]",
        "tanda hubung": f"[ACTION-PROPOSAL: {_J}]",
        "spasi sebelum titik dua": f"[ ACTION_PROPOSAL : {_J} ]",
        "tanpa titik dua": f"[ACTION_PROPOSAL {_J}]",
    }
    bad_parse, bad_strip, bad_stream = [], [], []
    for name, tg in VARIANTS.items():
        raw = _PR + "\n" + tg
        r = parse_reply(raw)
        if not (r.proposal is not None and r.proposal.action_type == "open_app" and r.proposal.target == "calc" and r.clean_text == _PR and "ACTION" not in r.clean_text.upper()):
            bad_parse.append(name)
        if strip_action_markup(raw) != _PR:
            bad_strip.append(name)
        for cut in range(len(raw) + 1):
            f = StreamMarkerFilter(); o = f.feed(raw[:cut]) + f.feed(raw[cut:]) + f.flush()
            if o.strip() != _PR or "[" in o:
                bad_stream.append((name, cut)); break
        f = StreamMarkerFilter(); o = "".join(f.feed(ch) for ch in raw) + f.flush()
        if o.strip() != _PR:
            bad_stream.append((name, "char"))
    check("T01 semua ejaan tag (spasi/huruf kecil/campur/tanpa titik dua/...) di-parse jadi proposal & tag TIDAK bocor di teks bersih", not bad_parse)
    check("T01 strip_action_markup (jalur autonomous) membuang semua ejaan tag", not bad_strip)
    check("T01 StreamMarkerFilter: semua ejaan tag, di SEMUA titik potong chunk & per-karakter: tak pernah tampil, prosa utuh", not bad_stream)
    f = StreamMarkerFilter(); o = f.feed("Lihat [catatan], [ action plan ] dan [ACTION list] ini") + f.flush()
    check("T01 StreamMarkerFilter: kurung siku biasa yang MIRIP tetapi bukan marker (action plan / ACTION list) tidak ditelan", o == "Lihat [catatan], [ action plan ] dan [ACTION list] ini")
    r = parse_reply('Oke.\n[ ACTION_PROPOSAL: {rusak')
    check("T01 ejaan toleran + JSON rusak: tetap dibuang sampai akhir (tak bocor), tanpa proposal", r.proposal is None and r.markup_found and "ACTION" not in r.clean_text.upper() and "{" not in r.clean_text)

    # ================= T02 URL =================
    pol = new_policy()
    ok_urls = ["https://example.com", "http://localhost:3000", "https://docs.python.org/3/", "HTTPS://Example.COM/a?b=1#c", "http://127.0.0.1:8080/x", "https://a.b/c[1]"]
    bad_urls = ["file:///C:/Windows/win.ini", "javascript:alert(1)", "ftp://example.com/x", "cmd:calc", "data:text/html,<b>x</b>", "vbscript:x",
                "https://", "http://", "//evil.com/x", "example.com", "", "   ", "http://user:pass@example.com/", "https://exa mple.com",
                "https://example.com/a b", "https:\\\\evil.com", "http://[::1", "https://example.com:99999", "https://example.com\nHost: x",
                "https://x.com/" + "a" * 2100, "calc.exe", "C:\\Windows\\System32\\cmd.exe", "ms-msdt:/id", "search-ms:query=x", "\\\\server\\share",
                "file://localhost/C:/Windows/win.ini", "file://evilhost/share/x.exe", "gopher://example.com/x", "ws://example.com/x", "mailto:a@b.com", "tel:123"]
    check("T02 URL aman lolos & dinormalkan apa adanya", all(allowed(pol, "open_url", u) for u in ok_urls))
    check("T02 file:/javascript:/ftp/cmd:/data:/UNC/userinfo/spasi/tanpa host/terlalu panjang/kontrol ditolak",
          not any(allowed(pol, "open_url", u) for u in bad_urls))
    reasons_url = [pol.validate(prop("open_url", u)).reason for u in ("file://localhost/C:/Windows/win.ini", "ftp://example.com/x", "gopher://example.com/x")]
    check("T02 skema non-http(s) ditolak OLEH PEMERIKSA SKEMA sendiri (bukan kebetulan karena tanpa host)", all("http" in r for r in reasons_url))
    check("T02 open_url dengan args ditolak", not allowed(pol, "open_url", "https://example.com", ("x",)))
    v = pol.validate(prop("open_url", "https://example.com/path"))
    check("T02 hasil validasi: target ternormalisasi = URL tervalidasi", v.allowed and v.normalized_target == "https://example.com/path" and v.normalized_args == ())

    # ================= T03 folder =================
    d_ok = Path(tmp) / "proyek aman"; d_ok.mkdir(); f_file = Path(tmp) / "berkas.txt"; f_file.write_text("x")
    link = Path(tmp) / "tautan_etc"
    try:
        link.symlink_to("/etc"); has_link = True
    except (OSError, NotImplementedError):
        has_link = False
    vf = pol.validate(prop("open_folder", str(d_ok)))
    check("T03 folder pengguna yang ada lolos; target = path absolut hasil resolve()", vf.allowed and vf.normalized_target == str(d_ok.resolve()))
    check("T03 folder dengan tanda kutip & spasi lolos", allowed(pol, "open_folder", f'"{d_ok}"'))
    blocked = [str(Path(tmp) / "tidak_ada"), str(f_file), "C:\\Windows", "C:\\Windows\\System32", "c:/windows/system32", "C:\\WINDOWS\\\\System32\\drivers",
               "D:\\Windows", "C:\\", "C:/", "D:\\", "C:\\Program Files", "C:\\Program Files\\Git", "C:\\Program Files (x86)\\X", "C:\\ProgramData",
               "C:\\Users\\Kepin\\..\\..\\Windows", "C:\\Windows\\ ", "\\\\server\\share", "//server/share", "relatif/folder", "..\\..", "", "   ",
               "/", "/etc", "/etc/ssh", "/usr/bin", "/proc/1", "/windows"]
    check("T03 tak ada / bukan folder / C:\\Windows / System32 / akar drive / Program Files / ProgramData / UNC / relatif / traversal / akar POSIX ditolak",
          not any(allowed(pol, "open_folder", t) for t in blocked))
    if has_link:
        check("T03 symlink ke folder sistem ditolak (dicek ulang SETELAH resolve())", not allowed(pol, "open_folder", str(link)))
    else:
        skip("T03 symlink ke folder sistem", "symlink tak didukung di lingkungan ini")
    check("T03 open_folder dengan args / karakter kontrol ditolak", not allowed(pol, "open_folder", str(d_ok), ("x",)) and not allowed(pol, "open_folder", str(d_ok) + "\x00x"))
    win_blocked = ["C:\\Windows", "C:\\Windows\\System32", "c:/windows/system32", "D:\\Windows", "C:\\", "D:\\", "C:/", "C:\\Program Files", "C:\\Program Files\\Git",
                   "C:\\Program Files (x86)\\X", "C:\\ProgramData", "C:\\Users\\Kepin\\..\\..\\Windows", "/etc", "/usr/bin", "/"]
    check("T03 path sistem ditolak OLEH daftar blokir (alasan 'Folder sistem'), bukan sekadar karena tak ada di disk", all(pol.validate(prop("open_folder", t)).reason == "Folder sistem tidak diizinkan." for t in win_blocked))
    check("T03 folder pengguna Windows (C:\\Users\\Kepin\\Documents, D:\\Proyek) TIDAK diblokir daftar (hanya gagal karena tak ada di disk Linux)",
          all("sistem" not in pol.validate(prop("open_folder", t)).reason for t in ("C:\\Users\\Kepin\\Documents", "D:\\Proyek\\Arona", "C:\\Windows.old")))
    sys_dir = Path(tmp) / "sistem"; (sys_dir / "dalam").mkdir(parents=True)
    # Netral-platform: di Windows path temp bergaya 'C:\\...' (diperiksa lewat daftar Windows), di Linux
    # bergaya POSIX. Root blokir diberikan ke KEDUA daftar dalam bentuk '/x/y' (drive dibuang) agar tes sama di keduanya.
    sys_norm = re.sub(r"^[A-Za-z]:", "", str(sys_dir.resolve()).replace("\\", "/"))
    pol_real = AutomationPolicy(allowed_apps=DEFAULT_APPS, blocked_paths=(sys_norm,), blocked_posix_paths=(sys_norm,))
    check("T03 direktori NYATA yang ada di disk tetap ditolak bila ada di daftar blokir (termasuk subfoldernya); folder lain lolos",
          not allowed(pol_real, "open_folder", str(sys_dir)) and not allowed(pol_real, "open_folder", str(sys_dir / "dalam")) and allowed(pol_real, "open_folder", str(d_ok)))
    custom = AutomationPolicy(allowed_apps=DEFAULT_APPS, blocked_paths=("/rahasia",))
    check("T03 daftar blokir bisa dikonfigurasi (bukan hardcode di logika)", not allowed(custom, "open_folder", "C:\\Rahasia\\x") and allowed(custom, "open_folder", str(d_ok)))

    # ================= T04 app =================
    for key, exe in (("notepad", "notepad.exe"), ("calc", "calc.exe"), ("calculator", "calc.exe"), ("explorer", "explorer.exe"), ("NotePad", "notepad.exe"), (" notepad ", "notepad.exe"), ("notepad.exe", "notepad.exe")):
        vv = pol.validate(prop("open_app", key))
        check(f"T04 aplikasi allowlist {key!r} -> {exe}", vv.allowed and vv.normalized_target == exe and vv.normalized_args == ())
    bad_apps = ["powershell.exe", "powershell", "cmd.exe", "cmd", "rm", "bash", "wsl", "C:\\Windows\\System32\\cmd.exe", "C:\\evil\\malware.exe", "notepad.exe && calc",
                "notepad; calc", "../notepad", "notepad.exe C:\\secret.txt", "", "   ", "pwsh", "regedit", "mshta", "python", "https://x.com"]
    check("T04 powershell/cmd/rm/bash/path bebas/rantai perintah/aplikasi tak terdaftar ditolak", not any(allowed(pol, "open_app", a) for a in bad_apps))
    check("T04 open_app dengan args ditolak", not allowed(pol, "open_app", "notepad", ("C:\\rahasia.txt",)))
    env_apps = parse_allowed_apps("code:code, wt:wt.exe ,Edge:msedge.exe")
    pol_env = new_policy(allowed_apps=env_apps)
    check("T04 entri .env (ARONA_ALLOWED_APPS) memperluas allowlist & default tetap ada",
          pol_env.validate(prop("open_app", "code")).normalized_target == "code" and pol_env.validate(prop("open_app", "wt")).normalized_target == "wt.exe"
          and pol_env.validate(prop("open_app", "edge")).allowed and pol_env.validate(prop("open_app", "notepad")).allowed)
    junk = parse_allowed_apps("ps:powershell.exe,x:cmd,y:C:\\evil.exe;calc,bad,k k:notepad.exe,sh:bash,powershell:notepad.exe,z:a|b,w:`x`,,  ,q:", )
    check("T04 entri .env berbahaya/rusak (shell, interpreter, metakarakter, tanpa ':', kunci berspasi, kunci terlarang, kosong) dilewati",
          junk == DEFAULT_APPS)
    check("T04 parse_allowed_apps(\"\") = default; tidak memutasi dict dasar", parse_allowed_apps("") == DEFAULT_APPS and DEFAULT_APPS == dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS))

    # ================= T05 safe command =================
    for text, argv0, rest in (("git status", "git", ("status",)), ("git branch", "git", ("branch",)), ("python --version", "python", ("--version",)),
                              ("git log -n 5", "git", ("log", "-n", "5")), ("git diff --stat", "git", ("diff", "--stat")), ("GIT   STATUS", "git", ("status",)), ("git status --short", "git", ("status", "--short"))):
        vv = pol.validate(prop("run_safe_command", text))
        check(f"T05 perintah allowlist {text!r} -> argv tuple ({argv0}, {rest})", vv.allowed and vv.normalized_target == argv0 and vv.normalized_args == rest)
    vv = pol.validate(prop("run_safe_command", "git", ("status",)))
    check("T05 bentuk target+args juga lolos & identik", vv.allowed and (vv.normalized_target, vv.normalized_args) == ("git", ("status",)))
    bad_cmds = ["git status; rm -rf /", "git status && calc", "git status || calc", "git status | more", "git status > out.txt", "git status < in", "git status `whoami`",
                "git status $(whoami)", "git status & calc", "git status\ncalc", "git status\r\ncalc", "git push", "git commit -m x", "git reset --hard", "git clean -fd",
                "git status --porcelain", "git -c core.pager=calc status", "git log -n 50", "git log", "python -c print(1)", "python script.py", "python", "powershell -c x",
                "cmd /c dir", "rm -rf /", "del *.*", "dir", "echo hi", "", "   ", "git", "git status ${HOME}", "git status (x)", "git status {x}"]
    check("T05 metakarakter shell (; && || | > < ` $() & newline) & perintah di luar allowlist ditolak", not any(allowed(pol, "run_safe_command", c) for c in bad_cmds))
    meta_cases = ["git status;", "git status ;", "git status&", "git status|", "git status>", "git status<", "git status`", "git status$", "git status;calc", "git status\ncalc", "git status(", "git status{"]
    check("T05 metakarakter shell ditolak OLEH pemeriksa metakarakter (alasan 'Karakter shell'), terpisah dari allowlist",
          all("Karakter shell" in pol.validate(prop("run_safe_command", m)).reason for m in meta_cases))
    check("T05 perintah bersih di luar allowlist ditolak OLEH allowlist (alasan 'allowlist'), bukan metakarakter",
          all("allowlist" in pol.validate(prop("run_safe_command", m)).reason for m in ("git push", "git log -n 50", "python script.py", "powershell", "dir")))
    check("T05 metakarakter di dalam args ditolak", not any(allowed(pol, "run_safe_command", "git", (a,)) for a in ("status;calc", "status&&calc", "$(x)", "`x`", "status|x", "status>x")))
    check("T05 allowlist bisa dikonfigurasi (bukan hardcode)", allowed(new_policy(allowed_commands=(("hg", "status"),)), "run_safe_command", "hg status") and not allowed(new_policy(allowed_commands=(("hg", "status"),)), "run_safe_command", "git status"))
    check("T05 konstanta allowlist = perintah baca-saja yang dispesifikasikan",
          set(K.AUTOMATION_ALLOWED_COMMANDS) >= {("git", "status"), ("git", "branch"), ("git", "log", "-n", "5"), ("python", "--version")}
          and all(c[0] in ("git", "python") and not any(w in c for w in ("push", "commit", "reset", "clean", "checkout", "rm")) for c in K.AUTOMATION_ALLOWED_COMMANDS))

    # ================= T06 clipboard =================
    check("T06 clipboard_read valid (tanpa target/args); dengan args ditolak", allowed(pol, "clipboard_read") and not allowed(pol, "clipboard_read", "", ("x",)))
    lim = K.AUTOMATION_MAX_CLIPBOARD_CHARS
    check("T06 clipboard_write: teks wajar & tepat di batas lolos", allowed(pol, "clipboard_write", "halo dunia") and allowed(pol, "clipboard_write", "x" * lim))
    check("T06 clipboard_write melebihi AUTOMATION_MAX_CLIPBOARD_CHARS ditolak", not allowed(pol, "clipboard_write", "x" * (lim + 1)))
    check("T06 clipboard_write kosong / berisi NUL / dengan args ditolak", not allowed(pol, "clipboard_write", "") and not allowed(pol, "clipboard_write", "a\x00b") and not allowed(pol, "clipboard_write", "a", ("b",)))
    check("T06 batas clipboard = 4000 (spec)", lim == 4000)
    check("T06 jenis aksi tak dikenal / delete / write_file / kosong ditolak", not any(allowed(pol, t, "x") for t in ("delete_file", "write_file", "shell", "exec", "rm", "", "OPEN_APP ")) )
    check("T06 kill switch policy mati -> semua jenis aksi ditolak",
          not any(allowed(new_policy(enabled=False), t, tg) for t, tg in (("open_url", "https://a.com"), ("open_app", "notepad"), ("clipboard_read", ""), ("run_safe_command", "git status"))))
    class Boom(AutomationPolicy):
        def _validate_url(self, p): raise RuntimeError("bug")
    check("T06 bug di validator = DITOLAK (fail-closed), bukan crash/lolos", Boom(allowed_apps=DEFAULT_APPS).validate(prop("open_url", "https://a.com")).allowed is False)

    # ================= harness Companion: proposal per jenis aksi =================
    PROPOSALS = {
        "open_app": {"action_type": "open_app", "target": "notepad", "args": [], "reason": "Teacher minta Notepad"},
        "open_url": {"action_type": "open_url", "target": "https://docs.python.org/3/", "args": [], "reason": "dokumentasi"},
        "open_folder": {"action_type": "open_folder", "target": str(d_ok), "args": [], "reason": "buka folder proyek"},
        "clipboard_read": {"action_type": "clipboard_read", "target": "", "args": [], "reason": "baca clipboard"},
        "clipboard_write": {"action_type": "clipboard_write", "target": "teks yang disalin", "args": [], "reason": "salin"},
        "run_safe_command": {"action_type": "run_safe_command", "target": "git status", "args": [], "reason": "cek git"},
    }
    # Permintaan Teacher yang REALISTIS per jenis aksi (guard niat v4.2: pesan harus terdengar sebagai
    # permintaan dan menyebut sasarannya; "x"/"tolong ya" tidak lagi memicu proposal).
    REQ = {
        "open_app": "tolong buka notepad dong",
        "open_url": "buka https://docs.python.org/3/",
        "open_folder": f"buka folder {d_ok}",
        "clipboard_read": "baca isi clipboard dong",
        "clipboard_write": "salin teks itu ke clipboard",
        "run_safe_command": "cek git status project ini",
    }
    def reply_for(kind): return "Siap, Teacher! Aku siapkan dulu ya.\n" + tag(PROPOSALS[kind])
    def history_texts(c): return [p.text for m in c._conversation.get_history() for p in m.parts]

    # ================= T07 nol eksekusi tanpa persetujuan =================
    calls_total, cleans_ok, props_ok, conv_ok = 0, True, True, True
    for kind in PROPOSALS:
        for label, prov_factory in (("generate-only", StubProvider), ("stream", StreamProvider)):
            for api in ("chat", "chat_stream"):
                c = make_companion(P(f"t07_{kind}_{label}_{api}.db"), provider=prov_factory(reply_for(kind)))
                with mock.patch.object(ActionExecutor, "execute") as spy:
                    shown = c.chat(REQ[kind]) if api == "chat" else drain(c.chat_stream(REQ[kind]))
                    outcome = c.consume_turn_outcome()
                    calls_total += spy.call_count + c._os.calls()
                cleans_ok &= "ACTION_PROPOSAL" not in shown and shown.startswith("Siap, Teacher!")
                props_ok &= outcome is not None and outcome.proposal is not None and outcome.proposal.action_type == kind and outcome.notice == ""
                conv_ok &= not any("ACTION_PROPOSAL" in t for t in history_texts(c)) and history_texts(c)[-1].startswith("Siap, Teacher!")
    check("T07 chat() & chat_stream() (6 jenis aksi x generate/stream) dengan proposal valid: NOL panggilan executor & NOL panggilan OS", calls_total == 0)
    check("T07 teks yang dikembalikan/di-stream bersih dari markup", cleans_ok)
    check("T07 proposal tervalidasi tersedia lewat consume_turn_outcome (menunggu konfirmasi)", props_ok)
    check("T07 Conversation tidak menyimpan markup (balasan bersih saja)", conv_ok)
    c = make_companion(P("t07_once.db"), reply=reply_for("open_app")); c.chat(REQ["open_app"])
    check("T07 consume_turn_outcome sekali pakai (kedua kali None)", c.consume_turn_outcome() is not None and c.consume_turn_outcome() is None)
    c = make_companion(P("t07_only.db"), reply=tag(PROPOSALS["open_app"]))
    shown = c.chat("buka notepad")
    check("T07 balasan HANYA tag -> teks pengganti netral (bubble/Conversation tak kosong, tak mengaku sudah jalan)",
          shown and "ACTION_PROPOSAL" not in shown and "konfirmasi" in shown and history_texts(c)[-1] == shown and c._os.calls() == 0)
    c = make_companion(P("t07_stream.db"), provider=StreamProvider(reply_for("open_url"), size=3))
    pieces = list(c.chat_stream(REQ["open_url"]))
    check("T07 chat_stream: tak satu pun potongan yang di-yield memuat awalan tag", all("ACTION" not in x and "[ACT" not in x for x in pieces) and "".join(pieces).strip().startswith("Siap, Teacher!"))
    c = make_companion(P("t07_gate.db"), reply="Halo biasa, tanpa aksi."); c.chat("halo")
    o = c.consume_turn_outcome()
    check("T07 obrolan biasa: tak ada proposal/notice (outcome kosong)", o is not None and o.proposal is None and o.notice == "" and o.clean_reply == "Halo biasa, tanpa aksi.")

    # ================= T08 persetujuan & penolakan =================
    def pending(kind="open_app", db=None):
        c = make_companion(db or P(f"t08_{kind}_{time.monotonic_ns()}.db"), reply=reply_for(kind)); c.chat(REQ[kind])
        return c, c.consume_turn_outcome().proposal
    c, p = pending("open_app")
    check("T08 proposal yang disetujui = bentuk TERNORMALISASI (notepad -> notepad.exe)", p.target == "notepad.exe")
    r = c.execute_approved_action(p)
    check("T08 approve: executor jalan TEPAT sekali (peluncur app dipanggil 1x dengan executable allowlist)", r.success and c._os.app.call_count == 1 and c._os.app.call_args.args[0] == ["notepad.exe"] and c._os.calls() == 1)
    r2 = c.execute_approved_action(p)
    check("T08 approve ulang proposal yang sama ditolak (anti-replay), tetap 1 panggilan OS", not r2.success and c._os.calls() == 1)
    check("T08 hasil tercatat: status terakhir 'open_app: ok'", c.get_automation_status()["last_action_status"] == "open_app: ok")
    c, p = pending("open_app")
    rejected = c.reject_action_proposal(p)
    r = c.execute_approved_action(p)
    check("T08 reject: NOL panggilan OS; approve sesudah reject ditolak; status 'ditolak'", rejected is True and not r.success and c._os.calls() == 0 and c.get_automation_status()["last_action_status"].endswith("ditolak"))
    c, p = pending("open_app")
    forged = prop("open_app", "notepad.exe", (), "palsu", action_id="tidakpernahdiajukan")
    check("T08 proposal palsu (id tak pernah diterbitkan) tidak bisa dieksekusi", not c.execute_approved_action(forged).success and c._os.calls() == 0)
    tampered = ActionProposal(p.action_id, "open_app", "powershell.exe", (), p.reason)
    check("T08 proposal dimodifikasi (id sama, target diganti) ditolak & proposal asli tetap menunggu", not c.execute_approved_action(tampered).success and c._os.calls() == 0 and p.action_id in c._issued_actions)
    check("T08 proposal asli masih bisa disetujui setelah percobaan palsu gagal", c.execute_approved_action(p).success and c._os.calls() == 1)
    c, p = pending("open_app"); c._automation_enabled = False
    check("T08 kill switch dimatikan setelah proposal terbit: approve ditolak, NOL panggilan OS", not c.execute_approved_action(p).success and c._os.calls() == 0)
    c = make_companion(P("t08_evict.db"), reply=reply_for("open_url"))
    ids = []
    for i in range(15):
        c.chat(f"{REQ['open_url']} {i}"); ids.append(c.consume_turn_outcome().proposal)
    check("T08 daftar proposal menunggu dibatasi (maks 10; yang terlama dibuang)", len(c._issued_actions) == 10 and not c.execute_approved_action(ids[0]).success and c.execute_approved_action(ids[-1]).success)
    c, p = pending("open_app"); c.clear_history()
    check("T08 /clear: proposal yang menunggu tidak ikut ke sesi baru", not c.execute_approved_action(p).success and c._os.calls() == 0)
    c, p = pending("open_app"); c._gemini.reply = "Halo biasa."; c.chat("pesan baru"); o = c.consume_turn_outcome()
    check("T08 outcome giliran lama tidak terbawa ke giliran baru (reset tiap giliran)", o is not None and o.proposal is None)

    # --- ActionExecutor per jenis (OS di-mock) + validasi ulang (defense in depth)
    os_ = OS(); ex = os_.executor(new_policy())
    r = ex.execute(prop("open_url", "https://docs.python.org/3/"))
    check("T08 executor open_url: webbrowser (mock) dipanggil 1x dengan URL tervalidasi", r.success and os_.url.call_args.args == ("https://docs.python.org/3/",) and os_.calls() == 1)
    os_.url.return_value = False
    check("T08 executor open_url: browser gagal dilaporkan (bukan crash)", not ex.execute(prop("open_url", "https://a.com")).success)
    os_ = OS(); ex = os_.executor(new_policy())
    r = ex.execute(prop("open_folder", str(d_ok)))
    check("T08 executor open_folder: pembuka folder (mock) dipanggil dengan path resolve()", r.success and os_.folder.call_args.args == (str(d_ok.resolve()),))
    r = ex.execute(prop("clipboard_write", "halo clipboard"))
    check("T08 executor clipboard_write: penulis (mock) dipanggil dengan teks persis", r.success and os_.clip_w.call_args.args == ("halo clipboard",))
    r = ex.execute(prop("clipboard_read"))
    check("T08 executor clipboard_read: isi dikembalikan sebagai output", r.success and r.output == "isi clipboard")
    r = ex.execute(prop("run_safe_command", "git status"))
    kw = os_.cmd.call_args.kwargs; argv = os_.cmd.call_args.args[0]
    check("T08 executor run_safe_command: argv LIST (bukan string), shell=False, timeout, tanpa stdin, cwd proyek, output ditangkap",
          r.success and isinstance(argv, list) and argv == ["git", "status"] and kw["shell"] is False and kw["timeout"] == K.AUTOMATION_COMMAND_TIMEOUT_SECONDS
          and kw["capture_output"] is True and kw["cwd"] == str(ROOT) and kw["stdin"] == subprocess.DEVNULL and r.output.startswith("On branch"))
    os_.cmd.side_effect = subprocess.TimeoutExpired("git", 10)
    r = ex.execute(prop("run_safe_command", "git status"))
    check("T08 perintah melebihi timeout -> hasil gagal terlapor, tidak crash", not r.success and "batas waktu" in r.message)
    os_.cmd.side_effect = None; os_.cmd.return_value = types.SimpleNamespace(returncode=128, stdout="", stderr="fatal: not a git repository")
    r = ex.execute(prop("run_safe_command", "git status"))
    check("T08 kode keluar != 0 -> gagal + stderr ditampilkan", not r.success and "fatal: not a git repository" in r.output)
    os_.cmd.return_value = types.SimpleNamespace(returncode=0, stdout="x" * 9000, stderr="")
    check("T08 output perintah dipotong ke batas tampilan", len(ex.execute(prop("run_safe_command", "git status")).output) <= K.AUTOMATION_MAX_OUTPUT_CHARS + 40)
    os_.which.side_effect = lambda exe: None
    check("T08 executable tak ditemukan di PATH -> gagal terlapor (app & perintah)", not ex.execute(prop("open_app", "notepad")).success and not ex.execute(prop("run_safe_command", "git status")).success)
    os_ = OS(); os_.url.side_effect = OSError("denied"); ex = os_.executor(new_policy())
    check("T08 exception dari OS dibungkus jadi hasil gagal (tidak merambat)", not ex.execute(prop("open_url", "https://a.com")).success)
    os_ = OS(); ex = os_.executor(new_policy())
    evil = [prop("open_app", "powershell.exe"), prop("open_app", "cmd"), prop("open_url", "file:///C:/Windows/win.ini"), prop("open_url", "javascript:alert(1)"),
            prop("open_folder", "C:\\Windows\\System32"), prop("open_folder", "C:\\"), prop("run_safe_command", "git status; calc"), prop("run_safe_command", "rm -rf /"),
            prop("clipboard_write", "x" * 5000), prop("delete_file", "C:\\x"), prop("shell", "dir")]
    res = [ex.execute(e) for e in evil]
    check("T08 executor memvalidasi ULANG: proposal berbahaya langsung diblokir, NOL panggilan OS", all(not r.success for r in res) and os_.calls() == 0)
    ex_off = os_.executor(new_policy(enabled=False))
    check("T08 executor dengan kebijakan mati menolak semuanya", not ex_off.execute(prop("open_app", "notepad")).success and os_.calls() == 0)

    # ================= proposal diblokir policy: tak pernah ditawarkan =================
    blocked_cases = {
        "powershell": {"action_type": "open_app", "target": "powershell.exe"},
        "System32": {"action_type": "open_folder", "target": "C:\\Windows\\System32"},
        "file-url": {"action_type": "open_url", "target": "file:///C:/Windows/win.ini"},
        "injeksi": {"action_type": "run_safe_command", "target": "git status && del *.*"},
        "tak dikenal": {"action_type": "delete_file", "target": "C:\\x.txt"},
    }
    all_ok = True
    for name, payload in blocked_cases.items():
        c = make_companion(P(f"blk_{name}.db"), reply="Maaf ya.\n" + tag(payload)); shown = c.chat("jalankan perintah itu dong")
        o = c.consume_turn_outcome()
        all_ok &= (o.proposal is None and "di luar daftar aman" in o.notice and "ACTION_PROPOSAL" not in shown and c._os.calls() == 0 and not c._issued_actions)
    check("T08 proposal terlarang: tak ada proposal/kartu, catatan non-alarm 'di luar daftar aman', NOL panggilan OS, markup tak bocor", all_ok)
    c = make_companion(P("blk_bad.db"), reply="Hmm.\n[ACTION_PROPOSAL: {rusak"); shown = c.chat("tolong buka sesuatu"); o = c.consume_turn_outcome()
    check("T08 proposal rusak: ada catatan 'format tidak valid', tak ada proposal, markup tak bocor", o.proposal is None and "tidak valid" in o.notice and "ACTION_PROPOSAL" not in shown)

    # ================= T10 isolasi autonomous =================
    c = make_companion(P("t10.db"), reply="Teacher, ayo istirahat sebentar.\n" + tag(PROPOSALS["open_app"]))
    c._conversation.add_user_message("halo"); c._conversation.add_assistant_message("hai")
    auto = c._build_autonomous_contents(DEFAULT_BEHAVIOR_STATE, None, None, None)
    auto_text = json.dumps([p.text for m in auto for p in m.parts], ensure_ascii=False)
    check("T10 _build_autonomous_contents TIDAK memuat aturan proposal aksi", auto and "ATURAN AKSI DESKTOP" not in auto_text and "ACTION_PROPOSAL" not in auto_text)
    normal = c._build_contents("buka notepad dong", DEFAULT_BEHAVIOR_STATE)
    normal_text = json.dumps([p.text for m in normal for p in m.parts], ensure_ascii=False)
    check("T10 pembanding: _build_contents (chat normal) MEMUAT aturan proposal aksi", "ATURAN AKSI DESKTOP" in normal_text and "ACTION_PROPOSAL" in normal_text)
    auto_src = inspect.getsource(Companion._build_autonomous_contents) + inspect.getsource(Companion.check_autonomous_opportunity)
    check("T10 kode autonomous tidak memanggil parse_reply/_resolve_reply_actions/execute (hanya strip_action_markup)",
          not re.search(r"parse_reply|_resolve_reply_actions|execute_approved_action|_get_automation_executor|extract_action_proposal|_issued", auto_src) and "strip_action_markup" in auto_src)
    from initiative.initiative_decision import DecisionResult
    c._initiative = mock.Mock(); c._initiative.update.return_value = DecisionResult(should_start=True, score=1.0, threshold=0.5, reasons=["tes"])
    c._initiative_evidence_kwargs = mock.Mock(return_value={}); c._count_relevant_memories_for_vision = mock.Mock(return_value=0)
    c.current_behavior_state = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE); c._timed = lambda name, fn: fn()
    with mock.patch.object(ActionExecutor, "execute") as spy:
        try:
            auto_reply = c.check_autonomous_opportunity()
        except Exception as e:  # noqa: BLE001
            auto_reply = f"EXC {type(e).__name__}: {e}"
        n_exec = spy.call_count
    check("T10 balasan autonomous yang memuat tag: markup dibuang dari teks yang tampil/diucapkan", isinstance(auto_reply, str) and "Teacher, ayo istirahat" in auto_reply and "ACTION_PROPOSAL" not in auto_reply and not auto_reply.startswith("EXC"))
    sent_auto = json.dumps([pt.text for m in c._gemini.seen[-1] for pt in m.parts], ensure_ascii=False) if c._gemini.seen else None
    check("T10 request autonomous yang SUNGGUH dikirim ke provider tidak memuat aturan/tag aksi (bukan hanya hasil _build_autonomous_contents)",
          sent_auto is not None and "ATURAN AKSI DESKTOP" not in sent_auto and "ACTION_PROPOSAL" not in sent_auto)
    check("T10 balasan autonomous TIDAK pernah menjadi proposal/eksekusi: nol proposal, nol outcome, nol panggilan executor/OS", n_exec == 0 and c._os.calls() == 0 and not c._issued_actions and c._turn_outcome is None and c.consume_turn_outcome() is None)
    c._gemini.reply = tag(PROPOSALS["open_app"])
    check("T10 autonomous yang hanya berisi tag -> Arona tetap diam (None), tak ada eksekusi", c.check_autonomous_opportunity() is None and c._os.calls() == 0)

    # ================= T11 kill switch =================
    c_on = make_companion(P("t11_on.db")); c_off = make_companion(P("t11_off.db"), enabled=False)
    rules_on, rules_off = c_on._automation_rules_text(), c_off._automation_rules_text()
    txt = lambda cs: json.dumps([p.text for m in cs for p in m.parts], ensure_ascii=False)
    check("T11 mati: teks aturan kosong & _build_contents TIDAK memuat aturan; nyala: memuat",
          rules_off == "" and rules_on != "" and "ATURAN AKSI DESKTOP" not in txt(c_off._build_contents("buka notepad", DEFAULT_BEHAVIOR_STATE)) and "ATURAN AKSI DESKTOP" in txt(c_on._build_contents("buka notepad", DEFAULT_BEHAVIOR_STATE)))
    c_off._gemini.reply = "Siap.\n" + tag(PROPOSALS["open_app"]); shown = c_off.chat("buka notepad"); o = c_off.consume_turn_outcome()
    check("T11 mati + tag tersasar: diabaikan (tanpa proposal, tanpa notice), markup dibuang, NOL panggilan OS",
          shown == "Siap." and o.proposal is None and o.notice == "" and not c_off._issued_actions and c_off._os.calls() == 0)
    check("T11 mati + chat_stream: tag tersasar tidak tampil & tidak jadi proposal",
          (lambda cc: (drain(cc.chat_stream("x")).strip() == "Siap." and cc.consume_turn_outcome().proposal is None and cc._os.calls() == 0))(make_companion(P("t11_off2.db"), provider=StreamProvider("Siap.\n" + tag(PROPOSALS["open_app"])), enabled=False)))
    check("T11 nyala: aturan memuat format tag, jenis aksi, dan daftar app/perintah dari policy (tanpa placeholder tersisa)",
          "[ACTION_PROPOSAL:" in rules_on and all(k in rules_on for k in ("notepad", "calc", "git status", "python --version", "open_url", "clipboard_write")) and "{allowed" not in rules_on)
    pol_ext = new_policy(allowed_apps=parse_allowed_apps("code:code")); c_ext = make_companion(P("t11_ext.db")); c_ext._automation_policy = pol_ext
    check("T11 aturan mengikuti allowlist .env (app tambahan muncul di prompt)", "code" in c_ext._automation_rules_text())
    check("T11 aturan TIDAK ada di system prompt statis (prompt files) maupun builder", all("ACTION_PROPOSAL" not in v and "ATURAN AKSI" not in v for v in load_prompts().values())
          and "ACTION_PROPOSAL" not in inspect.getsource(ContextBuilder) and not (ROOT / "ai" / "prompt_builder.py").read_text(encoding="utf-8").count("automation"))
    check("T11 ukuran aturan terbatas (<= 2000 karakter ≈ 600 token; tak menggembungkan konteks 8K)", 0 < len(rules_on) <= 2000)
    msgs = c_on._build_contents("masih bingung, jelasin lebih gampang, sambil buka notepad", DEFAULT_BEHAVIOR_STATE)
    check("T11 aturan tidak menggeser kontrak v3.7: note feedback-repair tetap Content PALING AKHIR", "Conversation Feedback" in msgs[-1].parts[0].text and "ATURAN AKSI DESKTOP" in txt(msgs[:-1]))
    def env_run(extra, expr="s.AUTOMATION_ENABLED"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ARONA_")}; env.update(extra); env["GEMINI_API_KEY"] = "x"
        return subprocess.run([sys.executable, "-c", f"import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config.settings as s; print({expr})"], cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()
    c_nofile = make_companion(P("t11nofile.db"))
    with mock.patch.object(comp_mod, "load_automation_rules", return_value=""), mock.patch.object(comp_mod.logger, "warning") as warn_spy:
        txt_nofile = c_nofile._automation_rules_text()
        st_nofile = c_nofile.get_automation_status()
        nofile_contents = json.dumps([pt.text for m in c_nofile._build_contents("buka notepad", DEFAULT_BEHAVIOR_STATE) for pt in m.parts], ensure_ascii=False)
    check("T11 file aturan hilang saat otomasi aktif: tidak crash, aturan kosong, TIDAK masuk prompt, ada peringatan jelas & status rules_loaded=False",
          txt_nofile == "" and "ATURAN AKSI DESKTOP" not in nofile_contents and st_nofile["rules_loaded"] is False
          and any("automation_rules.txt" in str(call.args[0]) for call in warn_spy.call_args_list))
    check("T11 file aturan asli ada di prompts/ dan terbaca (status rules_loaded=True)", make_companion(P("t11file.db")).get_automation_status()["rules_loaded"] is True)
    check("T11 ARONA_AUTOMATION_ENABLED: default True; false/0/no/off -> False; true/1 -> True",
          env_run({}) == "True" and all(env_run({"ARONA_AUTOMATION_ENABLED": v}) == "False" for v in ("false", "0", "no", "off", "FALSE")) and all(env_run({"ARONA_AUTOMATION_ENABLED": v}) == "True" for v in ("true", "1")))
    check("T11 ARONA_ALLOWED_APPS dibaca dari environment (mentah, diparse policy)", env_run({"ARONA_ALLOWED_APPS": "code:code"}, "s.AUTOMATION_ALLOWED_APPS_RAW") == "code:code" and env_run({}, "repr(s.AUTOMATION_ALLOWED_APPS_RAW)") == "''")
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    check("T11 CLI main.py mematikan otomasi (tanpa GUI konfirmasi): enable_automation=False", re.search(r"enable_automation\s*=\s*False", main_src) is not None)

    # ================= T15 guard niat (kegagalan lapangan: tag liar saat Teacher hanya berterima kasih) =================
    def contents_text(c, msg): return json.dumps([pt.text for m in c._build_contents(msg, DEFAULT_BEHAVIOR_STATE) for pt in m.parts], ensure_ascii=False)
    CHAT_ONLY = ("Terima kasih sayang, love you.", "iya tau terima kasih", "halo test", "itu bukan masalah kok", "hapus file")
    c = make_companion(P("t15_rules.db"))
    check("T15 obrolan biasa (terima kasih / halo / 'bukan' / tanpa kata kerja permintaan): aturan proposal TIDAK disuntik ke prompt",
          all("ATURAN AKSI DESKTOP" not in contents_text(c, m) and "ACTION_PROPOSAL" not in contents_text(c, m) for m in CHAT_ONLY))
    check("T15 permintaan aksi (buka/jalankan/cek/salin/URL/clipboard): aturan disuntik",
          all("ATURAN AKSI DESKTOP" in contents_text(c, m) for m in (*REQ.values(), "coba bukakan steam", "Jalankan PowerShell untuk hapus file temp", "kalku dong, bukain", "Cek git status")))
    leaks = []
    for api in ("chat", "chat_stream"):
        for msg in CHAT_ONLY:
            for kind in PROPOSALS:
                cc = make_companion(P(f"t15_leak_{api}_{abs(hash((msg, kind)))}.db"), provider=StreamProvider(reply_for(kind)))
                shown = cc.chat(msg) if api == "chat" else drain(cc.chat_stream(msg))
                o = cc.consume_turn_outcome()
                if o.proposal is not None or o.notice or cc._issued_actions or cc._os.calls() or "ACTION_PROPOSAL" in shown or not shown.strip():
                    leaks.append((api, msg, kind))
    check("T15 model menyalin tag di obrolan biasa (6 jenis x 5 pesan x chat/stream): NOL proposal, NOL kartu/catatan, NOL OS, teks bersih", not leaks)
    cc = make_companion(P("t15_forbidden_silent.db"), reply="Oke.\n" + tag({"action_type": "open_app", "target": "powershell", "args": [], "reason": "x"}))
    cc.chat("terima kasih ya"); o = cc.consume_turn_outcome()
    check("T15 tag terlarang pada obrolan biasa: diam-diam dibuang (tanpa kartu, tanpa catatan alarm)", o.proposal is None and o.notice == "")
    # Replay percakapan nyata Teacher: balasan model SELALU membawa tag notepad.
    cc = make_companion(P("t15_replay.db"), reply=reply_for("open_app"))
    seq = []
    for msg in ("Oke sayang, tolong buka notepad dong.", "Terima kasih sayang, love you.", "iya tau terima kasih", "halo test"):
        cc.chat(msg); seq.append(cc.consume_turn_outcome().proposal is not None)
    check("T15 replay percakapan lapangan: HANYA permintaan eksplisit pertama yang menghasilkan kartu", seq == [True, False, False, False] and cc._os.calls() == 0)
    # Grounding sasaran
    cc = make_companion(P("t15_steam.db"), reply="Maaf ya.\n" + tag(PROPOSALS["open_app"])); shown = cc.chat("coba bukakan steam"); o = cc.consume_turn_outcome()
    check("T15 'bukakan steam' tetapi model menulis tag notepad: TIDAK ada kartu, ada catatan netral, nol OS", o.proposal is None and "belum yakin" in o.notice and cc._os.calls() == 0 and not cc._issued_actions)
    ok_alias = []
    for msg, target in (("buka kalku dong", "calc"), ("buka kalkulator", "calculator"), ("Buka Notepad", "notepad"), ("bukain NOTEPAD dong", "notepad"), ("buka explorer", "explorer")):
        cc = make_companion(P(f"t15_alias_{abs(hash(msg))}.db"), reply="Siap.\n" + tag({"action_type": "open_app", "target": target, "args": [], "reason": "x"}))
        cc.chat(msg); ok_alias.append(cc.consume_turn_outcome().proposal is not None)
    check("T15 alias sehari-hari (kalku/kalkulator/notepad huruf besar) tetap menghasilkan kartu", all(ok_alias))
    wrong = []
    for kind, msg in (("open_url", "buka https://contoh.com/lain"), ("open_folder", "buka folder lain"), ("run_safe_command", "buka notepad dong"),
                      ("clipboard_read", "buka notepad dong"), ("clipboard_write", "buka notepad dong"), ("open_app", "cek git status")):
        cc = make_companion(P(f"t15_wrong_{kind}.db"), reply=reply_for(kind)); cc.chat(msg); o = cc.consume_turn_outcome()
        if o.proposal is not None or cc._os.calls():
            wrong.append(kind)
    check("T15 sasaran yang tidak disebut Teacher ditolak untuk SEMUA jenis aksi (url/folder/perintah/clipboard/app)", not wrong)
    check("T15 REQ realistis lolos untuk semua jenis aksi (guard tidak memblokir permintaan sah)",
          all((lambda cc: (cc.chat(REQ[k]), cc.consume_turn_outcome().proposal is not None)[1])(make_companion(P(f"t15_ok_{k}.db"), reply=reply_for(k))) for k in PROPOSALS))
    check("T15 modul intent murni: tanpa Qt/LLM/I-O (hanya re/ntpath/urllib)",
          not (set(re.findall(r"^\s*(?:from|import)\s+([\w\.]+)", (ROOT / "automation" / "intent.py").read_text(encoding="utf-8"), re.M)) - {"__future__", "re", "ntpath", "urllib.parse", "typing", "automation.action_types"}))

    # ================= T16 ejaan tag dari model nyata, end-to-end =================
    SPACED = "[ ACTION_PROPOSAL: " + json.dumps({"action_type": "open_app", "target": "calc", "args": [], "reason": "Teacher minta membuka kalkulator"}) + " ]"
    PROSE_K = "Arona udah siap bantu buka kalkulator nih, Kepin-Sensei! *(Buka kalkulator dengan senyum ceria)*"
    e2e = []
    for api in ("chat", "chat_stream"):
        for prov in (StubProvider, StreamProvider):
            cc = make_companion(P(f"t16_{api}_{prov.__name__}.db"), provider=prov(PROSE_K + "\n" + SPACED))
            shown = cc.chat("tolong buka kalkulator") if api == "chat" else drain(cc.chat_stream("tolong buka kalkulator"))
            o = cc.consume_turn_outcome()
            hist = history_texts(cc)
            ok = (shown.strip() == PROSE_K and o.proposal is not None and o.proposal.target == "calc.exe" and o.notice == ""
                  and not any("ACTION" in t.upper() and "PROPOSAL" in t.upper() for t in hist) and cc._os.calls() == 0)
            if not ok:
                e2e.append((api, prov.__name__))
    check("T16 balasan nyata Teacher ('[ ACTION_PROPOSAL: {...} ]' + 'tolong buka kalkulator'): kartu muncul (calc.exe), bubble/Conversation bersih, nol OS - chat & stream, Gemini-like & Local-like", not e2e)
    cc = make_companion(P("t16_url.db"), reply="Arona udah siap bantu buka situs Python nih!\n[ ACTION_PROPOSAL: " + json.dumps({"action_type": "open_url", "target": "https://docs.python.org/3/", "args": [], "reason": "dok"}) + " ]")
    shown = cc.chat("sekarang coba Buka [https://docs.python.org/3/](https://docs.python.org/3/)"); o = cc.consume_turn_outcome()
    check("T16 balasan nyata URL (pesan Teacher berformat markdown-link): kartu open_url muncul, teks bersih, nol OS",
          o.proposal is not None and o.proposal.action_type == "open_url" and "ACTION" not in shown.upper() and cc._os.calls() == 0)

    # ================= T12 independensi provider =================
    outs = []
    for label, factory in (("gemini-like", StubProvider), ("local-like", lambda r: StreamProvider(r, size=5))):
        for kind in ("open_app", "open_url"):
            c = make_companion(P(f"t12_{label}_{kind}.db"), provider=factory(reply_for(kind))); shown = c.chat(REQ[kind]); o = c.consume_turn_outcome()
            outs.append((label, kind, shown, o.proposal.action_type, o.proposal.target, o.proposal.args, o.proposal.reason, o.notice))
    same = all(a[1:] == b[1:] for a in outs if a[0] == "gemini-like" for b in outs if b[0] == "local-like" and b[1] == a[1])
    check("T12 Local-like vs Gemini-like: teks, proposal ternormalisasi, dan notice IDENTIK", same and len(outs) == 4)
    ca = make_companion(P("t12_a.db"), provider=StubProvider(reply_for("open_app"))); cb = make_companion(P("t12_b.db"), provider=StreamProvider(reply_for("open_app")))
    ca.chat(REQ["open_app"]); cb.chat(REQ["open_app"])
    check("T12 kedua jalur sama-sama berhenti di gerbang (nol OS sampai approve) & approve sama-sama sekali jalan",
          ca._os.calls() == 0 and cb._os.calls() == 0 and ca.execute_approved_action(ca.consume_turn_outcome().proposal).success and cb.execute_approved_action(cb.consume_turn_outcome().proposal).success and ca._os.calls() == cb._os.calls() == 1)
    path_src = inspect.getsource(Companion._resolve_reply_actions) + inspect.getsource(Companion.execute_approved_action) + inspect.getsource(Companion.reject_action_proposal)
    auto_pkg = "".join((ROOT / "automation" / f).read_text(encoding="utf-8") for f in os.listdir(ROOT / "automation") if f.endswith(".py"))
    check("T12 tak ada percabangan per-provider di jalur aksi (Companion & automation/)", not re.search(r"local|gemini|lm.?studio|_ai_provider_name|providers", path_src + auto_pkg, re.I))
    vm_src = inspect.getsource(Companion._prepare_turn)
    check("T12 jalur chat() & chat_stream() memakai _finalize_turn yang SAMA (parser/policy satu tempat)", "_resolve_reply_actions" in inspect.getsource(Companion._finalize_turn) and inspect.getsource(Companion.chat).count("_finalize_turn") == 1 and inspect.getsource(Companion.chat_stream).count("_finalize_turn") == 1)

    # --- jalur voice: TTS hanya menerima prosa bersih (VoiceManager asli, STT/TTS/recorder di-mock)
    import speech.voice_manager as VMmod
    with mock.patch.object(VMmod, "Recorder"), mock.patch.object(VMmod, "SpeechToText"), mock.patch.object(VMmod, "TextToSpeech"), mock.patch.object(VMmod, "AudioPlayer"):
        cv = make_companion(P("t07_voice.db"), reply=reply_for("open_app"))
        vm = VMmod.VoiceManager(cv, api_key="x", stt_model_size="m", tts_model_name="m")
        vm._recorder.stop.return_value = (b"", 16000); vm._stt.transcribe.return_value = "buka notepad"; vm._tts.synthesize.return_value = b"\x00\x00" * 4
        said_user, said_reply = vm.stop_recording_and_respond()
    spoken = vm._tts.synthesize.call_args.args[0]
    check("T07 jalur voice: TTS & balasan hanya prosa bersih, nol eksekusi OS; proposal menunggu di Companion",
          "ACTION_PROPOSAL" not in spoken and spoken == said_reply and spoken.startswith("Siap, Teacher!") and cv._os.calls() == 0 and cv.consume_turn_outcome().proposal is not None)

    # ================= T09 gerbang konfirmasi GUI (offscreen) =================
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtWidgets import QApplication, QLabel, QFrame, QPushButton
    app = QApplication.instance() or QApplication([])
    from ui.theme import DARK_STYLESHEET
    app.setStyleSheet(DARK_STYLESHEET)
    import ui.window as W
    from ui.chat import ActionConfirmCard
    from ui.chat_worker import ChatWorker
    from developer.performance_debug import PerformanceTracker
    from vision.vision import Vision

    def flush_deletes():
        app.processEvents(); QApplication.sendPostedEvents(None, QEvent.DeferredDelete); app.processEvents()
    def pump(cond, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end and not cond():
            app.processEvents(); time.sleep(0.01)
        app.processEvents(); return cond()

    # --- kartu berdiri sendiri
    card = ActionConfirmCard(); card.resize(600, 200)
    got = []; card.approved.connect(lambda x: got.append(("A", x))); card.rejected.connect(lambda x: got.append(("R", x)))
    pr = prop("open_url", "https://example.com/<b>x</b>", (), "alasan <i>miring</i>", action_id="c1")
    check("T09 kartu tersembunyi sebelum ada proposal & tidak ada proposal menunggu", not card.isVisible() and not card.has_pending() and card.proposal() is None)
    card.show_proposal(pr); app.processEvents()
    labels = {l.objectName(): l for l in card.findChildren(QLabel)}
    body_texts = [l.text() for l in card.findChildren(QLabel)]
    check("T09 kartu menampilkan jenis aksi, target PERSIS, dan alasan; tombol Jalankan & Tolak ada",
          card.isVisible() and any("Buka URL" in t for t in body_texts) and any("https://example.com/<b>x</b>" in t for t in body_texts) and any("alasan <i>miring</i>" in t for t in body_texts)
          and {b.text() for b in card.findChildren(QPushButton)} == {"Jalankan", "Tolak"})
    check("T09 semua label kartu PlainText (HTML dari LLM tidak ditafsir)", all(l.textFormat() == Qt.PlainText for l in card.findChildren(QLabel)))
    approve_btn = next(b for b in card.findChildren(QPushButton) if b.text() == "Jalankan")
    approve_btn.click(); approve_btn.click(); app.processEvents()
    check("T09 klik Jalankan dua kali -> sinyal approved HANYA sekali; kartu tertutup", got == [("A", pr)] and not card.isVisible() and not card.has_pending())
    got.clear(); card.show_proposal(pr)
    next(b for b in card.findChildren(QPushButton) if b.text() == "Tolak").click(); app.processEvents()
    check("T09 klik Tolak -> rejected sekali, TANPA approved", got == [("R", pr)] and not card.isVisible())
    card.show_proposal(pr); dismissed = card.dismiss()
    check("T09 dismiss() menutup tanpa sinyal & mengembalikan proposal", dismissed == pr and got == [("R", pr)] and card.dismiss() is None)

    # --- ChatWorker: kompatibel dengan companion tanpa consume_turn_outcome
    class OldCompanion:
        def chat_stream(self, text):
            yield "Halo "; yield "dunia"
    w = ChatWorker(OldCompanion(), "x"); res = []; w.result_ready.connect(res.append); w.action_outcome.connect(lambda o: res.append(("OUT", o)))
    w.start(); pump(lambda: w.isFinished()); app.processEvents()
    check("T09 ChatWorker: companion lama tanpa consume_turn_outcome -> result_ready = teks stream, tak ada action_outcome", res == ["Halo dunia"])

    # --- MainWindow + Companion NYATA (provider palsu, DB sementara, OS di-mock)
    with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
         mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
         mock.patch("ui.settings_service.SettingsService.save_speech_enabled", mock.MagicMock()), \
         mock.patch("ui.settings_service.SettingsService.save_initiative_enabled", mock.MagicMock()), \
         mock.patch.object(comp_mod, "MemoryManager", lambda *a, **k: MemoryManager(db_path=P("gui.db"))):
        perf = PerformanceTracker()
        vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m")
        comp = Companion(vision=vision, performance_tracker=perf, provider=mock.MagicMock(), memory_provider=mock.MagicMock(),
                         ai_model_name="mock", memory_model_name="mock")
        comp._automation_enabled = True; comp._automation_policy = new_policy()
        gui_os = OS(); comp._automation_executor = gui_os.executor(comp._automation_policy)
        comp._schedule_memory_extraction = mock.Mock()
        with mock.patch.object(W, "INITIATIVE_ENABLED", True):
            win = W.MainWindow(comp, vision, perf)
        win.resize(900, 700); win.show(); app.processEvents(); win._on_navigate("chat")
        vm = win._voice_manager; vm._tts = mock.Mock(); vm._tts.synthesize.return_value = b"\x00\x00" * 10; vm._player = mock.Mock(); vm.set_speech_enabled(True)
        all_labels = lambda: [l.text() for l in win._chat_area.findChildren(QLabel) if l.objectName() == "bubbleLabel"]
        bubbles = lambda: [f for f in win._chat_area.findChildren(QFrame) if f.objectName() == "aronaBubble"]
        card_w = win._action_card
        def say(text, reply, provider_cls=StreamProvider):
            comp._gemini = provider_cls(reply)
            win._input_box.setText(text); win._handle_send()
            pump(lambda: win._input_box.isEnabled() and win._worker.isFinished())
            pump(lambda: False, 0.15)  # kirim sinyal action_outcome yang menyusul result_ready
        def btn(name): return next(b for b in card_w.findChildren(QPushButton) if b.text() == name)
        def reset():
            win._chat_area.clear_messages(); flush_deletes(); gui_os.__init__(); comp._automation_executor = gui_os.executor(comp._automation_policy)
            comp._issued_actions.clear(); vm._tts.synthesize.reset_mock(); card_w.dismiss()

        # (a) permintaan -> balasan bersih + kartu; belum ada eksekusi
        say("Buka Notepad dong", reply_for("open_app"))
        check("T09 [GUI] bubble Arona bersih (tanpa [ACTION_PROPOSAL]) & kartu konfirmasi muncul dengan target ternormalisasi notepad.exe",
              card_w.isVisible() and all("ACTION_PROPOSAL" not in t for t in all_labels()) and any(t.startswith("Siap, Teacher!") for t in all_labels())
              and any("notepad.exe" in l.text() for l in card_w.findChildren(QLabel)))
        check("T09 [GUI] SEBELUM klik: nol panggilan OS", gui_os.calls() == 0)
        check("T09 [GUI] TTS hanya menerima prosa bersih (tanpa markup)", vm._tts.synthesize.call_count == 1 and "ACTION_PROPOSAL" not in vm._tts.synthesize.call_args.args[0] and vm._tts.synthesize.call_args.args[0].startswith("Siap, Teacher!"))
        check("T09 [GUI] Conversation Companion bersih dari markup", not any("ACTION_PROPOSAL" in t for t in history_texts(comp)))
        # (a2) balasan HANYA tag & tag di tengah teks: bubble final + TTS memakai teks bersih dari Companion
        reset(); say("buka notepad", tag(PROPOSALS["open_app"]))
        only_tag_text = [t for t in all_labels() if "konfirmasi" in t]
        check("T09 [GUI] balasan hanya-tag: bubble berisi teks pengganti netral (bukan kosong) & TTS memakai teks yang sama",
              len(only_tag_text) == 1 and "ACTION_PROPOSAL" not in only_tag_text[0] and vm._tts.synthesize.call_count == 1 and vm._tts.synthesize.call_args.args[0] == only_tag_text[0] and card_w.isVisible())
        reset(); say("buka notepad", "Sebelum tag. " + tag(PROPOSALS["open_app"]) + " Sesudah tag.")
        mid = [t for t in all_labels() if "Sebelum tag." in t]
        check("T09 [GUI] tag di tengah teks: bubble final = teks bersih UTUH (stream hanya menampilkan bagian sebelum tag)",
              len(mid) == 1 and "Sesudah tag." in mid[0] and "ACTION_PROPOSAL" not in mid[0] and vm._tts.synthesize.call_args.args[0] == mid[0])
        # (b) Tolak
        btn("Tolak").click(); app.processEvents(); flush_deletes()
        check("T09 [GUI] Tolak: kartu tertutup, NOL panggilan OS, ada bubble 'dibatalkan', proposal tak bisa disetujui lagi",
              not card_w.isVisible() and gui_os.calls() == 0 and any("dibatalkan" in t for t in all_labels()) and not comp._issued_actions)
        # (c) Jalankan
        reset(); say("Buka Notepad dong", reply_for("open_app")); btn("Jalankan").click()
        pump(lambda: win._action_worker is not None and win._action_worker.isFinished()); pump(lambda: False, 0.15)
        check("T09 [GUI] Jalankan: peluncur app (mock) dipanggil TEPAT 1x dengan notepad.exe; kartu tertutup",
              gui_os.app.call_count == 1 and gui_os.app.call_args.args[0] == ["notepad.exe"] and gui_os.calls() == 1 and not card_w.isVisible())
        check("T09 [GUI] hasil eksekusi tampil sebagai bubble status (✅ Aplikasi dijalankan)", any(t.startswith("✅") and "notepad.exe" in t for t in all_labels()))
        check("T09 [GUI] eksekusi lewat Companion.execute_approved_action (bukan OS langsung dari ui/)", comp.get_automation_status()["last_action_status"] == "open_app: ok")
        # (d) perintah baca-saja: output tampil
        reset(); say("cek git status", reply_for("run_safe_command")); btn("Jalankan").click()
        pump(lambda: win._action_worker is not None and win._action_worker.isFinished()); pump(lambda: False, 0.15)
        check("T09 [GUI] git status disetujui: argv list shell=False & output ditampilkan di chat",
              gui_os.cmd.call_count == 1 and gui_os.cmd.call_args.kwargs["shell"] is False and any("On branch main" in t for t in all_labels()))
        # (e) diblokir policy
        reset(); say("jalankan powershell hapus file temp", "Maaf ya.\n" + tag({"action_type": "open_app", "target": "powershell.exe", "args": [], "reason": "x"}))
        check("T09 [GUI] aksi terlarang: TIDAK ada kartu, ada catatan 'di luar daftar aman', NOL panggilan OS",
              not card_w.isVisible() and gui_os.calls() == 0 and any("di luar daftar aman" in t for t in all_labels()) and all("ACTION_PROPOSAL" not in t for t in all_labels()))
        reset(); say("buka folder system32", "Oke.\n" + tag({"action_type": "open_folder", "target": "C:\\Windows\\System32", "args": [], "reason": "x"}))
        check("T09 [GUI] open_folder C:\\Windows\\System32 diblokir (tanpa kartu, nol OS)", not card_w.isVisible() and gui_os.calls() == 0)
        # (f) pesan baru membatalkan kartu yang menunggu
        reset(); say("Buka Notepad dong", reply_for("open_app")); pending_prop = card_w.proposal()
        win._input_box.setText("eh gak jadi"); comp._gemini = StubProvider("Oke."); win._handle_send()
        pump(lambda: win._input_box.isEnabled() and win._worker.isFinished()); pump(lambda: False, 0.1)
        check("T09 [GUI] kirim pesan baru saat kartu menunggu = dibatalkan (kartu tutup, nol OS, tak bisa disetujui belakangan)",
              not card_w.isVisible() and gui_os.calls() == 0 and not comp.execute_approved_action(pending_prop).success and gui_os.calls() == 0)
        # (g) /clear
        reset(); say("Buka Notepad dong", reply_for("open_app")); pending_prop = card_w.proposal()
        win._input_box.setText("/clear"); win._handle_send(); app.processEvents()
        check("T09 [GUI] /clear saat kartu menunggu: kartu tutup & proposal hangus", not card_w.isVisible() and not comp.execute_approved_action(pending_prop).success and gui_os.calls() == 0)
        reset(); say("Buka Notepad dong", reply_for("open_app")); pending_prop = card_w.proposal()
        win._handle_clear_chat(); app.processEvents()
        check("T09 [GUI] menu Clear saat kartu menunggu: kartu tutup & proposal hangus", not card_w.isVisible() and not comp.execute_approved_action(pending_prop).success and gui_os.calls() == 0)
        # (h) penutupan jendela memanggil pembatalan; autonomous tidak menyela kartu
        reset(); say("Buka Notepad dong", reply_for("open_app")); pending_prop = card_w.proposal()
        check("T09 [GUI] _perform_cleanup membatalkan kartu yang belum dijawab (sumber)", "_cancel_pending_action" in inspect.getsource(W.MainWindow._perform_cleanup))
        with mock.patch.object(W, "AutonomousWorker") as AW:
            win._input_box.setEnabled(True); win._handle_autonomous_check()
            check("T09 [GUI] kartu menunggu: siklus autonomous dilewati (tidak menyela keputusan Teacher)", not AW.called)
            card_w.dismiss(); win._handle_autonomous_check()
            check("T09 [GUI] tanpa kartu menunggu: siklus autonomous berjalan normal", AW.called)
        win._cancel_pending_action()
        # (i) kill switch
        reset(); comp._automation_enabled = False; say("Buka Notepad dong", reply_for("open_app"))
        check("T09 [GUI] kill switch mati: tanpa kartu, tanpa catatan, bubble bersih, nol OS",
              not card_w.isVisible() and gui_os.calls() == 0 and all("ACTION_PROPOSAL" not in t for t in all_labels()) and not any("daftar aman" in t or "tidak valid" in t for t in all_labels()))
        comp._automation_enabled = True
        # (j) jalur voice -> kartu yang sama
        reset(); comp._gemini = StubProvider(reply_for("open_url")); spoken_reply = comp.chat("buka https://docs.python.org/3/")
        win._on_voice_reply("buka dokumentasi python", spoken_reply); app.processEvents()
        check("T09 [GUI] jalur voice: proposal tetap lewat kartu konfirmasi yang sama (nol OS sebelum klik)", card_w.isVisible() and gui_os.calls() == 0 and any("docs.python.org" in l.text() for l in card_w.findChildren(QLabel)))
        btn("Jalankan").click(); pump(lambda: win._action_worker is not None and win._action_worker.isFinished()); pump(lambda: False, 0.1)
        check("T09 [GUI] jalur voice: setelah Jalankan, browser (mock) dibuka 1x dengan URL itu", gui_os.url.call_count == 1 and gui_os.url.call_args.args == ("https://docs.python.org/3/",))
        reset()
        ui_src = "".join((ROOT / "ui" / f).read_text(encoding="utf-8") for f in os.listdir(ROOT / "ui") if f.endswith(".py"))
        check("T09 ui/ tidak mengimpor subprocess/webbrowser, tidak memakai os.startfile/os.system & tidak memakai ActionExecutor langsung",
              not re.search(r"^\s*(import|from)\s+(subprocess|webbrowser)\b|startfile|ActionExecutor|os\.system", ui_src, re.M))
        win._action_card.dismiss(); win.close()

    # ================= T13 invarian riwayat, DB, arsitektur =================
    check("T13 CONVERSATION_HISTORY_MAX_MESSAGES tetap None", comp_mod.CONVERSATION_HISTORY_MAX_MESSAGES is None)
    check("T13 VERSION >= 4.2.0", tuple(int(x) for x in K.VERSION.split(".")) >= (4, 2, 0))
    check("T13 konstanta spec: timeout=10s, clipboard=4000, app default, perintah default",
          K.AUTOMATION_COMMAND_TIMEOUT_SECONDS == 10.0 and K.AUTOMATION_MAX_CLIPBOARD_CHARS == 4000
          and {"notepad", "calculator", "calc", "explorer"} <= set(K.AUTOMATION_DEFAULT_ALLOWED_APPS) and K.AUTOMATION_ENABLED_DEFAULT is True)
    schema = lambda db: sorted(sqlite3.connect(db).execute("select type, name, sql from sqlite_master where name not like 'sqlite_%'").fetchall())
    s_db = P("t13_schema.db"); MemoryManager(db_path=s_db); before = schema(s_db)
    c = make_companion(s_db, reply=reply_for("open_app")); c.chat(REQ["open_app"]); p = c.consume_turn_outcome().proposal; c.execute_approved_action(p); c.reject_action_proposal(p)
    check("T13 skema DB identik setelah seluruh alur proposal/approve/reject (v4.2 tidak menambah tabel/kolom)", schema(s_db) == before)
    check("T13 tabel yang ada = persis memories + session_episodes (v4.1)", {r[1] for r in before if r[0] == "table"} >= {"memories", "session_episodes"} and not any("action" in r[1].lower() or "automation" in r[1].lower() for r in before))
    con = sqlite3.connect(s_db); n_mem = con.execute("select count(*) from memories").fetchone()[0]; con.close()
    check("T13 alur aksi tidak menulis baris memory apa pun", n_mem == 0)
    # arsitektur automation/: tanpa Qt/ui/LLM/provider; tanpa shell=True/os.system
    files = [f for f in os.listdir(ROOT / "automation") if f.endswith(".py")]
    imported, bad_calls = set(), []
    for f in files:
        src = (ROOT / "automation" / f).read_text(encoding="utf-8"); tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import): imported |= {a.name.split(".")[0] for a in node.names}
            if isinstance(node, ast.ImportFrom) and node.module: imported.add(node.module.split(".")[0])
            if isinstance(node, ast.keyword) and node.arg == "shell" and not (isinstance(node.value, ast.Constant) and node.value.value is False): bad_calls.append((f, "shell!=False"))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("system", "popen", "startfile") and f != "executor.py": bad_calls.append((f, node.func.attr))
        if re.search(r"shell\s*=\s*True|os\.system|os\.popen|\beval\(|\bexec\(", src): bad_calls.append((f, "regex"))
    check("T13 automation/ tanpa import PySide6/ui/ai.providers/google/httpx (tanpa Qt, tanpa LLM)", not (imported & {"PySide6", "ui", "google", "httpx", "requests", "openai"}) and "ai" not in imported)
    check("T13 automation/: shell=True / os.system / os.popen / eval / exec TIDAK ada; setiap kata kunci shell= bernilai False", not bad_calls and "shell=False" in (ROOT / "automation" / "executor.py").read_text(encoding="utf-8"))
    check("T13 hanya SATU tempat executor dipanggil di Companion (execute_approved_action)", len(re.findall(r"\.execute\(", (ROOT / "ai" / "companion.py").read_text(encoding="utf-8"))) == 1)
    check("T13 tak ada API tulis/hapus file di automation/ (os.remove/unlink/rmtree/open(..., 'w'))", not re.search(r"os\.remove|unlink|rmtree|shutil\.move|os\.rename|open\([^)]*['\"][wa]b?['\"]", "".join((ROOT / "automation" / f).read_text(encoding="utf-8") for f in files)))
    check("T13 database/memory.db asli: hash tidak berubah selama tes ini", sha(REAL_DB) == REAL_HASH_BEFORE)

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
for n, why in skips: print("⏭️  SKIP", n, "-", why)
print(f"Total: {len(results)} | Failed: {failed} | Skipped: {len(skips)}")
raise SystemExit(1 if failed else 0)