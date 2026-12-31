# ARONA AI COMPANION — HANDOFF CONTEXT (untuk chat baru)

> Dokumen ini + `.zip` proyek = semua yang dibutuhkan chat baru. Baca bagian 0–3 dulu; sisanya referensi.
> Terakhir diperbarui: setelah milestone **v4.12.0** (mode persona jahil non-seksual + ekspresi `naughty`; sebelumnya v4.11.0 mode perkenalan / curiosity onboarding saat memori kosong & setelah wipe; sebelumnya v4.10.0 (slider ukuran avatar di Settings + tombol Delete all memories dengan cadangan; sebelumnya v4.9.0 window avatar bisa diubah ukuran & diingat posisinya, v4.8.0 Avatar sebagai window terpisah, v4.7.0 Built-In 2D PNG Avatar Panel & Expression Alignment, v4.6.0 Documentation Sync & Read-File Line Range QoL). Bahasa komunikasi dengan user: **Bahasa Indonesia santai**.

---

## 0. Cara memakai dokumen ini

Di chat baru, user akan memberi: (1) `.zip` proyek terbaru, (2) dokumen ini, (3) kadang spec milestone berikutnya dari PM.
Langkah pertama chat baru:

1. Ekstrak zip ke `/home/claude/<nama>` (**sandbox bisa ter-reset di tengah chat** → simpan zip asli di tempat aman supaya bisa diekstrak ulang; bila zip tak memuat semua perubahan terbaru, rekonstruksi dari zip asli + file hasil tiap milestone di `/mnt/user-data/outputs/`).
2. Verifikasi zip sudah memuat pekerjaan terbaru (perintah di §9).
3. Jangan mengaudit ulang hal yang sudah selesai (§5–§6). Fokus ke permintaan baru atau daftar terbuka (§8).
4. Sejarah lengkap v0.1 → v3.10 ada di `docs/CLAUDE-CONTEXT_DESIGN-SPEC_VERSION/` dan `docs/audit-changelog/`; gaya kode di `CODE_STYLE.md`; checklist rilis lama di `V1.0_AUDIT_CHECKLIST.md`. Laporan eksekusi v4.x: `V4.0`…`V4.8_EXECUTION_REPORT.md` (bila ikut dikirim user).

---

## 1. Peran dan cara kerja

| Pihak | Peran |
|---|---|
| **User** ("Teacher", nama panggilan di memory: *Kepin-sensei*) | Pemilik proyek, penguji manual `main_gui.py` di Windows |
| **Gemini** | Project Manager: menulis spec milestone (mis. `V4.6_QOL_WORKSPACE_RANGE_DOCS_SYNC_DESIGN_SPEC.md`) dan prompt kerja |
| **Claude** (kamu) | Programmer: audit, implementasi, tes, laporan |

**Alur wajib tiap milestone (sudah disepakati):**
1. Baca handoff ini + spec milestone; ekstrak zip proyek ke `/home/claude/arona`, simpan zip asli untuk cadangan.
2. **Phase 0 = audit TANPA mengubah kode**; buktikan temuan dengan membaca/menjalankan kode, bukan menebak. Bila perilaku sudah benar, milestone boleh PASS tanpa perubahan kode.
3. Ikuti "Exact Execution Order" di spec; jaga Architecture Freeze & Hard Boundaries; implementasi minimal.
4. Tulis tes baru yang **hermetik** (DB/workspace sementara, OS/mic/audio/WebSocket di-mock, `.env` mesin tidak boleh mempengaruhi hasil), jalankan *mutation check* untuk perilaku keamanan, lalu regresi penuh + `py_compile`/import check.
5. Tulis `V4.x_EXECUTION_REPORT.md` (butir wajib dari spec). **Checklist manual `main_gui.py` selalu ditandai NOT YET VERIFIED** sampai Teacher melapor; jangan pernah menyatakan lulus uji GUI/hardware sendiri.
6. **Kirim hanya file yang berubah/baru (struktur folder asli), BUKAN `.zip`**, ke `/mnt/user-data/outputs/`; jangan sertakan `.env`, `database/memory.db`, `config/vtube_token.json`. Sebutkan ke Teacher file apa saja beserta tujuan foldernya.
7. Jangan menulis tes tautologi (`or True`) dan jangan menyebut sesuatu "terverifikasi" bila hanya di-compile. Bedakan *terbukti* / *dugaan* / *tidak bisa diverifikasi offline*.

---

## 2. Ringkasan proyek

Desktop AI companion terinspirasi Arona (Blue Archive). Python 3.13, PySide6 (GUI), Google Gemini **atau** LM Studio lokal (OpenAI-compatible), Whisper (STT, CPU int8), Gemini TTS, VTube Studio (Live2D), SQLite (memory).
Fokus proyek: arsitektur modular & maintainable, bukan sekadar membungkus LLM.

**Peta subsystem** (satu folder = satu subsystem):

| Folder | Isi |
|---|---|
| `ai/` | `companion.py` (**satu-satunya orchestrator**: `chat`, `chat_stream`, finalisasi giliran, aksi desktop), `context_builder.py`, `prompt_builder.py`, `memory_extractor.py`, `memory_ranking.py`, `episode_memory.py` (ringkasan sesi), modul evidence (`reference_signals.py`, `temporal_signals.py`, `response_calibration.py`, `conversation_feedback.py`), `providers/` (`base.py`, `gemini_provider.py`, `local_provider.py`, `factory.py`) |
| `automation/` | **Otomasi desktop aman (v4.2–v4.6), bebas Qt/LLM**: `action_types.py`, `parser.py`, `policy.py`, `intent.py`, `executor.py` |
| `behavior/` | Emotion, mood, relationship, energy, internal state (frozen dataclass) |
| `vision/` | Screen capture + analyzer (Gemini/Local), mode OFF/MANUAL/AUTO |
| `routine/`, `initiative/` | Jadwal rutin dan keputusan Arona memulai obrolan (decision-only) |
| `speech/` | `voice_manager.py`, `tts.py`, `whisper.py`, `recorder.py`, `player.py` |
| `avatar/` | VTube Studio: `vtube.py`, `avatar_manager.py`, `lipsync.py`, `expression.py` (+ pemetaan Emotion/Mood → Expression, v4.7), `parameter_mapper.py`, idle/blink/breathing; **`sprite_resolver.py`** (pemilih sprite PNG murni, v4.7) |
| `database/` | `memory_manager.py`, `memory.db` (**data asli user — jangan diubah/ditimpa**) |
| `ui/` | Semua kode Qt: `window.py`, `chat.py` (ChatArea streaming + `ActionConfirmCard`), `chat_worker.py`, `voice_worker.py`, `action_worker.py`, `avatar_worker.py`, `avatar_panel.py` (perender sprite PNG v4.7), `avatar_window.py` (window avatar TERPISAH v4.8; resize + simpan posisi v4.9), `theme.py`, halaman Memory/Voice/Avatar/Vision/Routine/Settings |
| `developer/` | Developer Dashboard/debug snapshot |
| `prompts/` | `identity.txt`, `personality.txt`, `behavior.txt`, `halo.txt`, `relationship.txt`, `speaking_style.txt`, `system_rules.txt`, `automation_rules.txt` (aturan aksi desktop, disuntik hanya bila relevan) |
| `config/` | `constants.py` (semua angka/konfigurasi, `VERSION`), `settings.py` (env), `logger.py`, `vtube_model_config.json` |

Entry point GUI: `main_gui.py`. Chat CLI: `main.py`.

---

## 3. Aturan arsitektur (tidak boleh dilanggar)

- `Companion` = satu-satunya orchestrator; LLM (Gemini/Local) = satu-satunya penghasil bahasa. `speech/`, `avatar/`, `ui/`, `automation/` tidak merakit prompt, tidak query memory, dan (kecuali `automation/executor.py` setelah konfirmasi) tidak menyentuh OS.
- `ContextBuilder` = satu-satunya perakit ephemeral context; `PromptBuilder` = satu-satunya perakit system prompt; keduanya tidak saling tahu.
- Evidence modules **melaporkan sinyal**, tidak menulis balasan, **tidak punya akses tulis ke memory**.
- Subsystem independen. **Qt hanya di `ui/`**; `automation/` tidak boleh mengimpor PySide6/`ui`.
- Alur chat normal dan **autonomous** dipisah (`_build_contents` vs `_build_autonomous_contents`); autonomous tidak pernah menerima aturan/eksekusi aksi desktop.
- Presedensi konteks deterministik dan **independen provider** (Local & Gemini memakai logika yang sama).
- Tanpa embedding/vector DB/LLM kedua/tabel SQLite baru kecuali spec mengizinkan. `CONVERSATION_HISTORY_MAX_MESSAGES` tetap `None`.
- Gaya kode: type hints publik, `from __future__ import annotations`, logging `loguru` (`{}`), konstanta di `config/constants.py`, **jangan definisi method kembar**, state = `@dataclass(frozen=True)`, tanpa bare `except`.

**Urutan konteks ke LLM** (`Companion._build_contents`): system prompt → ephemeral context (waktu, Temporal, Response Calibration, dst.) → blok **[Konteks memori]** (berlabel "bukan pesan langsung dari Teacher") → episode sesi sebelumnya (v4.1, bila ada) → riwayat percakapan (pesan Teacher saat ini paling akhir) → note Reference v3.3 & Feedback v3.7.

---

## 4. Konfigurasi dan lingkungan user

`.env` (jangan di-commit/dibagikan). Variabel yang dibaca `config/settings.py`:

| Variabel | Fungsi |
|---|---|
| `GEMINI_API_KEY` | Kunci Gemini (chat/TTS/vision bila provider `gemini`) |
| `AI_PROVIDER`, `MEMORY_PROVIDER`, `VISION_PROVIDER` | `gemini` atau `local` per fungsi |
| `LOCAL_PROVIDER_BASE_URL` | default `http://localhost:1234/v1` |
| `LOCAL_PROVIDER_MODEL_NAME` | mis. `qwen3-vl-8b` |
| `LOCAL_PROVIDER_TIMEOUT` | default 120; pada streaming = **jeda diam antar potongan** (idle), bukan total durasi |
| `LOCAL_PROVIDER_MAX_TOKENS` | default 1024, `0` = tanpa batas |
| `ARONA_SPEECH_ENABLED` | suara nyala/mati (tombol 🔊/🔇 menulis ke sini) |
| `ARONA_INITIATIVE_ENABLED` | pesan inisiatif Arona (tombol di GUI) |
| `ARONA_CROSS_SESSION_ENABLED` | ringkasan episode antar-sesi (v4.1) |
| `ARONA_PLAYFUL_MODE_ENABLED` | mode persona jahil/teasing NON-seksual (v4.12; default mati; toggle Settings menulis ke sini & berlaku langsung) |
| `ARONA_AVATAR_PANEL_ENABLED` | avatar PNG bawaan (v4.7 panel; v4.8 window terpisah; default nyala; toggle di Settings menulis ke sini) |
| `ARONA_AVATAR_WINDOW_X` / `ARONA_AVATAR_WINDOW_Y` | posisi terakhir window avatar (v4.9; ditulis otomatis, debounced; kosong/rusak = pojok kanan-bawah; dijepit ke layar aktif saat dimuat) |
| `ARONA_AVATAR_WINDOW_SCALE` | skala terakhir window avatar (v4.9; 0.50–2.00, default 1.0 = 300×440; di luar batas dijepit) |
| `ARONA_AUTOMATION_ENABLED` | saklar otomasi desktop (v4.2+); mati = aturan tak disuntik, tag diabaikan |
| `ARONA_ALLOWED_APPS` | aplikasi tambahan `nama:exe` (pisah `,`/`;`); notepad, calc/calculator, explorer sudah bawaan |
| `ARONA_ALLOWED_WORKSPACES` | folder absolut tambahan untuk `read_file`/`list_dir` (pisah `;` atau `,`); folder proyek selalu workspace utama |
| `CONVERSATION_HISTORY_MAX_MESSAGES` | default `None` (sengaja tidak aktif) |

Catatan: `config/settings.py` memakai `load_dotenv(override=True)` → `.env` mesin bisa bocor ke tes; tes harus menambal flag di proses uji atau memakai subprocess bersih.

**Mesin user:** Windows, LM Studio, model `Qwen3-VL-8B-Instruct Q4_K_M`; chat, memory extraction, dan vision semuanya `local` (berbagi satu server). Model Gemini: lihat `MODEL_NAME`/`TTS_MODEL_NAME` di `config/constants.py`. VTube Studio dipakai dengan **model bawaan/default** (belum ada rig khusus Arona).

---

## 5. Sejarah milestone ringkas

v0.x–v2.x: fondasi (memory, voice, avatar, behavior, vision, routine, initiative, developer tools, GUI, migrasi Local). Seri v3: kualitas konteks (evidence-only, deterministik): v3.3 reference recall, v3.4 memory ranking, v3.5 temporal, v3.6 response calibration, v3.7 conversation feedback, v3.8 context-aware initiative, v3.9 context budget (measurement-first), v3.10 evidence consistency.

**Seri v4 (streaming, presence, aksi aman):**

| Versi | Isi |
|---|---|
| v4.0 | **Streaming real-time**: `LanguageModelProvider.stream()`, `Companion.chat_stream()` (finalisasi sekali setelah balasan lengkap; rollback bila putus), `LocalProvider` SSE dengan timeout idle, `ChatWorker` (throttle `STREAM_UI_FLUSH_INTERVAL_SECONDS`), `ChatArea` streaming bubble; tombol toggle inisiatif |
| v4.1 | **Cross-session continuity**: tabel `session_episodes` (additive), `finalize_session` idempoten (watermark), episode disuntik ke konteks (`CROSS_SESSION_*`), `/clear` non-blocking |
| v4.2 | **Otomasi desktop aman**: paket `automation/`, tag `[ACTION_PROPOSAL: {...}]`, `AutomationPolicy` (allowlist), guard niat (`automation/intent.py`), `ActionConfirmCard` (Jalankan/Tolak), `ActionWorker`, eksekusi single-use. *Zero Silent Execution* |
| v4.3 | **Action feedback**: hasil aksi dicatat ke `Conversation` sebagai `[Catatan sistem …]` (≤ `AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS`); netralisasi "Teacher" di pesan error suara |
| v4.4 (+4.4.1) | **Inspeksi workspace baca-saja**: `read_file`, `list_dir`; workspace containment (`resolve()` + `is_relative_to`), blocklist sensitif/biner, batas `AUTOMATION_READ_FILE_MAX_CHARS`=2400, `neutralize_action_markup`; v4.4.1 `cut_forged_note` membuang "[Catatan sistem" palsu buatan model |
| v4.5 | **Voice streaming & Live2D sync**: `VoiceManager.stop_recording_and_stream`, `VoiceStreamWorker`, bubble progresif dari suara, `ActionConfirmCard` untuk permintaan via suara, TTS sekali pada teks bersih; avatar model-agnostic (dedup ekspresi, hotkey hilang/VTS offline tanpa spam log, reset mulut ke 0.0, `stop_lipsync`) |
| v4.6 (4.6.0) | Rentang baris `read_file` (`start_line`/`end_line`) + sinkronisasi dokumentasi ini dan `README.md` |
| v4.12 (4.12.0) | **Mode persona jahil** (opt-in, default mati): `Companion.is_playful_mode_enabled()/set_playful_mode_enabled(bool)`; `_build_contents()` (chat normal saja, TIDAK PERNAH autonomous) menyuntik `prompts/playful_rules.txt` via `ai.personality.load_playful_rules()` SEBELUM riwayat (pesan Teacher tetap Content user terakhir; berkas hilang → ""). Isi = jahil/meledek manis, **tanpa seksual/vulgar** (kata "flirtatious" dari spec sengaja tidak diterapkan). `Expression.NAUGHTY` + `resolve_expression(..., playful_mode=False)`: hanya saat mode nyala, happy/excited/embarrassed→naughty, atau netral + isyarat tawa iseng (hehe/fufu/ciee/😏); sad/angry/worried/sleepy/thinking tidak ditimpa. Sprite `naughty_closed/open.png` opsional (fallback `neutral_*`). Settings: checkbox → `SettingsService.save_playful_mode_enabled` → sinyal `playful_mode_toggled` → `MainWindow._on_playful_mode_toggled`. AutomationPolicy/ActionConfirmCard tak berubah. |
| v4.11 (4.11.0) | **Curiosity onboarding**: `Companion.is_onboarding_active()` = `MemoryManager.count_active_memories() == 0` (baris status internal `__ARONA_*` yang ikut tersimpan di tabel `memories` TIDAK dihitung — tanpa pengecualian itu onboarding lulus sendiri setelah giliran pertama; gagal baca → False). Selama aktif: `_build_contents()` (chat normal saja; TIDAK PERNAH autonomous) menyuntik `prompts/onboarding_rules.txt` via `ai.personality.load_onboarding_rules()` (maks 1-2 pertanyaan ringan: panggilan, umur, hobi) dan `current_behavior_state()` mengembalikan SALINAN dengan mood `curious` bila mood netral (→ avatar `thinking`; state mesin tak diubah). Lulus otomatis saat satu fakta tersimpan (tanpa flag/tabel). Setelah *Delete all memories…* sukses: `MainWindow._reset_chat_after_memory_wipe()` = batalkan kartu aksi + `Companion.clear_history()` (tidak menghidupkan riwayat lama jadi episode: watermark sudah disetel `clear_memories`) + bersihkan bubble + segarkan ekspresi. Ekspresi awal saat start juga disegarkan (`_refresh_avatar_expression`). Satu jalur untuk Local & Gemini. |
| v4.10 (4.10.0) | Settings: slider *Avatar size* 50–200 % (langkah 5, dua arah dengan roda/pojok/preset lewat sinyal `AvatarWindow.scale_changed`), dan tombol **Delete all memories…** → `SettingsPage.clear_memory_requested` → `MainWindow._on_clear_memory_requested`: dialog wajib ketik `HAPUS` → `MemoryAdminService.backup_and_clear()` (`ui/memory_admin_service.py`; cadangan DULU lewat `Companion.backup_memories` → `MemoryManager.backup_to` ke `database/backups/memory_backup_<stempel>.db`; bila cadangan gagal TIDAK ada yang dihapus) → `Companion.clear_memories()` (tabel `memories` + `session_episodes`) → halaman Memory `refresh()`. `MemoryService` & `ui/memory.py` TETAP read-only (dijaga tes v4.3 T06 + v4.10 T07). Tes v4.7: `dispose()` menunggu QThread (rapikan pesan penutupan). |
| v4.9 (4.9.0) | Window avatar **bisa diubah ukuran** (rasio `300:440` terkunci, skala 0.50–2.00) lewat roda mouse, tarik pojok kanan-bawah (penanda hanya muncul saat hover), dan menu klik-kanan (`Kecil (75%)`/`Normal (100%)`/`Besar (135%)`/`Reset posisi & ukuran`); posisi + skala disimpan ke `.env` (debounced 350 ms, di-flush saat `shutdown()`) dan posisi dijepit ke layar aktif saat dimuat. Helper murni di `avatar/window_geometry.py` |
| v4.8 | Avatar dipindah ke **window terpisah** (`ui/avatar_window.py`: frameless, transparan, selalu di atas, drag, klik-kanan sembunyikan); panel tertanam di Chat dihapus; toggle Settings tetap `ARONA_AVATAR_PANEL_ENABLED` |
| v4.7 | Panel avatar 2D PNG bawaan: `avatar/sprite_resolver.py` (murni, fallback `<ekspresi>_<mulut>` → `neutral_<mulut>` → `neutral_closed` → `None`, tahan berkas korup/0-byte, dedup), `ui/avatar_panel.py` di kolom kanan Chat (sembunyi otomatis bila mati/tanpa PNG valid, bob + kedip ringan, mulut dari sinyal `AvatarWorker.mouth_changed`, selalu kembali tertutup saat selesai/mute/error), toggle Settings `ARONA_AVATAR_PANEL_ENABLED`; `surprised→excited`, `proud→happy`; pemicu thinking/sleepy/worried; catatan blokir kebijakan lebih jelas |

---

## 6. Arsitektur v4.x (rujukan cepat)

**Alur giliran chat (teks):** `MainWindow` → `ChatWorker` (thread) → `Companion.chat_stream()` → provider (`generate()`/`stream()`) → `Companion._finalize_turn()` (riwayat, penjadwalan ekstraksi memory, resolusi aksi) → `result_ready(teks bersih)` + `action_outcome` → bubble final, TTS (SpeakWorker), reaksi avatar (sekali).

**Alur suara:** mic → `VoiceManager._stop_and_transcribe()` (STT) → `VoiceStreamWorker` memancarkan `transcribed_ready` → `chunk_received` (throttle) → `reply_ready(teks bersih)` → `action_outcome`; TTS dipanggil **sekali** di `VoiceManager._speak` pada teks bersih; kegagalan setelah transkrip → `stream_aborted` (bubble parsial diberi `[balasan terputus]`), sebelum transkrip → `error_occurred`. `VoiceWorker` lama + `stop_recording_and_respond()` dipertahankan untuk `VoicePage` dan tes lama.

**Alur aksi desktop:** model menulis tag di baris terakhir → `automation/parser.py` (toleran spasi/huruf) → `AutomationPolicy.validate` (allowlist, workspace, sensitif, biner, rentang baris) → guard niat (`looks_like_action_request`, `request_grounds_action`) → `TurnActionOutcome` → `ActionConfirmCard` → Teacher klik **Jalankan** → `Companion.execute_approved_action` → `ActionExecutor` (validasi ulang; satu-satunya yang menyentuh OS) → hasil dicatat ke Conversation. Jenis aksi (tetap 8): `open_url`, `open_folder`, `open_app`, `clipboard_read`, `clipboard_write`, `run_safe_command`, `read_file`, `list_dir`. Tidak ada aksi tulis/ubah/hapus.

**`read_file` (v4.4 + v4.6):**
- Tanpa rentang: baca dari baris 1; paling banyak `AUTOMATION_READ_FILE_MAX_BYTES`=65536 byte dari disk, keluaran ≤ `AUTOMATION_READ_FILE_MAX_CHARS`=2400 (termasuk penanda). Perilaku identik v4.4.
- Dengan rentang: tag memakai `"start_line"` dan/atau `"end_line"` (bilangan bulat ≥ 1, inklusif, 1-indexed) atau `"args": [start, end]`. `AutomationPolicy._validate_read_file` memvalidasi path **dulu** (workspace/sensitif/biner), lalu rentang (tolak bool, non-integer, `< 1`, `> AUTOMATION_MAX_LINE_NUMBER`, `end < start`). Hasil dinormalisasi ke `ActionProposal.args` (`("50","120")` / `("100",)`).
- `ActionExecutor._read_file_range` memindai per baris (tanpa menyimpan baris sebelum `start`) sampai `AUTOMATION_READ_SCAN_MAX_BYTES` (1 MiB, konstanta baru v4.6; setel = 65536 untuk perilaku "hanya 64 KB pertama"), memilih baris terpilih ≤ `MAX_BYTES`, NUL di mana pun = biner = ditolak, keluaran ≤ 2400 termasuk header `[nama: baris a–b (dari N)]`. `start` melewati akhir file → pesan informatif (bukan error). `_clean_text` melumpuhkan `[ACTION_PROPOSAL` dan `[Catatan sistem` pada isi file.
- Kartu konfirmasi menampilkan rentang (`ai/companion.py (baris 120–180)`) lewat `format_action_summary`.

**Keamanan (tidak boleh dilonggarkan):** nama sensitif (`.env`, `*.db`, token, kunci, `.git/*`) dan biner ditolak sebelum file dibuka; path di luar workspace (termasuk `..`, symlink keluar, UNC, folder sistem) ditolak; konfirmasi GUI selalu wajib; id aksi single-use; pesan baru membatalkan kartu yang menunggu.

**VTube Studio (model-agnostic):** `avatar/vtube.py` (`trigger_hotkey` mengembalikan `False` pada `APIError`; timeout `VTUBE_REQUEST_TIMEOUT_SECONDS`), `avatar/avatar_manager.py` (dedup ekspresi berurutan, cache hotkey yang tak ada di model, deteksi putus + sambung ulang, log VTS offline INFO sekali lalu DEBUG), `avatar/lipsync.py` (`stop()`, animasi baru menggantikan yang lama, mulut selalu berakhir 0.0). Mulut memakai parameter standar `MouthOpen` (`config/vtube_model_config.json`).

**Panel avatar PNG (v4.7):** sprite milik Teacher di `assets/avatar/` (`<ekspresi>_closed.png`/`_open.png`; ekspresi = 10 nilai `Expression`, termasuk `naughty` sejak v4.12 (hanya muncul saat mode jahil nyala); `icon-arona.jpg`/`icon-user.jpg` di folder yang sama adalah ikon chat, bukan sprite). `resolve_expression()` (di `avatar/expression.py`, murni): halo non-netral di balasan → emosi sesaat → energi ≤ 20 (`AVATAR_ENERGY_SLEEPY_MAX`) = sleepy → mood (sleepy/lonely→worried/curious,focused→thinking) → neutral. Saat menunggu balasan panel memakai `thinking`. Panel tidak bergantung pada status VTube Studio.

**Window avatar terpisah (v4.8):** `ui/avatar_window.py` membungkus `AvatarPanel`: window top-level tanpa bingkai, latar transparan, selalu di atas (`Qt.Tool | Frameless | StaysOnTop | DoesNotAcceptFocus`), tak memencuri fokus, tak mengakhiri aplikasi saat ditutup (`WA_QuitOnClose=False`). Tampil hanya bila jendela utama sudah tampil DAN panel aktif (menyala + ada PNG valid). Drag kiri = geser; klik kanan = "Sembunyikan" (sama dengan mematikan toggle Settings). Posisi awal pojok kanan-bawah layar (`AVATAR_WINDOW_*` di constants); posisi awal bisa dipulihkan dari `.env` sejak v4.9. Kolom avatar tertanam di halaman Chat v4.7 dihapus. Transparansi nyata butuh PNG ber-alpha (JPEG/PNG berlatar solid tampil sebagai kotak).

**Resize & persist window avatar (v4.9):** matematika murni (tanpa Qt) di `avatar/window_geometry.py` — `clamp_avatar_scale`, `compute_avatar_size` (= `(round(300*s), round(440*s))`, `s` dijepit 0.50–2.00), `clamp_window_position` (posisi dipertahankan bila ≥ `AVATAR_MIN_VISIBLE_PX`=60 px terlihat di salah satu layar; kalau tidak ditarik PENUH ke layar terdekat). `AvatarWindow` menerima `initial_pos`, `initial_scale`, `persist` (callback; `MainWindow` mengisinya dengan `SettingsService.save_avatar_window_geometry`, nilai awal dari `config.settings.AVATAR_WINDOW_X/Y/SCALE`). Tiga jalur resize: roda mouse (±0.10 per notch, jangkar bawah-tengah), tarik pojok kanan-bawah 18×18 px (jangkar kiri-atas; di luar pojok = geser), menu klik-kanan. Penanda pojok (`_ResizeGrip`) hanya tergambar saat hover. `AvatarPanel` tidak berubah (sudah menskalakan pixmap per ukuran). `AvatarPanel` dibuat transparan terhadap mouse supaya semua event langsung ke window. Simpan ke `.env` debounced (`AVATAR_PERSIST_DEBOUNCE_MS`=350) dan di-flush sinkron di `AvatarWindow.shutdown()` (dipanggil `_perform_cleanup`). Posisi yang dijepit saat dimuat TIDAK ditulis balik (monitor yang dicabut bisa kembali). Batas: ukuran hanya lewat 3 jalur itu (sejak v4.10 juga lewat slider di Settings), blink tetap squash.

---

## 7. Tes

Jalankan dari root proyek: `python3 <nama>.py` (GUI: `QT_QPA_PLATFORM=offscreen`; cetak `Total: N | Passed: P | Failed: M | Skipped: S`). Hasil di bawah = sandbox Linux (jumlah di Windows bisa berbeda karena tes yang di-skip per platform; mis. `test_v4_4_workspace_inspection.py` pernah 130 lulus + 2 skip di Windows Teacher).

| Tes | Total (sandbox) | Gagal |
|---|---|---|
| `test_v4_9_avatar_window_resize_persist.py` | 105 | 0 |
| `test_v4_10_settings_size_memory_clear.py` | 58 | 0 |
| `test_v4_11_curiosity_onboarding.py` | 61 | 0 |
| `test_v4_12_playful_persona_naughty_expression.py` | 65 | 0 |
| `test_v4_8_avatar_window.py` | 52 | 0 |
| `test_v4_7_avatar_panel.py` | 127 | 0 |
| `test_v4_6_qol_docs_sync.py` | 141 | 0 |
| `test_v4_5_voice_streaming_live2d.py` | 86 | 0 |
| `test_v4_4_workspace_inspection.py` | 140 | 0 |
| `test_v4_3_action_feedback_polish.py` | 58 | 0 |
| `test_v4_2_safe_desktop_automation.py` | 187 | 0 |
| `test_v4_1_cross_session_continuity.py` | 91 | 0 |
| `test_v4_0_streaming_presence.py` | 78 | 0 |
| `test_v3_10_evidence_consistency.py` | 31 | 0 |
| `test_v3_9_context_budget.py` | 16 | 0 |
| `test_v3_8_context_aware_initiative.py` | 24 | 0 |
| `test_v3_7_conversation_feedback.py` | 27 | 0 |
| `test_v3_6_response_calibration.py` | 24 | 0 |
| `test_v3_5_temporal_awareness.py` | 24 | 0 |
| `test_v3_4_memory_ranking.py` | 14 | 0 |
| `test_v3_3_reference_recall.py` | 24 | 0 |
| `test_address_memory.py` | 16 | 0 |
| `test_speech_toggle.py` | 8 | 0 |
| `test_local_max_tokens.py` | 3 | 0 |
| `test_gui_smoke.py` | 12 | 0 |

`test_memory_quality_validation`, `test_vision_quality_validation`, `test_phase*`, `test_microphone`, `test_local_provider`: butuh provider/hardware nyata — tidak dijalankan di sandbox.
Catatan: `test_v4_0_streaming_presence.py` pada salinan DB mentah dari zip bisa membuat tabel `session_episodes` (additive); pulihkan `database/memory.db` sandbox dari zip asli sebelum mengecek hash.

---

## 8. Belum selesai / terbuka

- **v4.12 uji manual `main_gui.py` (nyalakan toggle di Settings → balasan lebih iseng tanpa restart; matikan → normal lagi; avatar `naughty` muncul bila PNG ada; restart → pilihan toggle diingat): NOT YET VERIFIED** sampai Teacher melapor.
- **v4.11 uji manual `main_gui.py` (Scenario A: wipe → chat bersih, avatar thinking, sapaan + 1-2 pertanyaan; Scenario B: jawab nama/umur → diingat, onboarding berhenti): NOT YET VERIFIED** sampai Teacher melapor.
- **v4.10 uji manual `main_gui.py` (slider ukuran dua arah; Delete all memories: konfirmasi HAPUS, cadangan terbentuk, halaman Memory kosong; plus v4.4 skenario C `ARONA_ALLOWED_WORKSPACES` yang belum pernah dicoba): NOT YET VERIFIED** sampai Teacher melapor.
- **v4.9 uji manual `main_gui.py` (resize roda/pojok/preset, posisi & skala bertahan): dilaporkan Teacher sangat memuaskan, belum diverifikasi Claude.**
- **Sprite ekspresi tahap 2–3 (excited, angry, thinking, worried, sleepy)**: kode sudah siap (fallback `<expr>_<mouth>` → `neutral_*`); tinggal Teacher menaruh PNG `assets/avatar/<expresi>_closed.png` / `_open.png`. Bukan pekerjaan kode.
- **v4.8 uji manual `main_gui.py` (window avatar terpisah): dilaporkan Teacher berjalan baik, belum diverifikasi Claude.** v4.7 panel tertanam sudah terlihat berjalan di screenshot Teacher (sprite tampil), tetapi tidak dicatat resmi. v4.0–v4.6 sudah dilaporkan aman oleh Teacher untuk skenario manual masing-masing (v4.6 dilaporkan Teacher berjalan; pencatatan resmi tetap atas laporan Teacher).
- Aset PNG avatar belum dibuat Teacher (tahap 1: neutral, happy, embarrassed, sad × closed/open). Panel tersembunyi sampai ada PNG valid. Kedip panel hanya efek "squash" ringan (belum ada sprite mata tertutup). `angry` hanya bisa dipicu dari halo merah; thinking/sleepy/worried dari state yang ada.
- v4.4 skenario C (workspace tambahan lewat `ARONA_ALLOWED_WORKSPACES`) belum dicoba Teacher (opsional).
- Tidak ada tombol "Hapus semua memory" di Memory GUI (halaman read-only); keputusan menambahkannya belum diambil. `Companion.clear_memories()` sinkron dengan `session_episodes`.
- Halusinasi model di prosa (mis. mengarang "[CATATAN INTERNAL…]") tidak bisa diblokir deterministik; hanya `[Catatan sistem` palsu yang dipotong (`cut_forged_note`).
- Voice: input terkunci selama TTS berbicara; sinkron waktu lip-sync vs playback adalah perkiraan; TTS single-pass (bukan per kalimat). Ekspresi VTube Studio hanya jalan bila nama hotkey di `config/vtube_model_config.json` ada di model.
- Penyebab kelambatan Local (~3 t/s vs 25 t/s) **belum terbukti** (dugaan VRAM spill/throttle GPU).
- Database user bisa berisi memory panggilan tumpang tindih ("Sensei" vs "Kepin-Sensei"); disarankan dirapikan lewat Memory GUI.

---

## 9. Verifikasi zip sudah memuat pekerjaan terbaru

Jalankan di root proyek; semua harus lolos:

```bash
grep -n '^VERSION = "4.12.0"' config/constants.py          # v4.12
grep -c "def load_playful_rules" ai/personality.py             # 1 (v4.12)
grep -c "def is_onboarding_active" ai/companion.py            # 1 (v4.11)
grep -c "def count_active_memories" database/memory_manager.py # 1 (v4.11)
grep -c "def clamp_window_position" avatar/window_geometry.py # 1 (v4.9)
grep -c "save_avatar_window_geometry" ui/settings_service.py # 1 (v4.9)
grep -c "ARONA_AVATAR_WINDOW_SCALE" config/settings.py      # >= 1 (v4.9)
grep -c "class AvatarWindow" ui/avatar_window.py             # 1 (v4.8)
grep -c "def resolve_expression" avatar/expression.py       # 1 (v4.7)
grep -c "class SpriteResolver" avatar/sprite_resolver.py    # 1 (v4.7)
grep -c "class AvatarPanel" ui/avatar_panel.py              # 1 (v4.7)
grep -c "ARONA_AVATAR_PANEL_ENABLED" config/settings.py     # >= 1 (v4.7)
grep -c "_read_file_range" automation/executor.py           # >= 2
grep -c "parse_line_range" automation/policy.py             # >= 1
grep -c "start_line" prompts/automation_rules.txt           # >= 1
grep -c "stop_recording_and_stream" speech/voice_manager.py # >= 1 (v4.5)
grep -c "class VoiceStreamWorker" ui/voice_worker.py        # 1 (v4.5)
grep -c "cut_forged_note" automation/parser.py              # >= 1 (v4.4.1)
grep -c "session_episodes" database/memory_manager.py       # >= 1 (v4.1)
test -f test_v4_6_qol_docs_sync.py && echo "tes v4.6 ada"
test -f test_v4_7_avatar_panel.py && echo "tes v4.7 ada"
test -f test_v4_8_avatar_window.py && echo "tes v4.8 ada"
test -f test_v4_9_avatar_window_resize_persist.py && echo "tes v4.9 ada"
test -f test_v4_10_settings_size_memory_clear.py && echo "tes v4.10 ada"
test -f test_v4_11_curiosity_onboarding.py && echo "tes v4.11 ada"
test -f test_v4_12_playful_persona_naughty_expression.py && echo "tes v4.12 ada"
test -f prompts/onboarding_rules.txt && echo "onboarding_rules.txt ada"
```

Bila ada yang gagal, file terkait belum disalin: rekonstruksi dari zip asli + `/mnt/user-data/outputs/v4_*`.

---

## 10. Catatan teknis sandbox (hemat waktu)

- **Line ending: file `.py`/`.txt` proyek memakai CRLF** (tes lama LF). Edit dengan membaca `newline=''`, ubah di LF, tulis kembali CRLF (jangan campur). `requirements.txt` berencoding UTF-16.
- Dependensi sandbox: `pip install --break-system-packages google-genai loguru python-dotenv pillow numpy httpx requests websockets mss pyyaml PySide6`. **`sounddevice` (butuh PortAudio) dan `faster_whisper` tidak tersedia → di-stub** lewat `sys.modules` (lihat `test_speech_toggle.py`, `test_v4_5_voice_streaming_live2d.py`).
- Perintah di sandbox bisa timeout (~2 menit): jalankan suite panjang lewat `setsid nohup … &` lalu cek log. Jalankan suite yang menyentuh `database/` **berurutan**, bukan paralel.
- Pola tes: `Companion.__new__(Companion)` + `Conversation()` + `MemoryManager(db_path=<temp>)`; **jangan pakai `database/memory.db` asli untuk tes tulis**. Tes GUI: `QT_QPA_PLATFORM=offscreen`, `MainWindow` dengan `AvatarWorker`/`SpeechToText` di-mock.
- *Mutation check*: salin proyek ke folder sementara, terapkan satu mutasi, harapkan tesnya gagal; mutan yang selamat = tes lemah atau mutan setara.
- Jangan sentuh `.env`, `database/memory.db`, `config/vtube_token.json` untuk pengiriman.

---

## 11. Template pesan pembuka chat baru (salin-tempel)

```
Konteks: kamu programmer proyek Arona AI Companion; Gemini = project manager; aku = Teacher (pemilik).
Baca ARONA_HANDOFF_CONTEXT.md dulu, lalu ekstrak zip terlampir dan jalankan verifikasi §9.
Aturan: Phase 0 audit tanpa ubah kode, jangan menebak penyebab, tes hermetik + mutation check,
output hanya file yang berubah/baru (jangan .zip), laporan di V<versi>_EXECUTION_REPORT.md,
uji manual main_gui.py ditandai NOT YET VERIFIED. Bahasa: Indonesia santai.
Tugas sekarang: <isi di sini / lampirkan spec dari Gemini>
```