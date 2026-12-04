# V4.5 — Voice Streaming & Live2D Expression Sync

## 0. Milestone Identity

**Version:** v4.5

**Name:** Voice Streaming & Live2D Expression Sync

**Status:** PLANNED — audit first, model-agnostic & graceful fallback required

**Previous milestone:** v4.4 — Safe Read-Only Workspace Inspection

**Primary goal:** Upgrade the microphone voice-input pipeline (`VoiceWorker` / `VoiceManager`) to use `Companion.chat_stream()` with progressive chat-bubble streaming, clean action-proposal/system-spoof stripping, and single-pass TTS + model-agnostic VTube Studio expression/lip-sync coordination—working gracefully whether VTube Studio uses a default built-in model or is offline.

> **Core principle:** Unify voice input with the v4.0–v4.4 streaming and action-confirmation pipeline, trigger TTS and VTube Studio expressions cleanly without flooding WebSocket/audio queues during token streaming, and fail gracefully on default or offline Live2D models.

# 1. Why V4.5

Through `v4.0`–`v4.4`, text chat gained real-time token streaming (protecting slow local models from total-generation timeouts), cross-session episode continuity, and GUI-confirmed desktop automation. However, the **microphone voice pipeline** (`VoiceWorker` → `VoiceManager.stop_recording_and_respond()` → `Companion.chat()`) was intentionally left on the legacy non-streaming `Companion.chat()` path in `v4.0`.

Leaving voice input on blocking `Companion.chat()` creates three concrete friction points:

1. **Blocking Delay & Timeout Risk on Voice Turns:** When Teacher speaks into the mic on local `Qwen3-VL-8B` (~3 t/s), the UI waits silently for the entire reply before showing text or speaking, risking `LOCAL_PROVIDER_TIMEOUT` on longer answers.

2. **Disconnected Action Confirmation on Voice Requests:** If Teacher asks via microphone *"Tolong bukakan Notepad"* or *"Cek git status"*, `VoiceWorker` only emits the text reply and never forwards `companion.consume_turn_outcome()` to `MainWindow` to display `ActionConfirmCard`.

3. **Fragile or Chatty Live2D Expression Coupling:** Teacher currently uses a **default built-in VTube Studio model** (not a custom Arona Live2D rig with custom hotkey names). Expression/lip-sync dispatch must be **model-agnostic** (relying on standard Live2D tracking/mouth parameters and safe, deduplicated hotkey/expression lookup with graceful fallback when a hotkey does not exist or VTube Studio is disconnected).

## 1.1 Required Outcome

At the end of v4.5, we must be able to state—using inspected code, deterministic unit/integration tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** Voice input streams progressively into `ChatArea` via `Companion.chat_stream()`, forwards validated `ActionProposal` outcomes to `ActionConfirmCard`, triggers TTS once on clean finalized text (respecting `ARONA_SPEECH_ENABLED`), synchronizes Live2D expressions/lip-sync cleanly without per-chunk WebSocket flooding or errors on default VTube Studio models, and passes all automated + regression tests plus Teacher's manual `main_gui.py` check.

2. **CONDITIONAL PASS:** All automated tests, offscreen GUI checks, and compile checks pass, while live Windows mic/TTS/VTube Studio verification in `main_gui.py` remains marked **NOT YET VERIFIED** awaiting Teacher's report.

# 2. Scope and Non-Goals

## 2.1 In Scope

* **Streaming Voice Pipeline (`speech/voice_manager.py`, `ui/voice_worker.py`, `ui/window.py`):**

  * Add a streaming response method on `VoiceManager` (e.g., `stop_recording_and_stream(...)` or callback-driven streaming wrapper around `companion.chat_stream(transcript)`) while keeping existing `stop_recording_and_respond()` intact for backward compatibility with existing tests.

  * Emit progressive text chunks from `VoiceWorker` (throttled cleanly via `STREAM_UI_FLUSH_INTERVAL_SECONDS`, matching `ChatWorker`), finalize the streaming bubble on completion, and abort/rollback cleanly on stream interruption.

  * Forward `companion.consume_turn_outcome()` from `VoiceWorker` to `MainWindow` so voice-triggered desktop actions (`open_app`, `read_file`, `run_safe_command`, etc.) surface `ActionConfirmCard` identically to typed chat.

