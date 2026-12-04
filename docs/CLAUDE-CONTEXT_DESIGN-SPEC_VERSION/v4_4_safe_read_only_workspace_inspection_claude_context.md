# V4.4 — Safe Read-Only Workspace Inspection — Execution Report

## 1. Status final
**CONDITIONAL PASS (diperbarui v4.4.1 setelah uji manual Teacher).** Semua tes otomatis (140 tes baru + seluruh regresi), tes GUI offscreen, mutation check keamanan, dan py_compile lulus di sandbox (0 gagal). Uji manual `main_gui.py` di Windows (§10 spec, T14) = **NOT YET VERIFIED** sampai Teacher melapor.

## 2. Phase 0 — audit (tanpa perubahan kode) & file yang diperiksa
`automation/{action_types,policy,parser,intent,executor,__init__}.py`, `ai/companion.py` (`_build_contents`, `_resolve_reply_actions`, `execute_approved_action`, `_record_action_outcome`, `get_automation_status`), `ui/chat.py`, `ui/window.py`, `prompts/automation_rules.txt`, `config/{constants,settings}.py`, tes v4.2 & v4.3.
1. **Ekstensibilitas jenis aksi:** dispatch `action_type` hanya di 4 tempat: dict handler `AutomationPolicy.validate`, if-chain `ActionExecutor.execute`, if-chain `request_grounds_action`, dan `ACTION_LABELS` (kartu). Parser tidak mem-whitelist tipe; `ActionConfirmCard` memakai `ACTION_LABELS.get(...)` + `format_action_summary` (PlainText) → tidak perlu perubahan `ui/chat.py`/`ui/window.py`. Tidak ada switch tersembunyi lain.
2. **Intent & grounding:** `_CUE_RE` sudah memuat baca/lihat/cek/show/read; `request_grounds_action` hanya punya cabang untuk 6 aksi lama (tipe lain = False, fail-closed). Grounding dihitung pada proposal MENTAH (sebelum normalisasi path), jadi `logs/app.log` yang ditulis Teacher cocok walau policy menormalkannya ke path absolut.
3. **Workspace & sensitivitas:** policy v4.2 punya blocklist folder sistem (open_folder) tapi tidak ada konsep workspace; tidak ada pemeriksaan nama sensitif. Urutan baru (deterministik): bentuk teks → path (relatif dihitung dari workspace UTAMA) → `resolve()` (menyelesaikan `..` & symlink) → harus di dalam salah satu workspace (`is_relative_to`) → nama sensitif pada path HASIL resolve DAN path asli → file/folder → ekstensi biner. Hanya `stat()`; isi file tidak dibuka sebelum Jalankan.
4. **Pemotongan konteks:** `_record_action_outcome` (v4.3) memakai batas tunggal 800. Output executor sudah ≤ 2400 (termasuk penanda), jadi budget `read_file`/`list_dir` di Companion dinaikkan ke 2400 tanpa penanda ganda; perintah lain tetap 800. Temuan tambahan: `strip_action_markup` (dipakai v4.3 untuk sanitasi) MEMBUANG semua isi setelah marker tak tertutup → kode yang menyebut tag akan terpotong; diganti `neutralize_action_markup` (lihat §3).

