from __future__ import annotations

APP_NAME = "Arona"
VERSION = "4.12.0"
MODEL_NAME = "gemini-3.6-flash"
TTS_MODEL_NAME = "gemini-2.5-flash-preview-tts"
TTS_VOICE_NAME = "Zephyr"
STT_MODEL_SIZE = "medium"
EPHEMERAL_CONTEXT_MEMORY_LIMIT = 10

# v3.4 Phase 5/9 (Candidate Selection / Context Budget) — jumlah kandidat
# MENTAH yang dikumpulkan dari `search_memory()` SEBELUM diranking &
# dipangkas ke `EPHEMERAL_CONTEXT_MEMORY_LIMIT`. Dibuat lebih besar dari
# limit final SENGAJA — supaya ranking punya cukup bahan untuk memilih
# kandidat TERKUAT, bukan cuma kandidat yang KEBETULAN ditemukan duluan
# (insertion-order lama, sebelum v3.4). TIDAK mengubah limit FINAL yang
# sampai ke LLM (tetap `EPHEMERAL_CONTEXT_MEMORY_LIMIT`, kontrak eksternal
# tidak berubah) — cuma memperluas kolam kandidat di tahap SEBELUM
# dipangkas.
MEMORY_CANDIDATE_POOL_LIMIT = 30

# v4.0 — Streaming. Timeout LocalProvider.stream(): `read` memakai
# LOCAL_PROVIDER_TIMEOUT (config/settings.py) dan berarti JEDA DIAM antar
# potongan data (idle), BUKAN total durasi generasi. Tiga nilai lain
# bersifat teknis (koneksi ke localhost), bukan tuning performa.
LOCAL_STREAM_CONNECT_TIMEOUT_SECONDS = 10.0
LOCAL_STREAM_WRITE_TIMEOUT_SECONDS = 30.0
LOCAL_STREAM_POOL_TIMEOUT_SECONDS = 10.0

# v4.0 — ChatWorker menggabungkan potongan teks yang datang sangat rapat
# (Gemini bisa mengirim banyak potongan per detik) agar GUI thread tidak
# dibanjiri setLayout/setText. Flush dilakukan saat potongan datang (bukan
# timer) dan sisa buffer selalu di-flush di akhir stream.
STREAM_UI_FLUSH_INTERVAL_SECONDS = 0.05

# v4.1 — Cross-Session Continuity & Episode Memory. Semua batas di sini
# (jumlah episode, TTL, panjang karakter, timeout) ditetapkan spec v4.1 §7;
# TIDAK diukur/di-tuning di mesin Teacher.
CROSS_SESSION_EPISODE_LIMIT = 2            # maks episode yang disuntik ke konteks
CROSS_SESSION_EPISODE_TTL_DAYS = 7         # episode lebih tua dari ini tidak disuntik
CROSS_SESSION_MIN_MESSAGES = 4             # sesi < 4 pesan (<2 pertukaran) tidak dicatat
CROSS_SESSION_EPISODE_MAX_CHARS = 600      # batas karakter ringkasan per episode
CROSS_SESSION_SUMMARY_TIMEOUT_SECONDS = 8.0  # batas tunggu LLM saat finalisasi sesi
# Pilihan implementasi (BUKAN angka spec): episode hanya disuntik saat sesi
# berjalan masih pendek (riwayat <= nilai ini, termasuk pesan Teacher yang
# sedang diproses). Sesi panjang sudah punya konteks sendiri di Conversation;
# menyuntik ringkasan lama di sana hanya memboroskan token (v3.9 budget).
CROSS_SESSION_INJECT_MAX_HISTORY_MESSAGES = 6
# Batas retensi baris di tabel session_episodes (hanya tabel itu): yang
# terbaru dipertahankan, sisanya dihapus saat menyimpan episode baru.
CROSS_SESSION_EPISODE_RETENTION_MAX_ROWS = 50
# Batas ukuran prompt ringkasan (konteks Local hanya 8.192 token per slot).
CROSS_SESSION_PROMPT_MAX_MESSAGES = 12
CROSS_SESSION_PROMPT_MESSAGE_MAX_CHARS = 300
CROSS_SESSION_MAX_TOPICS = 5

# ---------------------------------------------------------------------------
# v4.2 — Safe Desktop Automation (automation/). SEMUA aksi OS hanya lewat
# allowlist deterministik + konfirmasi eksplisit Teacher di GUI.
# ---------------------------------------------------------------------------
AUTOMATION_ENABLED_DEFAULT = True
AUTOMATION_COMMAND_TIMEOUT_SECONDS = 10.0   # batas waktu run_safe_command
AUTOMATION_MAX_CLIPBOARD_CHARS = 4000       # batas teks clipboard_write (& tampilan clipboard_read)
AUTOMATION_MAX_URL_CHARS = 2048
AUTOMATION_MAX_OUTPUT_CHARS = 2000          # output perintah yang ditampilkan ke chat
AUTOMATION_MAX_REASON_CHARS = 200           # alasan dari LLM yang ditampilkan di kartu konfirmasi
AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS = 800   # v4.3: batas output aksi yang dicatat ke Conversation

