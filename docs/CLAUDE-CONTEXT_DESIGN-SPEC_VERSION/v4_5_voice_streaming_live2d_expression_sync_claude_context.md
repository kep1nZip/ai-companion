# V4.5 — Voice Streaming & Live2D Expression Sync — Execution Report

## 1. Status akhir
**CONDITIONAL PASS.** Semua tes otomatis, cek offscreen GUI, `py_compile` dan import check lulus (0 gagal). Verifikasi manual Windows (mic/TTS/VTube Studio, §10) = **NOT YET VERIFIED** sampai Teacher melapor.

## 2. Temuan Phase 0 (audit tanpa ubah kode) & file yang diperiksa
Diperiksa: `speech/{voice_manager,tts,player,stt/whisper,recorder}.py`, `ui/{voice_worker,voice,window,chat_worker,action_worker,avatar_worker,chat}.py`, `avatar/*` (vtube, avatar_manager, lipsync, expression, parameter_mapper, mouth_mapper, audio_analyzer, idle), `config/{constants,settings}.py`, `config/vtube_model_config.json`.

1. **Lifecycle voice (sebelum v4.5):** mic stop → STT → `Companion.chat()` (blocking, tanpa stream) → `_speak(reply)` di thread worker → baru `reply_ready(user, reply)` → `MainWindow._on_voice_reply` menambah 2 bubble sekaligus + `request_reaction` + `apply_mood`. Akibat: tak ada teks sampai balasan penuh + TTS selesai; rawan timeout di model lokal lambat. Jika streaming ditambahkan tanpa hati-hati, risiko bubble ganda (streaming + `_on_voice_reply`) dan TTS ganda (`_speak` di manager + `_speak_text` di window) — keduanya dihindari (lihat §3).
2. **Paritas action outcome:** `ChatWorker` memancarkan `result_ready(clean_reply)` lalu `action_outcome(TurnActionOutcome)` ke `MainWindow._on_action_outcome`. Jalur voice lama memang memanggil `consume_turn_outcome()` di `_on_voice_reply`, tetapi tidak memakai stream dan tidak membatalkan kartu lama saat ucapan baru. `VoiceStreamWorker` kini memancarkan sinyal yang sama dengan `ChatWorker`.
3. **Avatar/VTube Studio:** (a) `react_to_reply` memicu hotkey tiap balasan tanpa dedup; (b) balasan `APIError` VTS (hotkey tak ada di model bawaan) diabaikan lalu dicatat "Hotkey dipicu" (sukses palsu); (c) `run_forever` mencatat **WARNING** tiap 5 dtk saat VTS offline; (d) kegagalan `update_parameter_layer` mencatat **WARNING tiap frame lip-sync (~50 ms)** saat koneksi putus, dan putus tak pernah terdeteksi oleh loop (state tetap READY, tak sambung ulang); (e) `state` bisa ditimpa ke READY oleh `finally` setelah putus; (f) `recv()` tanpa timeout bisa menggantung selamanya; (g) lip-sync tak bisa dihentikan: mute/stop suara tidak menutup mulut dan animasi baru bisa menimpa animasi lama. Tidak ada pemanggilan avatar per-chunk di kode lama (hanya per balasan). Parameter mulut di config = `MouthOpen` (parameter standar VTS, jalan di model bawaan).
4. Catatan lingkungan: `test_v4_0` pada sandbox mengubah `database/memory.db` salinan zip (membuat tabel additive `session_episodes`; DB asli Teacher sudah punya tabel itu) — perilaku lama, bukan dari v4.5; salinan sandbox saya pulihkan dari zip asli sebelum cek hash akhir.

