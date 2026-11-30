# V4.0 — Real-Time Streaming & Live Presence — EXECUTION REPORT

## 1. Final status

**CONDITIONAL PASS** (update setelah laporan Teacher). Semua tes otomatis, cek GUI offscreen, `py_compile`, dan import check lulus (0 gagal); Teacher menjalankan `test_v4_0_streaming_presence.py` di Windows (venv sendiri): **78/0 gagal**. Teacher melaporkan skenario manual **B–F aman** (F dibuktikan dengan screenshot: stream putus -> teks parsial bertanda "[balasan terputus]" + bubble error "peer closed connection ... incomplete chunked read", input aktif lagi). Skenario **A** (kelancaran visual bubble token-per-token) menunggu konfirmasi eksplisit Teacher; jawaban panjang JWT sudah diterima utuh. Status naik ke **PASS — IMPLEMENTED** setelah A dikonfirmasi.

## 2. Phase 0 audit (dilakukan sebelum satu baris kode pun diubah)

File yang diperiksa: `ai/companion.py`, `ai/providers/{base,local_provider,gemini_provider,factory}.py`, `ai/gemini.py`, `ui/{window,chat,chat_worker,autonomous_worker,speak_worker,settings,settings_service}.py`, `speech/{voice_manager,tts,player}.py`, `avatar/lipsync.py`, `config/{settings,constants}.py`, `developer/performance_debug.py`, tes: `test_local_max_tokens`, `test_speech_toggle`, `test_gui_smoke`, `test_address_memory`, `test_v3_10_*`.

Baseline sebelum perubahan: semua regresi hijau (angka sama dengan handoff; `test_local_max_tokens` = 3 tes di zip ini, bukan 6).

1. **Lifecycle chat (sebelum v4.0):** `MainWindow._handle_send` → `ChatWorker.run` → `Companion.chat()` → `_build_contents` → `provider.generate()` (blocking) → `add_assistant_message` → Routine/Initiative mark → `_schedule_memory_extraction` → `result_ready(str)` → `_on_reply_received` (bubble utuh + `_speak_text` + avatar reaction).
2. **Kesiapan streaming:** Local = LM Studio OpenAI-compatible → SSE (`"stream": true`, baris `data: {...}`, `[DONE]`). `LocalProvider.generate` memakai `requests` tanpa stream; `httpx` sudah dependency proyek (dipakai `ai/gemini.py`/TTS). Gemini = `google-genai`, `generate_content_stream` tersedia.
3. **Timeout:** `LOCAL_PROVIDER_TIMEOUT` sebelumnya dikirim ke `requests.post(timeout=float)` → connect+read per-socket, tetapi karena respons non-stream baru datang setelah SELURUH generasi selesai, praktisnya jadi batas total generasi. Itulah sebab timeout saat server ~3 t/s.
4. **Pemicu autonomous:** `QTimer` 60 dtk di `MainWindow._build_central_widget` → `_handle_autonomous_check` → `AutonomousWorker` → `Companion.check_autonomous_opportunity` (jalur terpisah: `_build_autonomous_contents`).
5. **Bubble:** `ChatArea.add_message` membuat `ChatBubble` (QLabel `bubbleLabel` + QLabel `bubbleTime`) + avatar dalam satu row; lebar label = teks (maks 460), bubble maks 500.

**Selisih spec ↔ kode nyata (dicatat, tidak mengubah maksud spec):**
- Spec menyebut `BaseProvider`/`send()`; kode nyata: `LanguageModelProvider`/`generate()` (`send()` ada di `GeminiClient`). `stream()` ditambahkan pada `LanguageModelProvider` dan `GeminiClient.send_stream()`.
- Spec menyebut "BehaviorEngine post-reply update"; di kode nyata update behavior terjadi **sebelum** generasi (di `_prepare_turn`, sama seperti `chat()` lama). Tidak diubah (spec §2.2: jangan mengubah logika v3.x); tes T04 memverifikasi tepat 1x per giliran.
- `LocalProvider.generate()` tetap `requests` (tes lama & perilaku non-stream tidak berubah); hanya `stream()` memakai `httpx`.