# v4.4 — Inspeksi workspace BACA-SAJA (read_file / list_dir).
AUTOMATION_READ_FILE_MAX_CHARS = 2400       # batas isi file/listing (termasuk penanda) yang ditampilkan & dicatat ke Conversation
AUTOMATION_READ_FILE_MAX_BYTES = 65536      # batas byte yang dibaca dari disk sebelum didekode
# v4.6 — rentang baris read_file. Untuk mencapai baris di tengah/akhir file besar, executor
# MEMINDAI (tanpa menyimpan) hingga batas ini; bagian yang didekode & ditampilkan tetap dibatasi
# AUTOMATION_READ_FILE_MAX_BYTES / MAX_CHARS. Set sama dengan MAX_BYTES = perilaku "hanya 64 KB pertama".
AUTOMATION_READ_SCAN_MAX_BYTES = 1048576
AUTOMATION_MAX_LINE_NUMBER = 10_000_000     # batas wajar nomor baris yang diterima policy
AUTOMATION_LIST_DIR_MAX_ENTRIES = 50        # batas entri list_dir
AUTOMATION_READ_TRUNCATION_MARKER = "... [isi file dipotong]"

# Nama file yang SELALU ditolak walau ada di dalam workspace (huruf kecil).
# Cocok persis ATAU diawali salah satu AUTOMATION_SENSITIVE_NAME_PREFIXES.
AUTOMATION_SENSITIVE_FILENAMES: tuple[str, ...] = (
    "vtube_token.json", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc", ".npmrc", ".pypirc",
)
AUTOMATION_SENSITIVE_NAME_PREFIXES: tuple[str, ...] = (".env", "credentials", "secret", "id_rsa", "id_ed25519")
# Ekstensi rahasia/database (juga varian `-wal`/`-shm`/`-journal` untuk SQLite).
AUTOMATION_SENSITIVE_EXTENSIONS: tuple[str, ...] = (
    ".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx", ".crt", ".cer", ".keystore", ".jks",
)
AUTOMATION_SENSITIVE_DB_SUFFIXES: tuple[str, ...] = ("-wal", "-shm", "-journal")
# Komponen path yang menolak SELURUH isinya (mis. `.git/config`).
AUTOMATION_SENSITIVE_DIRNAMES: tuple[str, ...] = (".git", ".ssh", ".gnupg", ".aws")
# Ekstensi biner: ditolak tanpa membuka file.
AUTOMATION_BINARY_EXTENSIONS: tuple[str, ...] = (
    ".exe", ".dll", ".so", ".dylib", ".pyc", ".pyo", ".pyd", ".zip", ".7z", ".rar", ".gz", ".tar", ".bz2", ".xz",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".wav", ".mp3", ".mp4", ".mkv", ".avi", ".ogg", ".flac",
    ".pdf", ".docx", ".xlsx", ".pptx", ".ttf", ".otf", ".woff", ".woff2", ".bin", ".dat", ".onnx", ".gguf", ".safetensors",
    ".pt", ".pth", ".npy", ".npz", ".whl", ".jar", ".class", ".o", ".obj", ".lib",
)

# Nama aplikasi (huruf kecil) -> executable. Tambahan lewat .env
# `ARONA_ALLOWED_APPS=code:code,wt:wt.exe`. Path/executable lain dari output
# LLM DITOLAK kecuali dipetakan di sini.
AUTOMATION_DEFAULT_ALLOWED_APPS: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
}

# Interpreter/shell yang TIDAK PERNAH boleh jadi target open_app, bahkan bila
# Teacher tak sengaja memetakannya di .env (shell=False + tanpa shell bebas).
AUTOMATION_FORBIDDEN_EXECUTABLES: tuple[str, ...] = (
    "cmd", "powershell", "pwsh", "bash", "sh", "zsh", "wsl",
    "wscript", "cscript", "mshta", "rundll32", "regsvr32",
)

# Perintah baca-saja yang boleh lewat run_safe_command: argv HARUS persis
# sama dengan salah satu tuple ini (tanpa argumen tambahan/pola bebas).
AUTOMATION_ALLOWED_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("git", "status"),
    ("git", "status", "--short"),
    ("git", "branch"),
    ("git", "diff", "--stat"),
    ("git", "log", "-n", "5"),
    ("python", "--version"),
)

# Akar sistem yang tak boleh dibuka lewat open_folder. Dicocokkan pada SEMUA
# huruf drive (C:, D:, ...) dan sebagai prefix (subfolder ikut ditolak).
AUTOMATION_BLOCKED_SYSTEM_PATHS: tuple[str, ...] = (
    "/windows",
    "/program files",
    "/program files (x86)",
    "/programdata",
)
# Akar POSIX yang ditolak (jaga-jaga bila dijalankan di non-Windows).
AUTOMATION_BLOCKED_POSIX_PATHS: tuple[str, ...] = (
    "/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/dev", "/proc", "/sys", "/lib",
)

