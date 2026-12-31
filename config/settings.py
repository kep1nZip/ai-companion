from dotenv import load_dotenv
import os

# v3.1.1 — HOTFIX (dilaporkan Teacher: auto-restart Phase 6 tidak benar-benar
# mengaktifkan provider baru sampai Teacher exit manual & jalankan ulang).
#
# Root cause DIKONFIRMASI EMPIRIS (reproduksi langsung sebelum fix ini):
# `os.execv()` (dipakai restart handler, ui/window.py) MEWARISI `os.environ`
# proses lama APA ADANYA — execv cuma mengganti image proses (kode Python/
# modul), BUKAN environment variables. Kalau proses lama sudah sempat
# `load_dotenv()` (mis. AI_PROVIDER=gemini ter-set ke os.environ), lalu
# Teacher ganti Settings & .env ditulis ulang jadi AI_PROVIDER=local, proses
# BARU hasil execv() TETAP mewarisi AI_PROVIDER=gemini di os.environ-nya.
# `load_dotenv()` TANPA `override=True` TIDAK PERNAH menimpa key yang SUDAH
# ADA di os.environ (perilaku default python-dotenv) — jadi nilai lama
# ("gemini") menang, .env yang baru ("local") diabaikan.
#
# Fix: `override=True` — file `.env` SELALU jadi sumber kebenaran final,
# TIDAK PERNAH dikalahkan oleh env var yang kebetulan sudah ter-set di
# proses (baik dari restart, shell environment, atau apa pun). AMAN untuk
# kasus normal (`python main_gui.py` dari shell bersih) — tidak ada beda
# kalau belum pernah ada nilai ter-set sebelumnya, cuma krusial persis
# untuk kasus restart yang mewarisi environment.
load_dotenv(override=True)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY tidak ditemukan. Pastikan file .env ada di root project "
        "dan berisi baris: GEMINI_API_KEY=api_key_kamu"
    )

# v2.0 Step 9 — Default Provider Decision: "local" adalah DEFAULT resmi
# sekarang (sebelumnya "gemini") — diputuskan berdasarkan Step 7 Full
# Regression yang sudah selesai & diterima Teacher, bukan cuma karena gratis.
# "gemini" (fallback eksplisit lewat .env) | "local" (LM Studio, dkk, DEFAULT).
# Backward compatible: AI_PROVIDER=gemini di .env TETAP dihormati apa adanya
# (§17) — ini cuma mengubah apa yang terjadi kalau variabelnya TIDAK di-set
# sama sekali.
#
# GEMINI_API_KEY TETAP WAJIB ada apa pun pilihan AI_PROVIDER-nya — Vision
# (image_analyzer.py) dan Memory Extraction (memory_extractor.py) BELUM
# dimigrasikan (v2.0 §21-22: sengaja di luar cakupan Step 9 juga), jadi
# keduanya tetap butuh Gemini yang valid terlepas dari provider chat utama
# yang dipilih. Pilih AI_PROVIDER=local HANYA memindahkan generasi teks CHAT
# UTAMA ke local model — bukan seluruh aplikasi (§5).
AI_PROVIDER = os.getenv("AI_PROVIDER", "local").strip().lower()

LOCAL_PROVIDER_BASE_URL = os.getenv("LOCAL_PROVIDER_BASE_URL", "http://localhost:1234/v1")
LOCAL_PROVIDER_MODEL_NAME = os.getenv("LOCAL_PROVIDER_MODEL_NAME", "qwen3-vl-8b")

# Timeout (detik) menunggu respons Local. Request non-streaming: tidak ada
# byte yang kembali sampai SELURUH jawaban selesai, jadi jawaban panjang di
# server yang sedang lambat (mis. log LM Studio 2026-10-16: 2.87 t/s saat
# chat+memory+vision berbagi satu server) bisa melewati 120 detik. Atur lewat
# .env (mis. LOCAL_PROVIDER_TIMEOUT=300). Nilai tak valid/<=0 -> 120.
try:
    LOCAL_PROVIDER_TIMEOUT = float(os.getenv("LOCAL_PROVIDER_TIMEOUT", "120"))
    if LOCAL_PROVIDER_TIMEOUT <= 0:
        LOCAL_PROVIDER_TIMEOUT = 120.0
except ValueError:
    LOCAL_PROVIDER_TIMEOUT = 120.0