## 3. Arsitektur streaming & timeout

- `LanguageModelProvider.stream()` (default non-abstract: meng-yield hasil `generate()` sebagai 1 chunk → provider/mocks lama tetap kompatibel).
- `LocalProvider.stream()`: SSE lewat `httpx.stream`; `parse_sse_line()` mengabaikan baris kosong/komentar/JSON rusak/`choices` kosong/`delta.content` kosong atau `None`/`reasoning_content`; berhenti di `[DONE]`; frame `{"error":...}` → `ProviderError`. Payload (sampling, `max_tokens`) identik dengan `generate()` lewat `_build_payload()`.
- **Idle timeout:** `httpx.Timeout(connect=10, read=LOCAL_PROVIDER_TIMEOUT, write=30, pool=10)`. `read` = jeda maksimum antar pembacaan socket. Dibuktikan pada koneksi nyata ke server SSE lokal milik tes (timeout 0,6 dtk): 7 token @0,2 dtk (total 1,4 dtk > timeout) **tidak terputus**; 1 token lalu diam 1,5 dtk → `ProviderError` "idle timeout"; tidak ada token pertama dalam timeout → "tidak merespons".
  - *Catatan jujur:* menunggu token **pertama** (server memproses prompt) juga dihitung idle. Jika prompt-processing > `LOCAL_PROVIDER_TIMEOUT`, tetap timeout. Ini keputusan desain yang sengaja tidak diubah tanpa data.
- `GeminiProvider.stream()` via `GeminiClient.send_stream()`; terjemahan error sama dengan `generate()`. Retry `ServerError` hanya sebelum chunk pertama (retry setelahnya akan menggandakan teks di GUI → langsung `ProviderError`).
- `Companion`: `_prepare_turn()` (konteks, **satu-satunya perakit**) dan `_finalize_turn()` dipakai bersama `chat()` dan `chat_stream()`; `_translate_provider_error()` menggantikan 3 blok `except` lama (pesan/exception identik). `chat_stream()` = generator; finalisasi tepat 1x setelah stream habis normal dan balasan tak kosong; selain itu rollback pesan Teacher, tanpa ekstraksi memory. `_provider_stream()` memberi fallback ke `generate()` untuk provider tanpa `stream()`.
- GUI: `ChatWorker` memancarkan `chunk_received(str)` (potongan rapat digabung per `STREAM_UI_FLUSH_INTERVAL_SECONDS=0.05`), lalu `result_ready(str)` (balasan lengkap) sekali; ada `except Exception` jaring pengaman agar input tak terkunci. `ChatArea` punya `start/append/finish/abort_streaming_message` (satu bubble, label diubah di tempat; timestamp disembunyikan selama stream lalu tampil `HH:MM` saat selesai; auto-scroll hanya jika posisi sudah di dasar).
- Suara/Avatar: tidak diubah. `_speak_text(reply)` dan avatar reaction tetap dipanggil dari `_on_reply_received` dengan balasan lengkap → TTS 1x, tetap tergerbang `ARONA_SPEECH_ENABLED`.

## 4. Toggle Autonomous Initiative

- `config/settings.py`: `INITIATIVE_ENABLED` (`ARONA_INITIATIVE_ENABLED`, default `True`; `0/false/no/off` = mati).
- `SettingsService.save_initiative_enabled()` menulis ke `.env` yang sama dengan setting suara.
- UI: tombol **💬/🔕** di baris input chat (di sebelah 🔊/🔇), berlaku langsung tanpa restart. Saat mati `_handle_autonomous_check` langsung return (tanpa `Initiative.update`, tanpa LLM). Independen dari mute suara (dites).
- **Deviasi kecil dari skenario spec D:** toggle ada di bar chat (spec §2.1 membolehkan "Settings page **dan/atau** kontrol header"), bukan di halaman Settings — halaman Settings memakai pola Apply+restart yang tidak cocok untuk toggle instan. Checklist §11-D disesuaikan.
- Race kecil yang diketahui: jika `AutonomousWorker` sedang berjalan saat toggle dimatikan, balasan siklus itu tetap ditampilkan (sudah masuk Conversation).