## 3. Voice streaming, ActionConfirmCard, TTS sekali
- `VoiceManager.stop_recording_and_stream(on_transcript, on_chunk, on_reply)` memakai `Companion.chat_stream()`; STT dipisah ke helper `_stop_and_transcribe()` yang juga dipakai `stop_recording_and_respond()` (perilaku lama utuh, diuji T09). Stream **ditutup eksplisit** (`close()`) saat selesai/gagal → `Companion` rollback giliran parsial.
- `VoiceStreamWorker(VoiceWorker)` (kelas baru di `ui/voice_worker.py`; `VoiceWorker` lama tetap untuk `VoicePage` & tes lama) memancarkan `transcribed_ready`, `chunk_received` (throttle `STREAM_UI_FLUSH_INTERVAL_SECONDS`), `reply_ready(str)` sekali (teks bersih), `action_outcome(object)` (hanya bila ada proposal/catatan), `stream_aborted(str)` (gagal setelah transkrip) / `error_occurred(str)` (gagal sebelum transkrip), plus `except Exception` teratas.
- `MainWindow`: transkrip → batalkan kartu lama, bubble Teacher, SATU bubble Arona streaming; chunk → `append_streaming_chunk`; `reply_ready` → `finish_streaming_message(teks bersih)` (timestamp HH:MM), avatar bereaksi 1x; `action_outcome` → `_on_action_outcome` (kartu yang sama dengan chat teks; tak ada auto-eksekusi). Putus di tengah → `[balasan terputus]` / bubble kosong dibuang + notifikasi netral. Kontrol mic/input dibuka lagi saat worker selesai (setelah suara berhenti) atau langsung saat error, plus jaring pengaman `finished`.
- **TTS:** hanya di `VoiceManager._speak`, sekali, pada teks bersih (`clean_reply`; tag aksi & catatan sistem palsu sudah dibuang Companion), dipanggil SETELAH `on_reply` agar bubble/kartu tidak menunggu suara. Patuh `speech_enabled` (termasuk mute di tengah stream atau saat sintesis).

## 4. Live2D model-agnostic: dedup & reset mulut
- `AvatarManager`: dedup ekspresi berurutan (`_last_expression`), hotkey yang ditolak VTS di-cache (`_missing_hotkeys`, tak dicoba lagi), cache direset tiap (re)connect; `VTubeStudioClient.trigger_hotkey` mengembalikan `False` pada `APIError`; putus koneksi terdeteksi lewat panggilan gagal → INFO sekali, state DISCONNECTED, panggilan berikutnya dilewati, `run_forever` sambung ulang otomatis; VTS offline = INFO sekali lalu DEBUG (tanpa WARNING/ERROR); `recv` diberi timeout (`VTUBE_REQUEST_TIMEOUT_SECONDS = 5.0`).
- Ekspresi dipicu hanya dari `_on_voice_reply_ready` (1x per balasan selesai), tidak pernah per chunk.
- Lip-sync: `LipSyncCoordinator.stop()` + pelacakan task; animasi baru menggantikan yang lama; mulut selalu berakhir `0.0` (selesai/batal/gagal). `VoiceManager(on_speech_stop=...)` dipanggil saat suara selesai & saat mute → `AvatarWorker.stop_lipsync()`.

## 5. File berubah / baru
| File | Alasan |
|---|---|
| `config/constants.py` | `VERSION = "4.5.0"`; `VTUBE_REQUEST_TIMEOUT_SECONDS` |
| `speech/voice_manager.py` | `stop_recording_and_stream`, helper STT bersama, hook `on_speech_stop` |
| `ui/voice_worker.py` | `VoiceStreamWorker` (sinyal streaming, safety except) |
| `ui/window.py` | wiring streaming suara, kartu aksi, `_close_interrupted_stream`, hook stop lip-sync |
| `ui/avatar_worker.py` | `stop_lipsync()` |
| `avatar/vtube.py` | hotkey → bool, timeout request |
| `avatar/avatar_manager.py` | dedup, cache hotkey hilang, deteksi putus, log tenang, sambung ulang |
| `avatar/lipsync.py` | `stop()`, penggantian animasi, penutupan mulut terjamin |
| `test_v4_5_voice_streaming_live2d.py` (baru) | T01–T10 |
| `V4.5_EXECUTION_REPORT.md` (baru) | laporan ini |

`test_v4_4_workspace_inspection.py` tidak perlu diubah (cek versi sudah `>= 4.4.0`).