LOG_DIR = "logs"
LOG_FILE = "app.log"
LOG_LEVEL = "INFO"
LOG_ROTATION = "1 MB"
LOG_RETENTION = "7 days"

VTUBE_STUDIO_URL = "ws://localhost:8001"
VTUBE_PLUGIN_NAME = "Arona Companion"
VTUBE_PLUGIN_DEVELOPER = "Kepin"
VTUBE_TOKEN_PATH = "config/vtube_token.json"
VTUBE_MODEL_CONFIG_PATH = "config/vtube_model_config.json"
VTUBE_RECONNECT_INTERVAL = 5.0
# v4.5 — batas tunggu balasan VTube Studio per request (detik). VTS yang menggantung
# tidak boleh membekukan loop avatar / lip-sync selamanya.
VTUBE_REQUEST_TIMEOUT_SECONDS = 5.0

LIPSYNC_WINDOW_MS = 50
LIPSYNC_SILENCE_THRESHOLD = 0.05
LIPSYNC_GAIN = 1.4

IDLE_BLINK_MIN_INTERVAL = 4.0
IDLE_BLINK_MAX_INTERVAL = 9.0
IDLE_BLINK_DURATION = 0.15
IDLE_DOUBLE_BLINK_CHANCE = 0.1
IDLE_BREATHING_CYCLE_SECONDS = 4.0
IDLE_BREATHING_AMPLITUDE = 0.5

# v4.7 — Panel avatar 2D PNG bawaan aplikasi (tanpa VTube Studio). Sprite milik
# Teacher: assets/avatar/<ekspresi>_closed.png & <ekspresi>_open.png.
AVATAR_PANEL_ENABLED_DEFAULT = True
PLAYFUL_MODE_ENABLED_DEFAULT = False   # v4.12 — mode persona jahil (opt-in, default MATI)
NSFW_MODE_ENABLED_DEFAULT = False      # v4.12+ — mode persona dewasa NSFW 18+ (opt-in, default MATI)
AVATAR_ASSETS_DIR = "assets/avatar"
AVATAR_MOUTH_OPEN_THRESHOLD = 0.25   # nilai MouthOpen >= ini -> sprite *_open
AVATAR_IDLE_INTERVAL_MS = 60         # interval QTimer gerak idle panel
AVATAR_IDLE_BOB_PIXELS = 4           # amplitudo naik-turun (+-px)
AVATAR_BLINK_MIN_SECONDS = 3.0
AVATAR_BLINK_MAX_SECONDS = 6.0
AVATAR_BLINK_DURATION_SECONDS = 0.15
AVATAR_WINDOW_WIDTH = 300            # v4.8 — window avatar terpisah (px)
AVATAR_WINDOW_HEIGHT = 440
AVATAR_WINDOW_MARGIN = 24            # jarak awal dari pojok kanan-bawah layar
# v4.9 — window avatar bisa diubah ukuran (rasio 300:440 terkunci) & posisi/skalanya diingat.
AVATAR_WINDOW_MIN_SCALE = 0.50       # 150x220
AVATAR_WINDOW_MAX_SCALE = 2.00       # 600x880
AVATAR_WINDOW_SCALE_STEP = 0.10      # per 1 klik roda mouse (120 satuan delta)
AVATAR_RESIZE_GRIP_SIZE = 18         # sisi persegi pojok kanan-bawah (px) untuk tarik-ubah-ukuran
AVATAR_SIZE_SLIDER_STEP_PERCENT = 5   # v4.10 — langkah slider ukuran avatar di Settings (%)
MEMORY_BACKUP_DIR = "database/backups"   # v4.10 — cadangan otomatis sebelum 'Delete all memories'
MEMORY_CLEAR_CONFIRM_WORD = "HAPUS"      # v4.10 — kata yang harus diketik untuk mengonfirmasi hapus-semua
AVATAR_PERSIST_DEBOUNCE_MS = 350     # jeda sebelum posisi/skala ditulis ke .env
AVATAR_MIN_VISIBLE_PX = 60           # minimal bagian window yang harus terlihat di sebuah layar
AVATAR_SIZE_PRESETS = (("Kecil (75%)", 0.75), ("Normal (100%)", 1.0), ("Besar (135%)", 1.35))
AVATAR_ENERGY_SLEEPY_MAX = 20        # energi <= ini -> ekspresi sleepy (sama dgn aturan mood v0.6)

VISION_MODEL_NAME = "gemini-3.6-flash"
VISION_DEFAULT_TTL = 30.0
# v1.5.2 §10/§45: konstanta runtime statis, BUKAN field Settings yang bisa
# diedit — spec eksplisit melarang bikin VisionIntervalConfig baru hanya
# demi GUI di milestone ini.
VISION_AUTO_INTERVAL = 30.0

ROUTINE_TIMEZONE = "Asia/Jakarta"

INITIATIVE_THRESHOLD = 50.0
INITIATIVE_MAX_PER_HOUR = 3
INITIATIVE_MAX_PER_DAY = 10
INITIATIVE_COOLDOWN_MINUTES = 45.0