## 5. File berubah / baru

| File | Alasan |
|---|---|
| `ai/providers/base.py` | `stream()` default pada `LanguageModelProvider` |
| `ai/providers/local_provider.py` | `parse_sse_line`, `_build_payload`, `stream_timeout`, `stream()` (SSE + idle timeout) |
| `ai/providers/gemini_provider.py` | `stream()` + error mapping |
| `ai/gemini.py` | `GeminiClient.send_stream()` |
| `ai/companion.py` | `_prepare_turn/_finalize_turn/_translate_provider_error` (refactor `chat()`), `_provider_stream`, `chat_stream()` |
| `ui/chat_worker.py` | emisi chunk progresif + jaring pengaman |
| `ui/chat.py` | API bubble streaming, `ChatBubble.set_text/set_timestamp` |
| `ui/window.py` | bubble streaming, error-path, tombol & gating inisiatif |
| `ui/settings_service.py` | `save_initiative_enabled` |
| `config/settings.py` | `INITIATIVE_ENABLED` |
| `config/constants.py` | `VERSION="4.0.0"`, konstanta timeout stream & flush UI |
| `test_v4_0_streaming_presence.py` (baru) | 78 tes |
| `V4.0_EXECUTION_REPORT.md` (baru) | laporan ini |

Tidak disentuh (dibuktikan `cmp` vs zip asli): `reference_signals`, `temporal_signals`, `response_calibration`, `conversation_feedback`, `memory_ranking`, `context_builder`, `prompt_builder`, `memory_manager`, `voice_manager`, `initiative.py`. Fungsi `_build_contents`, `_build_autonomous_contents`, `check_autonomous_opportunity`, `_with_address_memory`, `_select_relevant_memories`, `_recent_conversation_anchor_keywords`, `_schedule_memory_extraction` **identik** dengan sumber asli (dibandingkan lewat `inspect.getsource`).

## 6. Hasil tes (jalankan dari root: `python3 <nama>.py`, GUI dengan `QT_QPA_PLATFORM=offscreen`)

| Tes | Total | Failed | Skipped |
|---|---|---|---|
| `test_v4_0_streaming_presence` (baru) | 78 | 0 | 0 |
| `test_v3_10_evidence_consistency` | 31 | 0 | 1 (T14, LLM-controlled — sama seperti sebelumnya) |
| `test_v3_9_context_budget` | 16 | 0 | 5 (pra-ada) |
| `test_v3_8_context_aware_initiative` | 24 | 0 | 4 (pra-ada) |
| `test_v3_7_conversation_feedback` | 27 | 0 | 4 (pra-ada) |
| `test_v3_6_response_calibration` | 24 | 0 | 3 (pra-ada) |
| `test_v3_5_temporal_awareness` | 24 | 0 | 0 |
| `test_v3_4_memory_ranking` | 14 | 0 | 0 |
| `test_v3_3_reference_recall` | 24 | 0 | 0 |
| `test_address_memory` | 16 | 0 | 0 |
| `test_speech_toggle` | 8 | 0 | 0 |
| `test_local_max_tokens` | 3 | 0 | 0 |
| `test_gui_smoke` | 12 | 0 | 0 |

(Skip pada v3.x dihitung dari baris "SKIP" di output; jumlahnya sama dengan baseline/handoff — tidak ada tes yang dilewati atau dilemahkan.)

Tes v4.0 per ID: T01–T08, T09 (ChatArea + MainWindow/ChatWorker nyata), T10, T11, T12, T13. T14 = manual. Satu-satunya soket: server HTTP 127.0.0.1 milik tes (bukti idle-timeout).

**Uji ketahanan tes (mutasi):** (1) finalisasi/ekstraksi dipanggil per-chunk → 6 tes gagal; (2) `read` timeout dipaksa 0,05 dtk → tes koneksi nyata crash (exit 1); (3) rollback di `finally` dimatikan → 2 tes gagal. File dikembalikan identik setelahnya.