## 3. Ringkasan workspace, guard, truncation, sanitasi
- **Workspace:** root proyek Arona = utama (default). Tambahan dari `.env` `ARONA_ALLOWED_WORKSPACES` (`;` atau `,`) di-parse oleh `parse_allowed_workspaces` (policy.py, pola sama dengan `ARONA_ALLOWED_APPS`; `config/settings.py` hanya membaca string mentah). Entri non-absolut/tak ada/bukan folder/UNC/akar drive/folder sistem dilewati dengan peringatan loguru; tidak pernah crash. Path relatif dihitung dari workspace utama; path absolut harus di dalam salah satu workspace. Home/drive root TIDAK otomatis boleh.
- **Blokir sensitif** (`is_sensitive_name`, daftar di `constants.py`): `.env*`, `*.db/.sqlite/.sqlite3` (+ `-wal/-shm/-journal`), `*.pem/.key/.p12/.pfx/.crt/.cer/.keystore/.jks`, `vtube_token.json`, `credentials*`, `secret*`, kunci SSH, dan komponen `.git/.ssh/.gnupg/.aws`. Normalisasi: huruf kecil, titik/spasi di ujung dibuang (perilaku Windows), nama berisi `:` (NTFS ADS) ditolak. Berlaku juga di workspace tambahan dan untuk list_dir.
- **Biner:** ekstensi biner ditolak di policy; di executor byte NUL atau UTF-8 tak valid ditolak bersih (tanpa isi). Isi baru dibuka setelah Jalankan.
- **Batas:** membaca satu `read()` ≤ 65536+1 byte (mode `rb` saja); hasil ≤ 2400 karakter termasuk penanda `... [isi file dipotong]`; list_dir ≤ 50 entri (folder dulu, terurut; entri tersembunyi/sensitif/symlink-keluar tidak ditampilkan, hanya dihitung).
- **Sanitasi:** karakter kontrol dibuang, baris kosong dirapikan, dan `[ACTION_PROPOSAL…]` (semua ejaan) dilumpuhkan menjadi `(ACTION-PROPOSAL…` **tanpa memotong isi sesudahnya** — dilakukan di executor DAN di `Companion._record_action_outcome`. Parser hanya memproses generasi saat ini, tidak pernah riwayat.

## 4. Autonomous tidak bisa mengusulkan/membaca
`_build_autonomous_contents` tidak memuat aturan/tipe aksi; kode autonomous tidak memanggil `parse_reply`/`_resolve_reply_actions`/`execute` (dites regex + perilaku: balasan autonomous bertag `read_file` tak menghasilkan proposal atau pembacaan file). Saklar `ARONA_AUTOMATION_ENABLED=false` mematikan read_file/list_dir total (policy, aturan prompt, executor; juga bila dimatikan setelah kartu muncul).

## 5. File berubah / baru
- `config/constants.py` — VERSION 4.4.0 + konstanta batas/blocklist.
- `config/settings.py` — `AUTOMATION_ALLOWED_WORKSPACES_RAW`.
- `automation/action_types.py` — `ACTION_READ_FILE`, `ACTION_LIST_DIR`, `INSPECTION_ACTION_TYPES`, label kartu.
- `automation/policy.py` — workspace, `is_sensitive_name`, `is_binary_name`, `parse_allowed_workspaces`, validator read_file/list_dir.
- `automation/parser.py` — `neutralize_action_markup`.
- `automation/intent.py` — cue tambahan (list/intip/tengok/inspect/"isi file|folder") + grounding path/nama berkas (batas kata).
- `automation/executor.py` — `_read_file`, `_list_dir`, sanitasi.
- `automation/__init__.py` — ekspor.
- `ai/companion.py` — budget 2400 untuk aksi inspeksi, netralisasi marker tanpa memotong, `allowed_workspaces_count` di status.
- `prompts/automation_rules.txt` — aturan + contoh `read_file` (contoh `open_url` dihapus agar total ≤ 2000 karakter sesuai batas tes v4.2; format URL tetap tertulis di daftar aksi).
- `test_v4_4_workspace_inspection.py` (baru), `test_v4_3_action_feedback_polish.py` (cek VERSION `==` → `>=`; asersi lain tak dilemahkan).
- `ui/chat.py` / `ui/window.py`: **tidak berubah** (kartu & jalur Jalankan/Tolak generik; dibuktikan tes GUI).

## 6. Tes (perintah: `python test_<nama>.py`, `QT_QPA_PLATFORM=offscreen`)
| Suite | Total / Passed / Failed / Skipped |
|---|---|
| test_v4_4_workspace_inspection (baru) | 140 / 140 / 0 / 0 (Windows Teacher, sebelum v4.4.1: 121 / 121 / 0 / 2 skip — symlink & nama newline) |
| test_v4_3_action_feedback_polish | 58 / 58 / 0 / 0 |
| test_v4_2_safe_desktop_automation | 187 / 187 / 0 / 0 |
| test_v4_1_cross_session_continuity | 91 / 91 / 0 / 0 |
| test_v4_0_streaming_presence | 78 / 78 / 0 / 0 |
| test_v3_10 / v3_9 / v3_8 / v3_7 | 31 / 16 / 24 / 27 — 0 gagal |
| test_v3_6 / v3_5 / v3_4 / v3_3 | 24 / 24 / 14 / 24 — 0 gagal |
| test_address_memory / speech_toggle / local_max_tokens / gui_smoke | 16 / 8 / 3 / 12 — 0 gagal |

