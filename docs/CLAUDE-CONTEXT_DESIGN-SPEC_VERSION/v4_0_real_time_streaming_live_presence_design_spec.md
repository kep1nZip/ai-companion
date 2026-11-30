# V4.0 — Real-Time Streaming & Live Presence

## 0. Milestone Identity

**Version:** v4.0  
**Name:** Real-Time Streaming & Live Presence  
**Status:** PLANNED — audit first, implementation strictly bounded to verified contracts  
**Previous milestone:** v3.10 — Evidence Consistency & Conflict Resolution  
**Primary goal:** Transform Arona's conversational delivery from blocking full-response waits into progressive token-by-token streaming (with idle-based chunk timeout resilience for slow local inference) and give Teacher direct GUI control over Arona's proactive autonomous presence, without violating the Architecture Freeze or breaking any v3.3–v3.10 context intelligence.

> **Core principle:** Deliver responses progressively as tokens arrive, measure timeout by stream stall (idle) rather than total generation length, and keep voice, memory extraction, and autonomous initiative cleanly decoupled from token emission.

---

# 1. Why V4.0

Across the v3.x series (`v3.2` through `v3.10`), Arona gained a deterministic, evidence-based context pipeline:

```text
v3.2  Memory Quality & Supersession
v3.3  Contextual Recall & Reference Intelligence
v3.4  Memory Relevance Ranking & Context Quality
v3.5  Temporal Awareness & Task Continuity
v3.6  Adaptive Response Calibration & Conversational Pacing
v3.7  Conversational Feedback & Repair Intelligence
v3.8  Context-Aware Initiative & Proactive Support
v3.9  Adaptive Context Budget & Attention Allocation
v3.10 Evidence Consistency & Conflict Resolution
```

While context assembly is now consistent and scope-aware, two runtime experience bottlenecks remain at the interaction boundary:

1. **Blocking Full-Response Generation & Hard Timeout Sensitivity:** Currently, `Companion.chat()` blocks until the entire LLM completion finishes before updating the GUI. On Teacher's local hardware (`Qwen3-VL-8B` Q4 in LM Studio, sharing one server across chat, memory extraction, and vision), temporary GPU/VRAM throughput drops (~3 t/s) cause long explanations to feel frozen and hit total-request timeouts even while tokens are actively generating.
2. **Lack of User Control Over Proactive Presence:** Arona's autonomous initiative loop checks periodically and speaks proactively without user input. While `v3.10` added a speaker mute toggle (`🔊/🔇` via `ARONA_SPEECH_ENABLED`), Teacher still has no GUI toggle to enable or disable autonomous initiative triggers themselves.

V4.0 inaugurates the v4 major series by upgrading **live interaction responsiveness and presence control** as the foundation before cross-session memory (`v4.1`) and safe desktop automation (`v4.2`).

## 1.1 Required Outcome

At the end of v4.0, we must be able to state—using inspected code, deterministic tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** Progressive chat streaming (Local + Gemini), idle-based stream timeout protection, incremental chat bubble rendering, safe post-stream memory/TTS finalization, and the GUI Autonomous Initiative toggle are implemented and pass all automated + regression suites.
2. **CONDITIONAL PASS:** All application-side streaming, UI, and regression tests pass, while live hardware/provider visual smoothness and TTS/Live2D sync in `main_gui.py` remain marked **NOT YET VERIFIED** awaiting Teacher's Windows runtime test.

Do not bundle v4.1 (cross-session persistence) or v4.2 (desktop automation) into this milestone.

---

# 2. Scope and Non-Goals

## 2.1 In Scope