Catatan proses: 4 kegagalan awal di tes GUI ternyata artefak tes (`deleteLater` belum diproses event loop saat menghitung bubble); tes diperbaiki dengan flush deferred-delete dan `abort_streaming_message` kini juga `hide()+setParent(None)` agar bubble hilang seketika. Tidak ada asersi yang dilonggarkan.

## 7. `py_compile` / import
`python3 -m py_compile` pada semua file berubah/baru: OK. Import `ai.companion, ai.providers.factory, ui.chat, ui.chat_worker, config.*`: OK.

## 8. `CONVERSATION_HISTORY_MAX_MESSAGES` tetap `None` (default; dites T13).
## 9. `database/memory.db`: SHA-256 identik dengan zip asli; skema = skema `MemoryManager` (T13). Tidak ada perubahan skema/data.
## 10. Local & Gemini berbagi konteks aplikasi yang identik: satu `_prepare_turn`, tanpa percabangan per-provider (T02, T08; pemeriksaan sumber).

## 11. Checklist manual `main_gui.py` — B–F dilaporkan aman oleh Teacher; A menunggu konfirmasi eksplisit
Salin file ke proyek, restart `main_gui.py`.
- [ ] **A. Streaming:** kirim "Jelaskan cara kerja JWT refresh token langkah demi langkah" (Local, lalu Gemini). Bubble muncul (placeholder "…"), teks terisi bertahap tanpa freeze & tanpa bubble menyempit; `HH:MM` muncul di akhir; input aktif lagi.
- [ ] **B. Local lambat:** dengan `LOCAL_PROVIDER_TIMEOUT` (mis. 120–400) kirim prompt panjang; selama token tetap datang koneksi tidak putus melewati titik timeout lama.
- [ ] **C. Suara:** 🔊 aktif → TTS bicara **sekali** setelah teks selesai, lip-sync/ekspresi VTube normal. Klik 🔇 → teks tetap mengalir, tanpa suara. Coba juga klik 🔇 saat TTS sedang bicara.
- [ ] **D. Inisiatif:** klik 💬→🔕 (🔊 tetap nyala), biarkan idle > 60 dtk: Arona tidak memulai obrolan. Tutup & buka ulang aplikasi: tetap 🔕 (cek `ARONA_INITIATIVE_ENABLED=false` di `.env`). Klik lagi → 💬, perilaku proaktif kembali.
- [ ] **E. Carry-over v3.10:** panggilan "Kepin-sensei" dipakai pada balasan streaming; Memory GUI: ekstraksi muncul 1x setelah stream selesai, tanpa duplikat/fragmen kalimat.
- [ ] **F. Putus di tengah:** matikan LM Studio saat balasan mengalir → teks parsial bertanda "[balasan terputus]" + bubble error, input aktif lagi, pesan berikutnya normal.
- [ ] Settings menampilkan Version 4.0.0.

## 12. Keterbatasan & langkah berikut
- Belum diverifikasi di perangkat nyata: bentuk SSE LM Studio sebenarnya (diuji lawan server tiruan, format OpenAI standar) dan bentuk chunk `google-genai` sebenarnya (diuji dengan objek tiruan `.text`/`.candidates`). Kelancaran visual, ~3 t/s, sinkron TTS/Live2D = manual.
- Jalur **mikrofon (VoiceWorker → `VoiceManager.stop_recording_and_respond` → `companion.chat`)** dan CLI `main.py` tetap non-streaming (di luar scope spec §2.1).
- Teks parsial pada stream yang putus ditampilkan di GUI tetapi **tidak** ada di Conversation/memory; pesan Teacher di-rollback, jadi Teacher perlu mengirim ulang.
- Flush UI digabung per 50 ms dan dipicu saat chunk datang (bukan timer): stall tepat setelah chunk yang digabung dapat menunda tampilan potongan itu sampai chunk berikutnya/akhir stream.
- Developer Dashboard tidak diubah (spec §8: opsional). Tidak ada estimasi t/s.
- Rekomendasi berikutnya: **v4.1 — Cross-Session Continuity & Episode Memory** (spec belum ditulis di sini).
