# V4.2 — Safe Desktop Automation & Action Execution — Execution Report

## 1. Status final

**PASS — IMPLEMENTED.** Semua tes otomatis, tes GUI offscreen, mutation check, dan compile lulus (0 gagal); tes v4.2 di Windows Teacher: 186 lulus / 0 gagal / 1 skip (symlink, butuh hak khusus). Teacher melaporkan uji manual `main_gui.py` "sudah aman semua" (2026-12-02 08:49).
Catatan kejujuran: laporan akhir Teacher ringkas dan tidak merinci tiap butir A–D; riwayat yang terdokumentasi per butir ada di §11 (tiap temuan lapangan sebelumnya — kartu liar, tag berspasi — sudah diperbaiki dan diuji ulang). Bila ada butir yang sebenarnya belum dicoba (mis. D kill switch), status ini perlu ditinjau ulang.

**Catatan asal-usul (jujur):** saat sesi ini mulai, sandbox *sudah* berisi draf v4.2 (`automation/`, tes, perubahan UI/Companion; stempel waktu 14:13, sebelum spec ini dikirim) yang tidak tercatat di ringkasan sesi. Draf itu kuperlakukan sebagai **kode yang belum terverifikasi**: kubaca seluruhnya, kuuji dengan mutasi, dan kutemukan 2 celah tes (lihat §6) yang kututup. Jadi Phase 0 di bawah adalah audit atas draf tersebut dibanding baseline v4.1, bukan audit sebelum satu baris pun ditulis.

**Temuan pasca-pengiriman pertama (laporan Teacher, Windows):** tes v4.2 gagal 7 (T03 ×1, T10 ×1, T11 ×5) dan Arona menjawab "belum punya akses" tanpa kartu. Dua penyebab terpisah, keduanya direproduksi di sandbox:
1. **Aturan aksi tidak masuk prompt** (6 kegagalan + perilaku di screenshot): `prompts/automation_rules.txt` tidak terbaca di mesin Teacher; menghapus file itu di sandbox menghasilkan PERSIS 6 kegagalan yang sama. Kegagalannya diam (fitur hanya tidak pernah meminta aksi). Perbaikan kode: peringatan log yang jelas bila otomasi aktif tetapi aturan kosong, `get_automation_status()["rules_loaded"]`, + 2 tes baru (diuji mutasi). Penempatan file oleh Teacher = langkah manual.
2. **T03 (1 kegagalan) = bug TES, bukan policy:** tes memberi root blokir hanya ke daftar POSIX, padahal di Windows path temp bergaya `C:\...` diperiksa lewat daftar Windows. Tes dibuat netral-platform; disimulasikan bahwa policy memblokir path Windows dengan konfigurasi baru dan (jelas) tidak dengan konfigurasi lama.

**Temuan uji manual kedua (screenshot Teacher 00:56–00:59):** pada pesan "Terima kasih sayang, love you.", "iya tau terima kasih", dan "halo test", Arona membalas "Arona udah siap bantu buka Notepad… (Tunggu Teacher menekan tombol Jalankan)" berulang dan kartu konfirmasi Notepad muncul (bubble "Aksi dibatalkan" hanya dibuat jalur tombol **Tolak**, jadi kartunya terbukti ada). Gerbang konfirmasi bekerja (tak ada eksekusi tanpa klik; **Tolak VERIFIED**), tetapi proposal liar itu cacat nyata dan kemungkinan besar sebab anomali "notepad.exe dijalankan" setelah penolakan Steam (00:38).
- *Terbukti dari kode:* pada giliran tanpa catatan v3.3/v3.7, blok aturan (berisi contoh tag `notepad`) adalah `Content` TERAKHIR yang dilihat model, bukan pesan Teacher. Balasan model menggemakan teks aturan ("Tunggu Teacher menekan tombol Jalankan").
- *Dugaan (belum terbukti pada model nyata):* model 8B menyalin contoh tag dan mengulang balasan sebelumnya.
- *Perbaikan deterministik, tak bergantung kepatuhan model* (`automation/intent.py`, baru): (1) aturan hanya disuntik bila pesan Teacher terdengar seperti permintaan aksi; (2) tag pada pesan non-permintaan dibuang diam-diam; (3) target proposal harus disebut di pesan Teacher (alias `kalku`/`kalkulator`, host URL, path folder, kata perintah git/python, kata clipboard), jika tidak: tidak ada kartu + catatan netral. Policy dan konfirmasi GUI tidak berubah.
- Tes lama yang memakai pesan tak realistis (`"x"`, `"tolong ya"`) diganti permintaan realistis; T15 baru (10 asersi) mereproduksi percakapan lapangan; 5 mutan guard terbunuh.
- Keterbatasan: balasan *prosa* model yang mengulang diri ("Arona udah buka Notepad…") tidak bisa diperbaiki secara deterministik; hanya kartu/eksekusinya yang dijaga. `/clear` mereset konteks yang sudah terlanjur berulang.