# Suara bicara Arona (TTS) menyala/mati. Diubah lewat tombol 🔊/🔇 di Chat
# (disimpan ke .env oleh SettingsService.save_speech_enabled). Default: nyala.
# Nilai "0/false/no/off" = mati; selain itu nyala.
SPEECH_ENABLED = os.getenv("ARONA_SPEECH_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")

# v4.0 — Inisiatif otonom Arona (pesan yang dimulai Arona sendiri) menyala/mati.
# Diubah lewat tombol di Chat (disimpan ke .env oleh
# SettingsService.save_initiative_enabled), TERPISAH dari ARONA_SPEECH_ENABLED
# (yang hanya membisukan suara). Default: nyala. "0/false/no/off" = mati.
INITIATIVE_ENABLED = os.getenv("ARONA_INITIATIVE_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")

# v4.7 — Panel avatar 2D PNG di jendela utama menyala/mati (toggle di Settings,
# disimpan ke .env oleh SettingsService.save_avatar_panel_enabled). Default:
# nyala; panel tetap tersembunyi otomatis bila belum ada PNG valid.
# "0/false/no/off" = mati.
# v4.12 — mode persona jahil/teasing: opt-in, default MATI. Hanya "true"/"1"/"yes"/"on" yang menyalakan; kosong/rusak -> False.
PLAYFUL_MODE_ENABLED = os.getenv("ARONA_PLAYFUL_MODE_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
NSFW_MODE_ENABLED = os.getenv("ARONA_NSFW_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
AVATAR_PANEL_ENABLED = os.getenv("ARONA_AVATAR_PANEL_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")

# v4.9 — Posisi (x, y) & skala window avatar terakhir (ditulis ke .env oleh
# SettingsService.save_avatar_window_geometry; debounced). Nilai kosong / bukan
# angka -> None / 1.0 (window memakai penempatan default kanan-bawah, skala 100%).
# Penjepitan ke layar aktif & batas skala dilakukan di ui/avatar_window.py.
def _optional_int(raw):
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(value)


def _float_or_default(raw, default):
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if value != value or value in (float("inf"), float("-inf")):
        return default
    return value


AVATAR_WINDOW_X = _optional_int(os.getenv("ARONA_AVATAR_WINDOW_X"))
AVATAR_WINDOW_Y = _optional_int(os.getenv("ARONA_AVATAR_WINDOW_Y"))
AVATAR_WINDOW_SCALE = _float_or_default(os.getenv("ARONA_AVATAR_WINDOW_SCALE"), 1.0)

# v4.1 — Cross-Session Continuity (episode memory) menyala/mati. Default:
# nyala. "0/false/no/off" = mati: tidak ada episode yang dicatat maupun
# disuntik ke konteks (tabel session_episodes tetap ada tapi tidak disentuh).
CROSS_SESSION_ENABLED = os.getenv("ARONA_CROSS_SESSION_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")

# v4.2 — Safe Desktop Automation menyala/mati (kill switch). Default: nyala.
# "0/false/no/off" = mati: aturan proposal aksi TIDAK disuntik ke prompt dan
# tag [ACTION_PROPOSAL: ...] yang tersasar diabaikan (tidak pernah dieksekusi).
AUTOMATION_ENABLED = os.getenv("ARONA_AUTOMATION_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")

# v4.2 — Tambahan aplikasi allowlist, format `kunci:executable,kunci:executable`
# (mis. `code:code,wt:wt.exe`). Di-parse & divalidasi oleh
# automation.policy.parse_allowed_apps (entri tak valid dilewati).
AUTOMATION_ALLOWED_APPS_RAW = os.getenv("ARONA_ALLOWED_APPS", "")

# v4.4 — Workspace TAMBAHAN untuk read_file/list_dir (path absolut folder dipisah
# `;` atau `,`, mis. `D:\Projects\LeadEstate;D:\Notes`). Root proyek Arona selalu
# jadi workspace utama. Entri tak valid/folder sistem dilewati dengan peringatan oleh
# automation.policy.parse_allowed_workspaces.
AUTOMATION_ALLOWED_WORKSPACES_RAW = os.getenv("ARONA_ALLOWED_WORKSPACES", "")

# Batas jumlah token yang boleh di-generate Local untuk CHAT UTAMA. Sebelumnya
# TIDAK ADA batas: saat model 8B jatuh ke loop pengulangan (log LM Studio
# 2026-10-16: 2.629 token berulang), generasi jalan terus sampai timeout 120s
# lalu aplikasi memutus koneksi -> "Local model server tidak merespons".
# 1024 token ~ 40 detik di ~25 t/s, aman di bawah timeout. Atur lewat .env;
# 0 = tanpa batas (perilaku lama). Nilai tak valid -> default.
try:
    LOCAL_PROVIDER_MAX_TOKENS = int(os.getenv("LOCAL_PROVIDER_MAX_TOKENS", "1024"))
except ValueError:
    LOCAL_PROVIDER_MAX_TOKENS = 1024

# v2.2 — Local Memory Extraction: provider Memory Extraction adalah KEPUTUSAN
# TERPISAH dari AI_PROVIDER (§27: "Language Provider = Local" TIDAK otomatis
# berarti "Memory Provider = Local"). Default TETAP "gemini" (BUKAN ikut
# default AI_PROVIDER="local") — beda dengan AI_PROVIDER yang defaultnya
# dipindah ke "local" di v2.0 Step 9 SETELAH Full Regression selesai &
# dikonfirmasi Teacher lewat testing nyata. Belum ada siklus konfirmasi yang
# sama untuk kualitas ekstraksi Local (v2.2 §26: "final default choice...
# must be based on extraction quality/reliability testing" — testing itu
# baru bisa terjadi di mesin Teacher sungguhan, dengan LM Studio live).
# Sampai itu terjadi & dikonfirmasi, default aman = provider yang sudah
# v2.1-verified (Gemini). "gemini" (default) | "local".
#
# TIDAK ADA LOCAL_MEMORY_MODEL_NAME/LOCAL_MEMORY_BASE_URL terpisah (§20/§30)
# — Local Memory Extraction SENGAJA reuse LOCAL_PROVIDER_MODEL_NAME/
# LOCAL_PROVIDER_BASE_URL yang sama dipakai chat utama. §20 eksplisit:
# "The first implementation should NOT create a second LM Studio process
# automatically" — jadi kalau Memory Provider=local, dia bicara ke SERVER &
# MODEL LM Studio YANG SAMA dengan chat (kalau Language Provider juga local),
# bukan instance kedua.
MEMORY_PROVIDER = os.getenv("MEMORY_PROVIDER", "gemini").strip().lower()

# v2.3 — Local Vision: KEPUTUSAN TERPISAH lagi dari AI_PROVIDER dan
# MEMORY_PROVIDER (§6: Language/Memory/Vision masing-masing provider policy
# sendiri-sendiri, tidak ada yang otomatis mengikuti yang lain). Default
# TETAP "gemini" dengan alasan PERSIS SAMA seperti MEMORY_PROVIDER di atas —
# belum ada siklus validasi kualitas Local Vision yang selesai & dikonfirmasi
# Teacher (v2.3 §6: "Perubahan Local menjadi default hanya boleh dilakukan
# setelah validasi kualitas Local Vision selesai. Jangan mengubah default
# hanya karena provider Local sudah tersedia."). "gemini" (default) | "local".
#
# TIDAK ADA LOCAL_VISION_MODEL_NAME/LOCAL_VISION_BASE_URL terpisah (§7) —
# Local Vision SENGAJA reuse LOCAL_PROVIDER_MODEL_NAME/LOCAL_PROVIDER_BASE_URL
# yang sama dipakai chat & Memory Extraction Local — audit kode (vision/
# local_image_analyzer.py) tidak menemukan kebutuhan teknis nyata untuk
# konfigurasi terpisah (§7: "kecuali audit kode membuktikan pemisahan
# tersebut benar-benar diperlukan" — tidak terbukti perlu).
VISION_PROVIDER = os.getenv("VISION_PROVIDER", "gemini").strip().lower()

# v2.6 Phase 6 — Context Budget. SENGAJA default None (TIDAK ADA BATAS,
# perilaku identik sebelum v2.6) — angka batas TIDAK ditebak di sini,
# menunggu Teacher melihat baseline nyata lewat Developer Dashboard
# (v2.6 Phase 10, section "Context") lalu memutuskan sendiri lewat .env
# kalau memang diperlukan. Kosong/tidak di-set = unbounded (default).
_raw_history_limit = os.getenv("CONVERSATION_HISTORY_MAX_MESSAGES", "").strip()
CONVERSATION_HISTORY_MAX_MESSAGES = int(_raw_history_limit) if _raw_history_limit.isdigit() else None