* **Single-Pass TTS & Speech Mute Discipline:**

  * Run TTS (`_speak` / `SpeakWorker`) **once** after the full clean reply is finalized (never per chunk), stripping any `[ACTION_PROPOSAL...]` or spoofed `[Catatan sistem...]` markup before synthesis, and strictly obeying `ARONA_SPEECH_ENABLED` (including mid-stream mute toggles).

* **Model-Agnostic Live2D Expression & Lip-Sync Sync (`avatar/` & `ui/window.py`):**

  * Audit `avatar/` (`vtube_client.py`, `expression_mapper.py`, `lipsync.py`, or equivalent files discovered in Phase 0).

  * Ensure emotion/expression updates fire **at turn boundaries** (e.g., an optional subtle "thinking/listening" state when processing starts and the resolved emotion expression once on reply finalization—**never** firing hotkey triggers on every streamed token).

  * Deduplicate redundant expression triggers (skip re-triggering if the target expression/hotkey is already active) and handle missing hotkeys on default VTube Studio models (or disconnected VTube Studio WebSocket) silently at `DEBUG`/`INFO` level without raising exceptions or spamming `WARNING`/`ERROR` logs.

  * Ensure lip-sync drives standard Live2D `MouthOpenY` parameter safely during TTS playback and resets mouth openness cleanly to `0.0` when speech finishes or stops.

* **Version Alignment:** Update `VERSION` in `config/constants.py` from `"4.4.0"` to `"4.5.0"`.

## 2.2 Out of Scope

V4.5 must NOT:

* Implement sentence-by-sentence streaming TTS audio synthesis (TTS stays single-pass on the finalized clean reply to avoid audio queue stutter and VRAM contention with local Whisper + Qwen3-VL-8B).

* Require custom Arona Live2D `.model3.json` files, custom VTube Studio plugins beyond existing WebSocket integration, or hardcoded Arona-only hotkey names.

* Change `AutomationPolicy` rules, workspace allowlists, `ActionConfirmCard` security gates, or `SessionEpisode` logic.

* Introduce a second LLM, embeddings, vector DB, or new SQLite tables.

* Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None`).

* Alter v3.3–v3.10 context precedence rules or autonomous flow isolation.

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```
Teacher clicks Mic & speaks ──► VoiceManager (Whisper STT -> transcript)
      │
      ▼
  VoiceWorker (Background QThread)
      ├──► Emits transcribed_ready(transcript) ──► MainWindow adds user bubble
      ├──► Iterates Companion.chat_stream(transcript)
      │      ├──► Throttled chunk_received(delta) ──► ChatArea progressive bubble
      │      └──► Companion._finalize_turn() strips action/spoof tags
      ├──► Emits reply_ready(clean_reply) + action_outcome(...)
      │      ├──► MainWindow finalizes bubble + shows ActionConfirmCard (if any)
      │      ├──► Avatar/VTubeController updates expression ONCE (model-agnostic,
      │      │    deduplicated, safe no-op if hotkey missing / VTS offline)
      │      └──► VoiceManager / SpeakWorker runs TTS ONCE (if SPEECH_ENABLED)
      │             └──► LipSync modulates MouthOpenY -> resets to 0.0 on stop