**Temuan uji manual ketiga (screenshot Teacher 08:27–08:30; tes v4.2 di Windows 179/0 + 1 skip simetri):** guard niat bekerja ("ok terima kasih" → tanpa kartu; permintaan Notepad pertama → kartu → Jalankan → terbuka). Namun pada "tolong buka kalkulator" dan permintaan URL, **tag tampil mentah di bubble** dan **tidak ada kartu**. Penyebab terbukti (direproduksi dengan teks persis dari screenshot): model menulis `[ ACTION_PROPOSAL: {...} ]` (spasi di dalam kurung), sedangkan parser hanya mengenali `[ACTION_PROPOSAL` → `proposal=None`, `markup_found=False`, tag bocor ke bubble/Conversation (dan berpotensi TTS) — itu kriteria FAIL §12 untuk kebocoran markup. Perbaikan: `automation/parser.py` kini mengenali ejaan toleran (spasi, huruf kecil/campur, spasi/tanda hubung alih-alih garis bawah, tanpa titik dua) pada parser, `strip_action_markup`, dan `StreamMarkerFilter` (penahan awalan marker). Tes: T01 (8 ejaan × semua titik potong chunk × per-karakter), T16 end-to-end (balasan nyata, chat & stream, Gemini-like & Local-like); 3 mutan parser terbunuh.
- Ejaan tak teramati yang BELUM ditangani (keterbatasan): tag dibungkus backtick/code-fence, tag tanpa kurung siku, JSON ber-kutip tunggal (jatuh ke "format tidak valid", tidak bocor sebagai proposal).
- Catatan tak terpecahkan: setelah restart, permintaan URL "kebuka". Eksekusi hanya bisa lewat tombol Jalankan (jalur tunggal `execute_approved_action`; T07/T09), jadi kemungkinan besar model kali itu menulis tag kanonik dan kartu muncul — BELUM TERBUKTI; butuh konfirmasi Teacher/`logs/app.log` (baris `Automation proposal:` lalu `Automation hasil:`).

## 2. Phase 0 — temuan audit (file yang diperiksa)
`ai/personality.py`, `ai/prompt_builder.py`, `ai/companion.py`, `ui/window.py`, `ui/chat.py`, `ui/chat_worker.py`, `config/constants.py`, `config/settings.py`, `main.py`; baseline v4.1 dijalankan di salinan bersih: v4.1 91/0, v4.0 78/0.

1. **Prompt loader:** `personality.py` memuat prompt lewat dict `_FILES` (kunci eksplisit, bukan scan direktori). System prompt dibuat **sekali per provider** dan dipakai bersama alur autonomous, jadi aturan aksi **sengaja tidak** ditaruh di `_FILES`/system prompt. Aturan dimuat lewat `load_automation_rules()` dan disuntik per giliran di `Companion._build_contents()` (chat normal) hanya bila `AUTOMATION_ENABLED`. `_build_autonomous_contents()` tidak menyentuhnya. `prompt_builder.py` & `context_builder.py` tidak berubah.
2. **Finalisasi:** `_finalize_turn` (dipakai bersama `chat()` dan `chat_stream()`) membuang tag + memvalidasi proposal **sebelum** `Conversation.add_assistant_message`, lalu mengembalikan teks bersih. `ChatWorker` memancarkan `result_ready` dengan teks bersih (dipakai bubble, TTS, avatar) lalu `action_outcome` bila ada proposal/catatan. Selama stream, `StreamMarkerFilter` menahan potongan yang menyerupai awal tag sehingga bubble streaming tak pernah menampilkan markup.
3. **UX konfirmasi:** dipilih kartu inline `ActionConfirmCard` (di atas input), bukan `QMessageBox` modal: tidak memblokir event loop, andal di offscreen, label `PlainText` (teks LLM tak ditafsir HTML), tombol langsung nonaktif setelah klik (anti klik ganda). Render offscreen diperiksa visual.
4. **Seam eksekusi:** `webbrowser.open`, `os.startfile` (Windows), `subprocess.Popen/run(shell=False)`, clipboard via `ctypes` (Windows) — semuanya disuntik ke `ActionExecutor` sehingga tes memakai mock di Linux.