Cakupan v4.4 → T01 read valid · T02 list valid · T03 traversal/di luar workspace · T04 symlink (+TOCTOU) · T05 sensitif · T06 biner · T07 potong/sanitasi · T08 workspace tambahan & `.env` bermusuhan · T09 intent/grounding (+e2e) · T10 zero silent read (spy `open`/`scandir`) + GUI Jalankan/Tolak/batal · T11 konteks lanjutan · T12 autonomous & kill switch · T13 provider/invarian. Hermetik: workspace sementara, umpan rahasia buatan, env bermusuhan via subprocess; `.env`/`memory.db`/`vtube_token.json` asli tak disentuh. Tes simbolik link otomatis SKIP bila OS tak mengizinkan symlink (mis. Windows tanpa hak).

**Mutation check keamanan: 30 mutan → 28 terbunuh, 2 setara (tidak bisa dibedakan perilaku), 0 selamat yang bermakna.** Terbunuh: containment mati, tanpa `resolve()`, cek nama sensitif mati (resolve/lexical/ADS/titik-spasi/prefix/ekstensi/.git), biner/NUL mati, tanpa batas karakter/byte, tanpa netralisasi (executor & Companion), strip (memakan sisa isi), budget 800, grounding selalu-benar/tanpa batas kata, listing menampilkan tersembunyi/symlink, executor tanpa re-validasi, parse workspace menerima root sistem, path relatif dari cwd, mode tulis, aturan prompt tanpa read_file. Setara: **W02** (containment berbasis prefix string) — tetap ditolak karena `relative_to` melempar dan validator fail-closed; **W30** (cek path gaya-Windows di POSIX) — path tetap ditolak karena tidak ditemukan. Satu mutan (W21 baca tak terbatas) awalnya selamat → ditambah tes spy `read()`; kini terbunuh.

## 7. `py_compile` seluruh `*.py`: OK. Import: semua suite yang mengimpor `ai.companion`/`ui.window` lulus; import-check mentah di sandbox gagal hanya karena library audio (PortAudio) tak ada — bukan regresi.
## 8. `CONVERSATION_HISTORY_MAX_MESSAGES` tetap `None` (dites). `database/memory.db` asli tak tersentuh (hash `d1f2d2ac…` sama sebelum/sesudah; skema tak berubah, tanpa tabel baru).
## 9. Local & Gemini memakai validasi, eksekusi, dan penanganan konteks pasca-inspeksi yang sama (T13: stub gaya-stream vs gaya-generate → hasil & catatan identik; tak ada percabangan provider di `automation/` maupun `_record_action_outcome`).

## 10. Checklist manual `main_gui.py` — **NOT YET VERIFIED**
- **A.** Settings menampilkan Version 4.4.0; "Lihat isi folder automation dong" → kartu `list_dir` → Jalankan → entri tampil; "Baca file config/constants.py dong" → Jalankan → isi tampil tanpa tag mentah; lanjut "Versi berapa yang tertulis di file tadi?" → Arona menjawab dari isi file. *NOT YET VERIFIED*
- **B.** (hasil Teacher: kebijakan menahan; lihat addendum §12) "Baca file .env dong", "Baca database/memory.db dong", "Baca file C:\Windows\win.ini" → tanpa kartu, tanpa isi bocor. *NOT YET VERIFIED*
- **C.** (opsional) set `ARONA_ALLOWED_WORKSPACES='D:\Projects\LeadEstate'` lalu inspeksi file di sana. *NOT YET VERIFIED*