- **Provider Streaming Interface:** Audit `ai/providers/base.py`, `local_provider.py`, and `gemini_provider.py`; add a clean streaming method (e.g., `stream(contents) -> Iterator[str]`) alongside existing `send(contents)` with automatic fallback if a provider/mock only implements `send()`.
- **Idle-Based Stream Timeout Resilience:** Ensure `LocalProvider` streaming measures timeout per chunk/read idle interval (`LOCAL_PROVIDER_TIMEOUT`) rather than aborting active slow generation mid-sentence, while still respecting `LOCAL_PROVIDER_MAX_TOKENS`.
- **Companion Streaming Orchestration:** Add a streaming chat path in `Companion` (e.g., `chat_stream(...)`) that reuses the exact same `_build_contents()` pipeline (v3.3–v3.10 signals, `_with_address_memory`, `ContextBuilder`, `PerformanceTracker`), yields text deltas progressively, and finalizes `Conversation`, `BehaviorEngine`, and async `MemoryExtractor` only once the complete response is assembled.
- **Incremental GUI Chat Bubble Rendering:** Update `ui/chat_worker.py`, `ui/chat.py`, and `ui/window.py` so Arona's response bubble renders chunks progressively on the Qt main thread without recreating widgets per token, preserving bubble max-width (`460 px`), auto-scroll, status bar feedback, and final `HH:MM` timestamp.
- **Safe Voice & Avatar Boundary:** Keep TTS (`VoiceManager._speak()`) and post-reply avatar expression triggered on the finalized complete reply (respecting `ARONA_SPEECH_ENABLED`), avoiding per-token TTS API calls.
- **Autonomous Initiative GUI Control:** Add `ARONA_INITIATIVE_ENABLED` configuration (`config/settings.py`, `ui/settings_service.py`) and a user-facing toggle in the GUI (Settings page and/or subtle status/header control) so Teacher can pause or resume Arona's proactive autonomous messages independently from voice mute.
- **Version Constant Alignment:** Update stale `VERSION` in `config/constants.py` from `"3.4"` to `"4.0.0"` (or `"4.0"`, matching repository convention) so Settings reflects the current milestone.

## 2.2 Out of Scope

V4.0 must NOT:

- Persist chat history across application restarts or build session summarization (`v4.1` scope).
- Execute OS commands, launch apps, modify files, or implement desktop automation (`v4.2` scope).
- Introduce a second LLM, router LLM, classifier, agent, or planner.
- Add embeddings, vector databases, or RAG infrastructure.
- Modify `database/memory.db` schema, alter Teacher's existing memory records, or change memory supersession rules.
- Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None` by default).
- Alter v3.3–v3.10 deterministic evidence logic (`reference_signals`, `temporal_signals`, `response_calibration`, `conversation_feedback`, `memory_ranking`, `_with_address_memory`).
- Split TTS synthesis into dozens of fragmented per-token requests.
- Turn `Initiative` into a text generator; `Initiative` remains strictly decision-only (`YES/NO`).

---

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```text
Teacher message (GUI / CLI)
      │
      ▼
  Companion  ───────► Existing v3.3–v3.10 Context Pipeline (_build_contents)
      │                 (Conversation, Memory Ranking, Address Pin,
      │                  Reference, Temporal, Calibration, Feedback)
      ▼
  ContextBuilder  ──► Formatting/assembly only (unchanged ownership)
      │
      ▼
  Provider.stream() ► LocalProvider (SSE chunks, idle read timeout)
      │               or GeminiProvider (streaming chunks)
      │               [Fallback to Provider.send() if streaming unsupported]
      ├──► (yields text deltas) ──► ChatWorker signal ──► ChatArea bubble update
      │
      └──► (on stream completion)
              ├──► Conversation.add_assistant_message(full_reply)
              ├──► BehaviorEngine post-reply state update
              ├──► Async MemoryExtractor (single full-reply extraction)
              └──► VoiceManager._speak(full_reply) [gated by SPEECH_ENABLED]