## 3. Ringkasan kebijakan & gerbang
- **Alur:** balasan LLM → `parse_reply` → `AutomationPolicy.validate` → (valid) kartu konfirmasi di GUI → klik **Jalankan** → `ActionWorker` (thread latar) → `Companion.execute_approved_action` → `ActionExecutor` (memvalidasi ULANG). Tolak/abaikan/pesan baru, /clear/tutup jendela = batal, nol panggilan OS.
- **Allowlist:** `open_url` hanya http/https (tolak file/javascript/ftp/cmd/data, UNC, spasi/backslash, userinfo `user@`, tanpa host, >2048 karakter). `open_folder` harus absolut, ada, direktori; tolak `C:\Windows`, `Program Files(+x86)`, `ProgramData`, akar drive (semua huruf drive, subfolder ikut, dicek pada path mentah **dan** hasil `resolve()`), UNC, dan akar POSIX. `open_app` hanya kunci allowlist (`notepad`, `calculator`, `calc`, `explorer` + `ARONA_ALLOWED_APPS`); entri `.env` berisi shell/interpreter (`cmd`, `powershell`, `pwsh`, `bash`, `wsl`, `wscript`, `mshta`, `rundll32`, …) atau metakarakter dilewati dengan peringatan. `run_safe_command` harus **persis** salah satu tuple allowlist (`git status [--short]`, `git branch`, `git diff --stat`, `git log -n 5`, `python --version`), metakarakter `; | & \` $ < > ( ) { }` dan newline ditolak, `shell=False`, timeout 10 dtk. Clipboard tulis ≤ 4000 karakter.
- **Anti-replay/spoof:** `action_id` dibuat aplikasi (id dari LLM diabaikan); persetujuan hanya sah untuk proposal yang pernah diterbitkan, identik persis, dan **sekali pakai**.

## 4. Autonomous tidak bisa mengusulkan/menjalankan aksi
Aturan tidak ada di system prompt maupun `_build_autonomous_contents`; request autonomous yang sungguh dikirim ke provider diperiksa tes (bukan hanya hasil builder). Balasan autonomous hanya dilewatkan `strip_action_markup` (membuang tag tanpa membentuk proposal); balasan yang hanya berisi tag → Arona diam. Kode autonomous diperiksa tes: tidak memanggil parser proposal, `_resolve_reply_actions`, atau executor.

## 5. File berubah / baru
Baru: `automation/{__init__,action_types,parser,policy,executor,intent}.py` (tanpa Qt/LLM), `prompts/automation_rules.txt`, `ui/action_worker.py`, `automation/intent.py`, `test_v4_2_safe_desktop_automation.py`.
Diubah: `ai/companion.py` (finalisasi, `consume_turn_outcome`, `execute_approved_action`, `reject_action_proposal`, filter stream, injeksi aturan di chat normal, strip di autonomous), `ai/personality.py` (`load_automation_rules`), `config/constants.py` (VERSION 4.2.0 + konstanta), `config/settings.py` (`ARONA_AUTOMATION_ENABLED`, `ARONA_ALLOWED_APPS`), `main.py` (CLI: `enable_automation=False`, tak ada gerbang GUI), `ui/chat.py` (`ActionConfirmCard`), `ui/chat_worker.py` (teks bersih + sinyal `action_outcome`), `ui/window.py` (kartu, batal otomatis, jalur voice), `ui/theme.py` (gaya kartu), `test_v4_1_cross_session_continuity.py` (cek VERSION dilonggarkan ke ≥ 4.1 karena naik versi disengaja; bukan pelemahan invarian lain).
Tidak berubah (diverifikasi `diff`): `ai/prompt_builder.py`, `ai/context_builder.py`, `ai/conversation.py`, modul evidence v3.x, `database/*`, `initiative/*`, `voice_manager`. CRLF dipertahankan pada semua file yang diedit.