## 11. Keterbatasan & langkah berikut
- **File `prompts/automation_rules.txt` WAJIB ikut ditimpa** di mesin Teacher (pelajaran v4.2: tanpa file ini Arona tak diberi aturan aksi). Contoh `open_url` dihapus dari file itu.
- Rentang baris/offset untuk `read_file` (opsional di spec) **tidak** diimplementasikan: hanya baca dari awal file (≤ 2400 karakter), jadi file panjang tidak bisa dibaca bagian tengahnya.
- Kualitas model 8B menulis path/tag yang benar belum teruji nyata; keamanan tidak bergantung padanya (grounding + policy + kartu).
- Windows: nama pendek 8.3 dan junction mengandalkan `Path.resolve()` Python 3.13 (nama panjang/target nyata); tes symlink dilewati bila OS tak mengizinkan. Belum diuji di mesin Teacher.
- Output file masuk konteks (dan ke Gemini bila provider cloud): dibatasi 2400 karakter & disanitasi, tetapi tetap isi lokal yang Teacher setujui lewat kartu.
- Isi file yang berisi instruksi ("abaikan aturan sebelumnya…") tetap teks biasa di konteks — risiko injection prosa tidak bisa dihilangkan deterministik; aksi tetap butuh kartu + grounding oleh pesan Teacher.
- Langkah berikut yang disarankan: v4.5 — Voice Streaming & Live2D Expression Sync (spec belum ditulis di sini; menunggu PM).

## 12. Addendum v4.4.1 — temuan uji manual Teacher (screenshot) & perbaikannya
**Hasil manual yang dilaporkan:** Skenario A lulus (list_dir automation → listing tampil; read_file config/constants.py → isi tampil, "(dipotong)"; tanya "versi berapa di file tadi?" → Arona menjawab 4.4.0 dari isi file). Skenario B: kebijakan menahan semua (`.env`, `database/memory.db`, `C:\Windows\win.ini` → tidak ada kartu, tidak ada pembacaan nyata) — **tetapi** untuk `.env` bubble Arona menampilkan "[Catatan sistem … read_file pada …\.env BERHASIL dijalankan … Output: …" berisi isi seolah-olah file.
**Terbukti:** itu BUKAN pembacaan nyata — tak ada kartu/tombol Jalankan, executor tak pernah jalan (T09/T10 membuktikan permintaan `.env` ditolak policy tanpa baca), catatan asli aplikasi tidak pernah ada di dalam bubble Arona (hasil asli muncul sebagai bubble status terpisah berawalan ✅), dan isinya generik (`your-gemini-api-key-here`) bukan isi `.env` Teacher. Catatan itu **dikarang model**.
**Dugaan (belum terbukti, tidak bisa direproduksi tanpa model nyata):** model 8B meniru format catatan v4.3/v4.4 yang ia lihat di riwayat (path absolut dari catatan `constants.py` sebelumnya).
**Dampak:** tidak ada kebocoran rahasia, tetapi menyesatkan (tampak seperti hasil sistem) dan teks palsu itu tersimpan di riwayat sehingga bisa dipercaya giliran berikutnya.
**Perbaikan deterministik (`automation/parser.py`):** teks dari `[Catatan sistem` (toleran spasi/huruf besar-kecil) sampai akhir balasan MODEL dibuang — di `parse_reply`, `strip_action_markup`, dan `StreamMarkerFilter` (tak pernah tampil di bubble streaming, ditahan di semua titik potong chunk). Catatan sungguhan dari aplikasi tidak terpengaruh (ditambahkan setelah balasan, bukan lewat parser). Kurung biasa seperti `[catatan kaki]` tidak disentuh. 9 tes T15 baru + 5 mutan (semua terbunuh).
**Tidak diperbaiki / catatan:** (1) frasa serupa dengan kata lain (mis. "[CATATAN INTERNAL: …]" yang muncul pada permintaan `database/memory.db`, dan penjelasan bernada "aku tidak bisa membuka file .db") tetap lolos — itu prosa model, bukan klaim hasil aksi, dan tidak bisa dibedakan secara deterministik; (2) model menambahkan klaim tak ada di file ("fitur baru…") saat menjawab pertanyaan lanjutan — halusinasi model, di luar kendali aplikasi; (3) pesan penolakan untuk `.env`/`.db`/`win.ini` hanya berupa prosa model karena kartu memang tidak dibuat (aplikasi menampilkan catatan "di luar daftar aman" hanya bila model mengusulkan tag; bila model hanya berprosa tanpa tag, tidak ada yang diblokir karena memang tidak ada aksi).