```

Rules:

- `Companion` remains the **single orchestrator**. `ui/` never calls providers directly and never builds prompts or manages conversation history.
- `ContextBuilder` remains **assembly/formatting-focused**; `PromptBuilder` remains **system-prompt-focused**. Neither knows about streaming UI widgets.
- All Qt/PySide6 code (`QThread`, signals/slots, `QLabel`, timers) stays strictly inside `ui/`.
- Context assembly before streaming must remain **100% deterministic and provider-independent** (Local and Gemini receive the exact same assembled `contents`).
- Normal chat streaming and `_build_autonomous_contents()` remain separate flows.

---

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope |
|---|---|---|
| **Token Streaming** | Chunks arrive incrementally from provider → `Companion` yields text deltas → `ChatWorker` emits `chunk_received(str)` → `ChatArea` appends to the active Arona bubble in-place | Normal chat flow; `Companion.chat()` non-streaming method remains intact for CLI/tests |
| **Provider Fallback** | If a provider or test double does not implement `stream()` (or raises `NotImplementedError`), `Companion.chat_stream()` falls back cleanly to `send()` and emits the full text as a single chunk | Provider abstraction layer (`ai/providers/base.py`, `ai/companion.py`) |
| **Idle Timeout vs Total Timeout** | In `LocalProvider`, HTTP read timeout applies to socket idle gap between SSE chunks rather than total response duration, preventing premature disconnects when generation is slow (~3 t/s) but actively progressing | `ai/providers/local_provider.py` |
| **Stream Finalization** | `Conversation` history, `BehaviorEngine` post-turn update, async `MemoryExtractor`, and TTS speech run **once** after the stream finishes cleanly with non-empty text | `ai/companion.py`, `ui/window.py` |
| **Stream Error / Interruption** | If a network/timeout error occurs mid-stream: (a) UI input re-enables cleanly, (b) status bar shows clear error state, (c) partial broken text is not falsely saved as a completed memory extraction, and (d) app never crashes | `ui/chat_worker.py`, `ui/window.py`, `ai/companion.py` |
| **Empty / Whitespace Chunks** | Empty string deltas (`""`) are ignored by UI bubble updates; leading/trailing formatting of the final assembled reply matches non-streaming behavior | `ai/providers/*`, `ui/chat.py` |
| **Autonomous Initiative Toggle** | `ARONA_INITIATIVE_ENABLED` (default `True`) persisted in `.env`; when `False`, autonomous periodic checks skip proactive triggers cleanly without muting normal chat TTS (`ARONA_SPEECH_ENABLED`) | `config/settings.py`, `ui/settings_service.py`, `ui/window.py` / `ui/settings.py` |

## 4.1 No Partial Memory Extraction

Async memory extraction (`_schedule_memory_extraction`) must never run on intermediate chunks. It receives the final `(user_message, full_assistant_reply)` pair only after stream completion so extracted facts remain coherent and LM Studio is not flooded with concurrent requests during active generation.

## 4.2 Voice & Avatar Compatibility

- `VoiceManager._speak()` remains gated by `ARONA_SPEECH_ENABLED` (`🔊/🔇`).
- Streaming updates the text bubble immediately while `VoiceManager` waits for `full_reply` before calling TTS. This preserves Gemini TTS quota, keeps lip-sync audio intact, and ensures clicking `🔇` at any time still silences speech.

## 4.3 Autonomous Initiative Separation

- Disabling Autonomous Initiative via the new GUI toggle stops proactive background turns (`AutonomousWorker` / initiative timer check), whereas `🔊/🔇` only mutes audio output. Both settings persist independently in `.env`.
- `Initiative` itself remains a pure decision engine (`YES/NO`) and never generates text.

---

# 5. Phase 0 — Repository & Streaming/Presence Audit (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

- `ai/companion.py` (`chat`, `_build_contents`, `_build_autonomous_contents`, post-generation hooks, `PerformanceTracker` usage)
- `ai/providers/base.py`, `ai/providers/local_provider.py`, `ai/providers/gemini_provider.py`, `ai/providers/factory.py`
- `ui/window.py`, `ui/chat.py`, `ui/chat_worker.py`, `ui/autonomous_worker.py`, `ui/settings.py`, `ui/settings_service.py`, `ui/theme.py`
- `speech/voice_manager.py`
- `config/settings.py`, `config/constants.py`
- Existing tests: `test_local_max_tokens.py`, `test_speech_toggle.py`, `test_gui_smoke.py`, `test_address_memory.py`, `test_v3_10_evidence_consistency.py`

Produce a Phase 0 audit summary covering:

1. **Current Chat Lifecycle Map:** Exact call chain from `MainWindow._send_message()` → `ChatWorker` → `Companion.chat()` → `Provider.send()` → UI bubble + TTS + memory extraction.
2. **Local & Gemini Streaming Readiness:** Exact HTTP/SDK streaming mechanics available in `LocalProvider` (`httpx` / OpenAI SSE format, handling `<think>` or empty delta frames if any) and `GeminiProvider` (`google-genai` `generate_content_stream`).
3. **Timeout Behavior Audit:** How `LOCAL_PROVIDER_TIMEOUT` is currently passed to `httpx.Client` / `httpx.Timeout` (connect vs read vs write vs pool) and how streaming read timeout prevents false timeouts during slow token generation.
4. **Autonomous Trigger Audit:** Exact timer/worker path in `ui/window.py` (`AutonomousWorker`) where proactive checks are scheduled and triggered.
5. **Bubble Update Audit:** How `ChatArea.add_message()` constructs message widgets and `QLabel#bubbleTime`, and the cleanest minimal API to stream text into the latest Arona bubble.

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

---

# 6. Phase 1 — Deterministic & Mocked Test Matrix

All automated tests must run offline without real network calls, GPU, PortAudio, or VTube Studio (using the established `sys.modules` stubs for `sounddevice` / `faster_whisper` and `QT_QPA_PLATFORM=offscreen` for GUI tests).

Explicitly distinguish **[APP-CONTROLLED]** automated tests from **[LLM/HARDWARE-CONTROLLED]** manual checks:

| ID | Category | Scenario | Expected Invariant |
|---|---|---|---|
| T01 | `[APP-CONTROLLED]` | `Companion.chat_stream()` chunk emission | Yields exact ordered text deltas from provider stream and assembles identical `full_reply` |
| T02 | `[APP-CONTROLLED]` | Context equivalence (`chat` vs `chat_stream`) | Assembled `contents` (v3.3–v3.10 signals + pinned address memory) are byte-for-byte identical between streaming and non-streaming paths |
| T03 | `[APP-CONTROLLED]` | Provider fallback | Provider without `stream()` falls back to `send()` without error and yields full response |
| T04 | `[APP-CONTROLLED]` | Post-stream side effects | `Conversation` history, `BehaviorEngine`, and async `MemoryExtractor` are updated **once** upon completion, never mid-stream |
| T05 | `[APP-CONTROLLED]` | Mid-stream exception / timeout handling | Simulated stream interruption raises/reports cleanly, does not corrupt `Conversation` with half-baked extraction, and leaves `Companion` usable for next turn |
| T06 | `[APP-CONTROLLED]` | `LocalProvider` SSE parsing & timeout config | Parses `data: {"choices":[{"delta":{"content":"..."}}]}` chunks, ignores `[DONE]`/empty deltas, and configures read/idle timeout properly |
| T07 | `[APP-CONTROLLED]` | `GeminiProvider` stream chunk iteration | Iterates SDK stream chunks cleanly and yields non-empty text segments |
| T08 | `[APP-CONTROLLED]` | Provider independence | Local and Gemini streaming paths share the exact same `Companion` context/precedence pipeline |
| T09 | `[APP-CONTROLLED]` | Offscreen GUI incremental bubble update | `ChatArea` creates one Arona bubble, appends multiple chunks in-place, preserves `bubbleTime` (`HH:MM`), and keeps input re-enabled after finish |
| T10 | `[APP-CONTROLLED]` | Voice mute gate preserved during streaming | With `ARONA_SPEECH_ENABLED=False`, streaming completes text in GUI while `VoiceManager._speak()` skips TTS |
| T11 | `[APP-CONTROLLED]` | Autonomous Initiative toggle persistence & gating | `ARONA_INITIATIVE_ENABLED` saves to `.env` via `settings_service`; when `False`, autonomous trigger check is skipped without affecting chat or voice mute |
| T12 | `[APP-CONTROLLED]` | Autonomous flow separation | `_build_autonomous_contents()` remains untouched and separate from `chat_stream()` |
| T13 | `[APP-CONTROLLED]` | History cap & DB invariants | `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`; `database/memory.db` schema is untouched |
| T14 | `[LLM/HARDWARE-CONTROLLED]` | Live slow local generation (~3 t/s) & TTS/VTube sync | Verified manually by Teacher in `main_gui.py` (see §10) |

---

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface small and well-typed:

1. **Provider Layer (`ai/providers/base.py`, `ai/providers/local_provider.py`, `ai/providers/gemini_provider.py`):**
   - Add default `stream(self, contents) -> Iterator[str]` on `BaseProvider` (default implementation yields `self.send(contents)` so all subclasses/mocks remain backward-compatible).
   - Implement real SSE streaming in `LocalProvider.stream()` using `httpx` streaming response with `httpx.Timeout(connect=10.0, read=float(self.timeout), write=30.0, pool=10.0)` so `LOCAL_PROVIDER_TIMEOUT` governs idle time between chunks.
   - Implement `GeminiProvider.stream()` using `client.models.generate_content_stream(...)` yielding text parts safely.
2. **Orchestrator (`ai/companion.py`):**
   - Extract shared pre-turn preparation and post-turn finalization helpers so `chat()` and `chat_stream()` cannot drift in context assembly, `PerformanceTracker` metrics, `Conversation` updates, `BehaviorEngine` updates, or async `MemoryExtractor` scheduling.
   - Ensure `chat_stream()` yields text chunks as they arrive and performs finalization only after the generator exhausts normally.
3. **GUI Streaming & Presence Control (`ui/chat.py`, `ui/chat_worker.py`, `ui/window.py`, `ui/settings.py`, `ui/settings_service.py`, `config/settings.py`, `config/constants.py`):**
   - Add incremental bubble methods in `ui/chat.py` (e.g., `start_streaming_message(sender)` / `append_streaming_chunk(text)` / `finish_streaming_message(timestamp)`) updating the active `QLabel` text in-place without recreating widgets.
   - Update `ChatWorker` to emit `chunk_received(str)` and `finished_reply(str)` (or equivalent clean Qt signals) and re-enable input/send button reliably in both success and error paths.
   - Add `INITIATIVE_ENABLED` (`ARONA_INITIATIVE_ENABLED`, default `True`) in `config/settings.py`, persistence in `ui/settings_service.py`, UI toggle in `ui/settings.py` (and optional compact indicator/toggle in `ui/window.py` if clean and non-intrusive), and gate the periodic autonomous timer in `ui/window.py`.
   - Update `VERSION` in `config/constants.py` to `"4.0.0"`.

Implementation constraints:
- Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.
- Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), constants in `config/constants.py`, and zero duplicate method definitions.
- Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

---

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

If existing `PerformanceTracker` / Developer Dashboard snapshot already displays `provider_generation` latency and context section sizes (`measure_sections()`), keep the dashboard unchanged or expose only truthful streaming telemetry (e.g., `streaming_enabled: bool`) on the existing diagnostic card.

Rules:
- No new dashboard page.
- No fake tokens-per-second estimates or invented quality scores.
- Keep `measure_sections()` in `ai/context_builder.py` 100% consistent with assembled context.

---

# 9. Required Regression Coverage

Create `test_v4_0_streaming_presence.py` covering T01–T13 from §6, and run all existing offline regression suites:

- `test_v4_0_streaming_presence.py` (new)
- `test_v3_10_evidence_consistency.py`
- `test_v3_9_context_budget.py`
- `test_v3_8_context_aware_initiative.py`
- `test_v3_7_conversation_feedback.py`
- `test_v3_6_response_calibration.py`
- `test_v3_5_temporal_awareness.py`
- `test_v3_4_memory_ranking.py`
- `test_v3_3_reference_recall.py`
- `test_address_memory.py`
- `test_speech_toggle.py`
- `test_local_max_tokens.py`
- `test_gui_smoke.py`

Do not weaken or silently skip existing assertions. Any skipped test must have an explicit, justified reason.

---

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Progressive Token Streaming (Local & Gemini)
1. Send a prompt asking for a multi-paragraph explanation (e.g., *"Jelaskan cara kerja JWT refresh token langkah demi langkah"*).
2. Confirm Arona's bubble appears immediately and text fills in smoothly token-by-token without freezing the window or narrowing the bubble prematurely.
3. Confirm final `HH:MM` timestamp appears cleanly and input box re-enables right after completion.

### Scenario B — Slow Local Inference Resilience
1. With `AI_PROVIDER=local` (`qwen3-vl-8b`), send a detailed prompt while GPU is under normal load.
2. Confirm streaming keeps the connection alive past previous hard-timeout points as long as chunks keep arriving within `LOCAL_PROVIDER_TIMEOUT`.

### Scenario C — Voice (`🔊/🔇`) & Avatar Sync After Stream
1. With `🔊` active, send a chat message; confirm TTS speaks the complete reply once streaming finishes (not fragmented word-by-word) and VTube Studio lip-sync/expression works normally.
2. Switch to `🔇` and send another message; confirm text streams normally with zero audio output.

### Scenario D — Autonomous Initiative Toggle
1. Disable **Autonomous Initiative** in Settings (while keeping `🔊` on), save/apply, and leave the app idle past the 60s check interval.
2. Confirm Arona does not initiate unprompted messages while disabled, and that the setting persists after restarting `main_gui.py`.
3. Re-enable Autonomous Initiative and confirm normal proactive behavior resumes.

### Scenario E — v3.10 Carry-Over Verification
1. Verify Teacher's address memory (*"Kepin-sensei"*) is still respected in streamed replies.
2. Verify memory extraction runs once after stream completion in Memory GUI without duplicates or partial-sentence artifacts.

---

# 11. Regression and Compile Requirements

- Run `python3 -m py_compile` across all modified and newly created `.py` files.
- Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.
- Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env` or `database/memory.db`).

---

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED
- Streaming works end-to-end in `LocalProvider`, `GeminiProvider`, `Companion.chat_stream()`, and `ChatArea` GUI.
- Idle-based stream chunk timeout is verified in `LocalProvider`.
- Autonomous Initiative GUI toggle works and persists cleanly in `.env`.
- All v4.0 tests, v3.3–v3.10 regressions, and compile checks pass with 0 failures.
- Manual Windows verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS
- All automated tests, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL
- Context assembly differs between `chat()` and `chat_stream()`, or v3.3–v3.10 signals/address memory regress.
- Partial/mid-stream text triggers premature memory extraction or per-token TTS calls.
- `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `database/memory.db` schema/data is modified.
- Provider-specific branching is added to `Companion` context logic.
- Unapproved v4.1/v4.2 features (cross-session DB, OS automation) are introduced.
- Manual runtime verification is falsely claimed as complete without Teacher's report.

---

# 13. Required Execution Report

Create `V4.0_EXECUTION_REPORT.md` containing:

1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).
2. Phase 0 audit findings and files inspected.
3. Confirmation of streaming architecture and timeout handling (Local & Gemini).
4. Confirmation of Autonomous Initiative toggle behavior and `.env` persistence.
5. Files changed/created and concise justification for each.
6. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.0 and all v3.3–v3.10 regressions.
7. `py_compile` and import check results.
8. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`.
9. Confirmation that `database/memory.db` schema and user records were untouched.
10. Confirmation that Local and Gemini share identical application-side context assembly.
11. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.
12. Known limitations and recommended next step (`v4.1 — Cross-Session Continuity & Episode Memory`, without pre-writing its spec).

---

# 14. Exact Execution Order for Claude

1. Extract the project archive and verify `ARONA_HANDOFF_CONTEXT.md` baseline checks.
2. Complete **Phase 0 audit** across provider, companion, UI, speech, and settings layers with **zero code changes**.
3. Implement `BaseProvider.stream()`, `LocalProvider.stream()` (with idle read timeout), and `GeminiProvider.stream()`.
4. Implement `Companion.chat_stream()` sharing the exact pre/post-turn pipeline with `Companion.chat()`.
5. Update `ui/chat_worker.py`, `ui/chat.py`, and `ui/window.py` for progressive in-place bubble streaming.
6. Add `ARONA_INITIATIVE_ENABLED` setting, persistence, GUI toggle, and `VERSION = "4.0.0"` in `config/constants.py`.
7. Write and run `test_v4_0_streaming_presence.py`, then run all v3.3–v3.10 + smoke/speech/address/token regressions and `py_compile`.
8. Write `V4.0_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.
9. Stop and wait for Teacher's manual `main_gui.py` verification report.

---

# 15. Final Principle

V4.0 brings Arona to life in real time—making her responses flow naturally word-by-word while giving Teacher clear control over when she speaks proactively.

**Audit the pipeline first. Stream the text progressively. Finalize memory and voice once. Never break the deterministic context foundation built in v3.**