## 6. Tes (offscreen, `QT_QPA_PLATFORM=offscreen`; perintah: `python test_<nama>.py`)
| Suite | Total | Gagal | Skip |
|---|---|---|---|
| test_v4_2_safe_desktop_automation | 187 (Windows: 186 + 1 skip) | 0 | 0 (di Windows 1 skip: symlink butuh hak khusus) |
| test_v4_1_cross_session_continuity | 91 | 0 | 0 |
| test_v4_0_streaming_presence | 78 | 0 | 0 |
| test_v3_10_evidence_consistency | 31 | 0 | 1 (lama) |
| test_v3_9_context_budget | 16 | 0 | 5 (lama) |
| test_v3_8_context_aware_initiative | 24 | 0 | 4 (lama) |
| test_v3_7_conversation_feedback | 27 | 0 | 4 (lama) |
| test_v3_6_response_calibration | 24 | 0 | 3 (lama) |
| test_v3_5 / v3_4 / v3_3 | 24 / 14 / 24 | 0 | 0 |
| test_address_memory / speech_toggle / local_max_tokens / gui_smoke | 16 / 8 / 3 / 12 | 0 | 0 |

Jumlah skip lama identik dengan milestone sebelumnya (tidak ada skip baru).
**Verifikasi independen atas tes (bukan hanya angka hijau):**
- *Mutation check:* 20 mutan keselamatan (skema `file://` dibolehkan, `;` bukan metakarakter, `shell=True`, blokir folder mati, app bebas, batas clipboard, **eksekusi otomatis saat proposal**, persetujuan tidak sekali pakai / tidak dicocokkan, kill switch diabaikan (prompt & resolve), markup autonomous tidak dibuang, filter stream mati, tag rusak bocor, executor tanpa validasi ulang, aturan bocor ke autonomous, GUI auto-approve, allowlist perintah wildcard, userinfo URL, shell lewat `.env`) → **20/20 terbunuh**. Dua mutan awalnya **selamat** → celah tes nyata, sudah ditutup: (a) T10 hanya memeriksa `_build_autonomous_contents`, kini juga request yang benar-benar dikirim ke provider; (b) tes tag rusak hanya cek kata `ACTION_PROPOSAL`, kini juga memastikan sisa JSON tak bocor (TTS akan membacakannya). (Mutan GUI auto-approve terdeteksi lewat crash tes, bukan asersi.)
- *Hermetik:* v4.2 168/0 dan v4.1 91/0 dengan `.env` bermusuhan (`ARONA_AUTOMATION_ENABLED=false`, `ARONA_ALLOWED_APPS=powershell:…`, initiative/cross-session `false`).
- *Tripwire OS:* selama suite v4.2 tidak ada panggilan sungguhan ke `webbrowser`, `os.startfile`, app, git, atau clipboard (satu-satunya `Popen` non-Python = probing `ldconfig/gcc` oleh import `sounddevice`, bukan `automation/`).

## 7. Compile & import
`py_compile` semua file yang diubah/baru: OK. Import `automation`, `ai.companion`, `ui.*` OK di tes (yang men-stub `sounddevice`); import telanjang `ui.window` di sandbox gagal `PortAudio library not found` = keterbatasan sandbox (tak ada PortAudio), bukan kode v4.2.

## 8. `CONVERSATION_HISTORY_MAX_MESSAGES` tetap `None` — dicek T13 (lulus).
## 9. `database/memory.db` — skema & isi tak tersentuh; hash dicek sebelum/sesudah tes (T13) dan tak ada perubahan di `database/*`.
## 10. Local & Gemini memakai parser, policy, executor, dan kartu konfirmasi yang sama; tidak ada percabangan per-provider pada jalur aksi (T12: stub gaya-Gemini `generate()` vs gaya-Local `stream()` menghasilkan proposal & hasil identik).