```

Rules:

* `Companion` remains the **single orchestrator**. `speech/` and `avatar/` never assemble prompts, never query `MemoryManager`, and never execute desktop automation.

* `ui/` remains strictly presentation/worker wiring; `MainWindow` owns `ChatArea` bubble lifecycle and delegates approved actions to `Companion.execute_approved_action()`.

* `avatar/` must remain **100% fault-tolerant** when VTube Studio is closed, unauthenticated, or loaded with a default starter avatar lacking custom emotion hotkeys.

* Streaming voice turns and typed chat turns share the exact same `Companion.chat_stream()` context, memory extraction, episode watermark, and action validation logic.

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope | 
| ----- | ----- | ----- | 
| **Progressive Voice Reply** | `VoiceWorker` streams reply chunks into `ChatArea` using the same `start/append/finish/abort_streaming_message` bubble API as `ChatWorker`, finalizing `HH:MM` timestamp on completion | `ui/voice_worker.py`, `ui/window.py`, `speech/voice_manager.py` | 
| **Stream Error & Rollback Safety** | If `chat_stream()` fails mid-stream during a voice turn, `ChatArea` marks partial text `[balasan terputus]` (or aborts empty bubble), emits a neutral error notice, and `Companion` rolls back the partial turn | `speech/voice_manager.py`, `ui/voice_worker.py`, `ui/window.py` | 
| **Voice Action Card Parity** | Voice requests that produce a validated `ActionProposal` emit `action_outcome` to `MainWindow` so `ActionConfirmCard` appears just like typed chat | `ui/voice_worker.py`, `ui/window.py` | 
| **Single-Pass Clean TTS** | TTS synthesizes the finalized clean reply **at most once** after streaming ends, never speaks raw `[ACTION_PROPOSAL...]` or `[Catatan sistem...]` markup, and respects `ARONA_SPEECH_ENABLED` | `speech/voice_manager.py`, `ui/window.py` | 
| **Model-Agnostic Live2D Sync** | VTube Studio emotion/expression dispatch fires at most once per completed turn (never per chunk), skips duplicate consecutive expressions, and degrades gracefully when a hotkey is absent on a default model or VTS is offline | `avatar/*`, `ui/window.py` | 
| **Clean Lip-Sync Reset** | When TTS playback completes or is interrupted/muted, lip-sync resets `MouthOpenY` cleanly to `0.0` without hanging threads | `avatar/lipsync.py` (or avatar module verified in Phase 0) | 

## 4.1 Handling Default VTube Studio Models

Default VTube Studio avatars (such as *Akari*, *Chitose*, *Hiyori*, etc.) support standard face/mouth tracking parameters (`MouthOpenY`, `FaceAngleX`, `FaceAngleY`, `FaceAngleZ`, `EyeOpenLeft`, `EyeOpenRight`) out of the box, while their configured hotkeys vary per model or may be empty.

Therefore:

* Lip-sync and subtle head/idle motion via standard Live2D parameters work immediately even on a default VTube Studio model.

* Emotion hotkey triggers must query/check available hotkeys (or catch missing-hotkey responses gracefully), cache/deduplicate the active expression state, and **never** raise unhandled exceptions or flood logs when a default avatar lacks a matching hotkey name.

# 5. Phase 0 — Repository & Voice/Avatar Audit (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

* `speech/voice_manager.py`, `speech/tts.py`, `speech/player.py`, `speech/stt.py` (exact recording, transcription, reply generation, and TTS playback flow)

* `ui/voice_worker.py` and `ui/window.py` (exact signals, slots, bubble creation, and avatar/TTS calls for voice turns vs typed chat turns)

* All files in `avatar/` (`vtube_client.py`, `expression_mapper.py`, `lipsync.py`, `__init__.py`, etc.)

* `ui/chat_worker.py` (reference implementation for `STREAM_UI_FLUSH_INTERVAL_SECONDS` throttling and `action_outcome` emission)

* `config/constants.py` and `config/settings.py`

Produce a Phase 0 audit summary covering:

1. **Voice Turn Lifecycle Audit:** Exact sequence from mic stop → STT → LLM → GUI bubble → TTS → avatar in `VoiceManager`, `VoiceWorker`, and `MainWindow`, noting any duplicate or conflicting bubble/TTS calls if streaming is introduced.

2. **Action Outcome Parity Audit:** How `ChatWorker` emits `action_outcome` to `MainWindow._on_action_outcome` and what signals `VoiceWorker` needs so voice-triggered actions show `ActionConfirmCard` cleanly.

3. **Avatar & VTube Studio Audit:** Exact classes/methods in `avatar/` that connect to VTube Studio, trigger expressions/hotkeys, and drive lip-sync, identifying any per-chunk call risks, missing-hotkey errors on default models, or unclosed mouth parameters.

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

# 6. Phase 1 — Deterministic & Mocked Test Matrix

All automated tests must run offline without real microphones, PortAudio hardware, audio output devices, or a running VTube Studio instance (using mocks/stubs for audio and WebSocket layers).

Explicitly distinguish `[APP-CONTROLLED]` automated tests from `[LLM/HARDWARE-CONTROLLED]` manual checks:

| ID | Category | Scenario | Expected Invariant | 
| ----- | ----- | ----- | ----- | 
| T01 | `[APP-CONTROLLED]` | Streaming voice reply lifecycle (`VoiceManager` + `VoiceWorker`) | Transcript emits first, followed by throttled `chunk_received` deltas from `Companion.chat_stream()`, and final clean reply once | 
| T02 | `[APP-CONTROLLED]` | GUI progressive bubble updates on voice turn (offscreen) | `MainWindow` creates user bubble from transcript, streams assistant chunks into a single `ChatBubble`, and finalizes `HH:MM` timestamp without duplicate bubbles | 
| T03 | `[APP-CONTROLLED]` | Voice stream mid-reply interruption & rollback | Stream failure mid-reply marks partial bubble `[balasan terputus]`, emits neutral error notice, re-enables mic/input controls, and rolls back partial turn in `Companion` | 
| T04 | `[APP-CONTROLLED]` | Voice-triggered `ActionConfirmCard` parity | Voice transcript requesting an allowlisted action emits `action_outcome` and renders `ActionConfirmCard` in `MainWindow` without auto-executing | 
| T05 | `[APP-CONTROLLED]` | Single-pass TTS & mute gate on streaming voice turn | TTS is invoked **at most once** with clean finalized text (markup stripped), and **zero times** when `ARONA_SPEECH_ENABLED=False` | 
| T06 | `[APP-CONTROLLED]` | Live2D expression dispatch rate & deduplication | Streaming 20 chunks triggers emotion expression dispatch **at most once** upon turn completion (never per chunk), and skips duplicate consecutive triggers | 
| T07 | `[APP-CONTROLLED]` | Graceful fallback on default/offline VTube Studio model | Missing hotkey on default VTube Studio model or disconnected WebSocket completes cleanly without exceptions or error spam | 
| T08 | `[APP-CONTROLLED]` | Lip-sync `MouthOpenY` reset on speech end/stop | Lip-sync modulates mouth parameter during active speech and resets `MouthOpenY` to `0.0` when speech completes or is stopped | 
| T09 | `[APP-CONTROLLED]` | Backward compatibility of `stop_recording_and_respond()` | Existing non-streaming `VoiceManager.stop_recording_and_respond()` continues to work intact | 
| T10 | `[APP-CONTROLLED]` | Version & core invariants | `VERSION == "4.5.0"`, `CONVERSATION_HISTORY_MAX_MESSAGES is None`, and Teacher's `database/memory.db` file hash is untouched | 
| T11 | `[LLM/HARDWARE-CONTROLLED]` | Live Windows mic streaming, TTS, and default VTube Studio sync | Verified manually by Teacher in `main_gui.py` (see §10) | 

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface clean, modular, and well-typed:

1. **Constants (`config/constants.py`):**

   * Update `VERSION = "4.5.0"`.

   * Add any minimal avatar/expression deduplication constant if needed (e.g., `AVATAR_EXPRESSION_COOLDOWN_SECONDS` or default mouth reset value `0.0`).

2. **Streaming Voice Support (`speech/voice_manager.py`, `ui/voice_worker.py`):**

   * Add `stop_recording_and_stream(...)` (or equivalent streaming generator/callback method) on `VoiceManager` using `companion.chat_stream(transcript)`, running TTS once on the finalized clean reply when `speech_enabled` is `True`.

   * Update `VoiceWorker` to emit `transcribed_ready(str)`, throttled `chunk_received(str)`, `reply_ready(str)`, `action_outcome(object)`, and clean `error_occurred(str)` / `stream_aborted(str)` signals, plus a top-level safety `except Exception` so GUI controls never stay locked.

3. **MainWindow Voice Streaming & Action Wiring (`ui/window.py`):**

   * Connect `VoiceWorker` streaming signals to `ChatArea` (`start_streaming_message`, `append_streaming_chunk`, `finish_streaming_message`, `abort_streaming_message`) and `_on_action_outcome`, mirroring `ChatWorker` behavior cleanly.

4. **Model-Agnostic Live2D Expression & Lip-Sync Hardening (`avatar/*`):**

   * Ensure expression triggers are deduplicated, rate-safe (once per finalized reply, never per token chunk), and resilient when hotkeys are missing on default VTube Studio models or when VTube Studio is offline.

   * Ensure lip-sync resets `MouthOpenY` to `0.0` cleanly on playback stop/completion.

Implementation constraints:

* Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.

* Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), and zero duplicate method definitions.

* Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

No new dashboard page is required. Existing read-only diagnostics remain intact without adding hardware/avatar controls to the Dashboard.

# 9. Required Regression Coverage

Create `test_v4_5_voice_streaming_live2d.py` covering T01–T10 from §6, and run all existing offline regression suites:

* `test_v4_5_voice_streaming_live2d.py` (new)

* `test_v4_4_workspace_inspection.py`

* `test_v4_3_action_feedback_polish.py`

* `test_v4_2_safe_desktop_automation.py`

* `test_v4_1_cross_session_continuity.py`

* `test_v4_0_streaming_presence.py`

* `test_v3_10_evidence_consistency.py`

* `test_v3_9_context_budget.py`

* `test_v3_8_context_aware_initiative.py`

* `test_v3_7_conversation_feedback.py`

* `test_v3_6_response_calibration.py`

* `test_v3_5_temporal_awareness.py`

* `test_v3_4_memory_ranking.py`

* `test_v3_3_reference_recall.py`

* `test_address_memory.py`

* `test_speech_toggle.py`

* `test_local_max_tokens.py`

* `test_gui_smoke.py`

Adjust any strict `VERSION == "4.4.0"` check in `test_v4_4_workspace_inspection.py` to `>= "4.4.0"` without weakening any functional or security assertion.

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Voice Input Streaming & TTS

1. Open `main_gui.py` (verify Settings displays `Version 4.5.0`), enable speaker `🔊`, click the microphone button, ask a multi-sentence question (e.g., *"Jelaskan bedanya access token dan refresh token"*), and stop recording.

2. Confirm your transcribed message appears first, Arona's reply bubble fills progressively token-by-token without freezing, and TTS speaks **once** after the text completes.

3. Toggle speaker to `🔇` and repeat a voice question; confirm text still streams cleanly with zero audio output.

### Scenario B — Voice-Triggered Action Confirmation Card

1. Using the microphone, say *"Tolong bukakan Notepad"* (or *"Cek git status"*).

2. Confirm Arona's reply streams cleanly without raw action tags and `ActionConfirmCard` appears above the input bar ready for **Jalankan / Tolak**.

### Scenario C — Default VTube Studio Model Sync (and Offline VTS Resilience)

1. With VTube Studio open using a **default built-in model** (and API plugin connected), send a cheerful or curious message (via text or voice) and observe:

   * Mouth movement (`MouthOpenY`) animates smoothly during TTS playback and returns cleanly to closed (`0.0`) when speech finishes.

   * No crashes or error floods occur if the default model lacks custom emotion hotkeys.

2. Close VTube Studio completely and send another message; confirm `main_gui.py` continues streaming and speaking normally with zero errors.

# 11. Regression and Compile Requirements

* Run `python3 -m py_compile` across all modified and newly created `.py` files.

* Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.

* Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env`, `database/memory.db`, or `config/vtube_token.json`).

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED

* Voice input streams progressively into `ChatArea` via `Companion.chat_stream()`, handles mid-stream failures cleanly, and surfaces `ActionConfirmCard` for voice-requested actions.

* TTS runs at most once per completed turn on sanitized text and strictly obeys `ARONA_SPEECH_ENABLED`.

* VTube Studio expression/lip-sync dispatch is deduplicated, rate-safe (never per-chunk), resets `MouthOpenY` to `0.0` on stop, and fails gracefully on default or offline VTube Studio models.

* All v4.5 tests, v4.0–v4.4 + v3.3–v3.10 regressions, and compile checks pass with 0 failures.

* Manual Windows verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS

* All automated tests, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL

* Voice streaming triggers TTS multiple times per turn or speaks raw `[ACTION_PROPOSAL...]` / `[Catatan sistem...]` markup.

* VTube Studio expression hotkeys are fired per streamed chunk or crash/spam errors when a default model lacks custom hotkeys or VTS is closed.

* `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `database/memory.db` schema/data is altered.

* Manual runtime verification is falsely claimed as complete without Teacher's report.

# 13. Required Execution Report

Create `V4.5_EXECUTION_REPORT.md` containing:

 1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).

 2. Phase 0 audit findings and files inspected.

 3. Summary of streaming voice pipeline, `ActionConfirmCard` parity, and single-pass TTS behavior.

 4. Summary of model-agnostic Live2D expression deduplication and lip-sync reset behavior.

 5. Files changed/created and concise justification for each.

 6. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.5 and all v4.0–v4.4 + v3.3–v3.10 regressions.

 7. `py_compile` and import check results.

 8. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None` and `database/memory.db` original schema/records were untouched.

 9. Confirmation that Local and Gemini share identical streaming/action/expression behavior.

10. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.

11. Known limitations and potential future directions (without pre-writing an unrequested spec).

# 14. Exact Execution Order for Claude

1. Extract the current project archive (containing v4.4 + v4.4.1 changes) and verify baseline `v4.4` tests pass.

2. Complete **Phase 0 audit** across `speech/*`, `ui/voice_worker.py`, `ui/window.py`, `avatar/*`, and `config/` with **zero code changes**.

3. Update `config/constants.py` (`VERSION = "4.5.0"`).

4. Implement streaming voice response in `speech/voice_manager.py` and `ui/voice_worker.py` (preserving `stop_recording_and_respond()` backward compatibility) and wire progressive bubble updates + `action_outcome` in `ui/window.py`.

5. Harden `avatar/*` expression deduplication, missing-hotkey resilience for default VTube Studio models, and clean `MouthOpenY = 0.0` lip-sync reset.

6. Write and run `test_v4_5_voice_streaming_live2d.py`, then run all `v4.0`–`v4.4` + `v3.3`–`v3.10` + smoke/speech/address/token regressions and `py_compile`.

7. Write `V4.5_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.

8. Stop and wait for Teacher's manual `main_gui.py` verification report.

# 15. Final Principle

V4.5 brings voice and avatar presence into full alignment with Arona's streaming, memory, and safe automation architecture—remaining responsive on local hardware and graceful even with a starter Live2D avatar.

**Audit first. Stream voice turns cleanly. Speak once on finalized prose. Keep Live2D sync model-agnostic and fault-tolerant.**