## 6. Tes (Linux sandbox, `QT_QPA_PLATFORM=offscreen`, `python <file>.py`)
| Suite | Total | Passed | Failed | Skipped |
|---|---|---|---|---|
| test_v4_5_voice_streaming_live2d (baru) | 86 | 86 | 0 | 0 |
| test_v4_4_workspace_inspection | 140 | 140 | 0 | 0 |
| test_v4_3_action_feedback_polish | 58 | 58 | 0 | 0 |
| test_v4_2_safe_desktop_automation | 187 | 187 | 0 | 0 |
| test_v4_1_cross_session_continuity | 91 | 91 | 0 | 0 |
| test_v4_0_streaming_presence | 78 | 78 | 0 | 0 |
| test_v3_10 / v3_9 / v3_8 / v3_7 / v3_6 / v3_5 / v3_4 / v3_3 | 31 / 16 / 24 / 27 / 24 / 24 / 14 / 24 | semua | 0 | – |
| test_address_memory / test_speech_toggle / test_local_max_tokens / test_gui_smoke | 16 / 8 / 3 / 12 | semua | 0 | – |

Suite v3.x lama dan smoke tidak melaporkan jumlah "Passed/Skipped"; angka di atas = "Total" dengan "Failed: 0". Cek mutasi: 12 mutan (hapus throttle, dedup, cache hotkey hilang, penutupan mulut, unlock kontrol, wiring `action_outcome`, hook mute, log WARNING, close stream, penanganan aborted, APIError→sukses, pembatalan kartu) — semua terbunuh (satu mutan `close()` awalnya selamat → tes diperkuat, kini terbunuh). Catatan: jumlah test_v4_4 di Windows Teacher sebelumnya 130 pass + 2 skip; di sandbox Linux 140 — selisih belum saya telusuri.

## 7. py_compile & import
`python3 -m py_compile` pada 9 file `.py` berubah/baru: OK. Import `config.constants, speech.voice_manager, ui.voice_worker, ui.window, ui.avatar_worker, avatar.*` (dengan stub sounddevice/faster_whisper): OK. CRLF konsisten di file lama.

## 8. Invarian
`CONVERSATION_HISTORY_MAX_MESSAGES` tetap `None` (dicek di proses bersih tanpa `.env`). `database/memory.db` tak disentuh oleh tes v4.5 (hash sama sebelum/sesudah); tidak ada tabel baru; `config/vtube_token.json` tak disentuh.

## 9. Paritas Local / Gemini
Jalur voice memakai `Companion.chat_stream()` yang sama; tak ada percabangan per-provider di kode baru. Diuji dengan provider gaya Gemini (tanpa `stream()` asli) vs gaya Local (stream asli): balasan bersih & proposal identik (T01).

## 10. Checklist manual `main_gui.py` — **NOT YET VERIFIED**
- **A (voice streaming & TTS):** versi Settings 4.5.0; 🔊 aktif, tanya multi-kalimat via mic; transkrip muncul dulu, bubble terisi progresif, TTS sekali setelah teks selesai; 🔇 → teks tetap streaming tanpa suara. — NOT YET VERIFIED
- **B (kartu aksi dari suara):** "Tolong bukakan Notepad"/"Cek git status" → balasan tanpa tag mentah, ActionConfirmCard muncul (Jalankan/Tolak). — NOT YET VERIFIED
- **C (VTube Studio bawaan):** mulut bergerak saat TTS & kembali tertutup (0.0) saat selesai; tak ada error walau model tak punya hotkey; tutup VTS → streaming & suara tetap normal. — NOT YET VERIFIED

## 11. Keterbatasan & arah lanjut
- Hotkey ekspresi tetap bergantung nama di `config/vtube_model_config.json`; di model bawaan yang tak punya hotkey itu, ekspresi dilewati diam-diam (hanya lip-sync/idle yang terlihat).
- Mulut ditutup saat suara berhenti, tetapi sinkron waktu lip-sync vs playback tetap perkiraan (dua jalur terpisah); TTS tetap single-pass (sesuai spec, bukan per kalimat).
- Kontrol input tetap terkunci selama TTS berbicara (sama seperti perilaku voice sebelumnya).
- Baseline sandbox direkonstruksi dari zip asli + file hasil v4.0–v4.4.1 (+ replay edit v4.0 untuk provider/settings); seluruh regresi hijau, tetapi file yang tidak berubah dari rekonstruksi itu tidak dikirim ulang.
- Tes manual perangkat keras (mic, audio, VTS sungguhan) hanya bisa dilakukan Teacher.