## 11. Checklist manual `main_gui.py` (§10) — hasil laporan Teacher (screenshot 2026-12-02; konfirmasi akhir "sudah aman semua" setelah perbaikan guard niat & parser)
- **A** Notepad/Kalkulator: **VERIFIED sebagian** — kartu muncul, **Jalankan** membuka Notepad & Kalkulator, bubble bersih tanpa tag. Tombol **Tolak**: **VERIFIED** (terlihat di screenshot kedua).
- **B** PowerShell / `C:\windows\System32`: **tidak ada kartu dan tidak ada eksekusi** (VERIFIED di sisi hasil). Catatan: Arona menolak sendiri di level model (tanpa tag), jadi blokir `AutomationPolicy` belum teruji live (hanya di tes otomatis).
- **C** URL: **VERIFIED** (kartu → Jalankan → browser membuka `https://docs.python.org/3/`; pesan Teacher berformat markdown-link tetap terbaca). `git status`: **GAGAL di level model** — Arona menjawab "butuh akses terminal" tanpa tag, jadi tidak ada kartu. Penyebab terbukti dari prompt: hanya ada satu contoh tag (`open_app`). Perbaikan: contoh `open_url` & `run_safe_command` + penegasan "jangan salin contoh" di `prompts/automation_rules.txt` — efeknya pada Qwen **NOT YET VERIFIED** (hanya Teacher yang bisa mencoba).
- **D** Kill switch `ARONA_AUTOMATION_ENABLED=false`: tercakup konfirmasi akhir Teacher ("sudah aman semua"), tanpa rincian terpisah.
- **Konfirmasi akhir (08:49):** "main_gui.py sudah aman semua" setelah perbaikan parser berspasi + guard niat; `test_v4_2` Windows 186/0/1 skip.
- **Anomali belum terjelaskan:** setelah Arona menolak Steam (00:37) muncul bubble "✅ notepad.exe dijalankan" (00:38) tanpa pesan baru dari Teacher. Gerbang konfirmasi tetap berlaku (eksekusi hanya setelah klik Jalankan), jadi dugaan sementara = model menyertakan tag contoh (`notepad`) di balasan penolakan, tetapi INI BELUM TERBUKTI. Bukti yang dibutuhkan: baris `Automation proposal:` di `logs/app.log` sekitar 00:36–00:38.
- Steam & aplikasi non-sederhana memang di luar allowlist bawaan. Bisa ditambah lewat `.env`, mis. `ARONA_ALLOWED_APPS=steam:C:\Program Files (x86)\Steam\steam.exe` (alur parse→validasi→eksekusi diuji di sandbox dengan path ber-spasi/kurung; peluncuran sungguhan di Windows belum diuji).

## 12. Keterbatasan & arah (tanpa spec baru)
- Semua jalur OS Windows (clipboard `ctypes`, `os.startfile`, peluncuran app) baru teruji dengan mock; efek nyata hanya bisa dikonfirmasi Teacher.
- Kepatuhan Qwen3-VL-8B Q4 pada format tag belum terukur: model bisa lupa menulis tag (aksi tak muncul) atau salah format (muncul catatan netral). Keamanan tidak bergantung pada kepatuhan model: policy + konfirmasi tetap berlaku.
- `git …` dijalankan dengan `cwd` = folder proyek Arona (bukan folder kerja lain); bila bukan repo git, outputnya pesan error git. Perintah git membaca konfigurasi repo lokal — batas kepercayaannya repo milik Teacher sendiri. `python` di Windows bisa menunjuk alias Microsoft Store.
- `open_app` memakai `shutil.which`: aplikasi yang tak ada di PATH (mis. `code`) hanya jalan bila ada di PATH.
- Hasil eksekusi tampil di chat tetapi **tidak** dimasukkan ke `Conversation`, jadi giliran berikutnya Arona tidak otomatis "tahu" hasilnya.
- CLI `main.py` memakai `enable_automation=False` (tak ada gerbang konfirmasi); mic/voice memakai kartu yang sama.
- Phase 3 (Developer Dashboard) tidak dikerjakan (opsional); hanya tersedia `Companion.get_automation_status()` read-only.