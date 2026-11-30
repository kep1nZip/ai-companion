# V4.1 — Cross-Session Continuity & Episode Memory

## 0. Milestone Identity

**Version:** v4.1

**Name:** Cross-Session Continuity & Episode Memory

**Status:** PLANNED — audit first, implementation strictly bounded to verified contracts

**Previous milestone:** v4.0 — Real-Time Streaming & Live Presence

**Primary goal:** Enable Arona to carry compact, bounded episodic continuity across application restarts—remembering recent session topics, unfinished work, and conversational milestones—without replaying raw transcripts, bloating the local 8,192-token context window, or breaking the Architecture Freeze.

> **Core principle:** Persist concise session episodes at session boundaries, inject only bounded recent episode continuity into fresh sessions, and guarantee fast, non-blocking shutdown even when the local LLM server is offline.

# 1. Why V4.1

Up through `v4.0`, Arona's memory architecture has two distinct layers:

1. **In-Memory `Conversation` (`ai/conversation.py`):** Holds the active session's turn-by-turn messages, cleared completely whenever `main_gui.py` or `main.py` exits.
2. **Atomic Fact Memory (`database/memory.db` via `MemoryManager` & `MemoryExtractor`):** Extracts isolated long-term facts (identity, preferences, relationships, project facts) asynchronously after turns.

Because atomic facts strip away narrative flow, closing and reopening the app creates a cold-start gap:

- Teacher finishes a debugging session on a specific module or discusses an ongoing plan, closes the app, and reopens it the next day.
- Unless Teacher happens to trigger a keyword match against an atomic memory, Arona greets Teacher with zero awareness of what they were just doing in the previous session.
- Conversely, dumping raw multi-session chat logs into `Conversation` would violate the v3.9 token budget discipline and degrade prompt processing speed on Teacher's local `Qwen3-VL-8B` Q4 model (8,192 context window per slot).

**V4.1 bridges this gap** by introducing lightweight **Episode Memory (Cross-Session Continuity)**—a structured, compact summary of recent sessions that bridges one session to the next while keeping prompt overhead strictly bounded.

## 1.1 Required Outcome

At the end of v4.1, we must be able to state—using inspected code, deterministic tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** Session episode capture (LLM-assisted with deterministic offline fallback), additive persistence safe for Teacher's existing `database/memory.db`, bounded episode injection into new sessions via `Companion` + `ContextBuilder`, neutral error wording cleanup, and full regression tests pass, plus Teacher confirms manual `main_gui.py` restart continuity.
2. **CONDITIONAL PASS:** All automated tests, offscreen GUI checks, and compile checks pass, while live Windows shutdown/restart verification in `main_gui.py` remains marked **NOT YET VERIFIED** awaiting Teacher's report.

Do not pull `v4.2` (Desktop Automation) into this milestone.

# 2. Scope and Non-Goals

## 2.1 In Scope

- **Session Episode Persistence (Additive & Non-Destructive):** Audit `database/memory_manager.py`, `database/persistence_helper.py`, `ui/memory.py`, and `ui/memory_service.py`; store compact session episode records safely (e.g., via an additive `session_episodes` table using `CREATE TABLE IF NOT EXISTS` in `MemoryManager` or a dedicated episode store) without altering or migrating existing `memories` rows.
- **Session Boundary Capture & Safe Shutdown:** Capture a session episode when a meaningful session ends (e.g., `MainWindow.closeEvent` or explicit `/clear` / session reset when the conversation meets a minimum turn threshold). Must enforce a short bounded timeout and fall back to a deterministic rule-based summary if the LLM provider is unreachable or slow so app exit never hangs.
- **Bounded Cross-Session Context Injection:** When a new session begins (or has minimal current turns), retrieve at most the `N` most recent relevant/fresh episode summaries (e.g., `CROSS_SESSION_EPISODE_LIMIT = 2`, `CROSS_SESSION_EPISODE_MAX_CHARS` bounded) and format them through `ContextBuilder` as a clearly labeled `[Konteks sesi sebelumnya]` / `[Previous Session Continuity]` section.
- **Temporal & Relevance Hygiene:** Include session timestamps/relative age (reusing existing clock/temporal helpers where appropriate) so Arona knows whether the previous episode was 10 minutes ago or 3 days ago, and decay/omit stale episodes beyond a configurable TTL (`CROSS_SESSION_EPISODE_TTL_DAYS`).
- **Minor v4.0 Carry-Over Polish:** Neutralize hardcoded `"Teacher"` strings in `ui/chat_worker.py` error fallback messages so error banners do not contradict custom address preferences (such as *"Kepin-sensei"*), and update `VERSION` in `config/constants.py` to `"4.1.0"`.

## 2.2 Out of Scope

V4.1 must NOT:

- Replay raw turn-by-turn chat history across restarts (`Conversation` remains session-scoped in-memory).
- Execute OS commands, launch apps, modify workspace files, or implement desktop automation (`v4.2` scope).
- Introduce embeddings, vector databases, semantic similarity models, or RAG frameworks.
- Add a second always-on LLM call per chat turn (episode summarization runs **only** at session boundary / reset, never during normal turn generation).
- Delete, overwrite, or re-categorize Teacher's existing rows in the `memories` table of `database/memory.db`.
- Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None` by default).
- Alter v3.3–v3.10 evidence precedence rules, `_with_address_memory()`, or `v4.0` streaming/initiative toggle mechanics.
- Turn `Initiative` into a text generator (`Initiative` remains strictly `YES/NO`).

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```
Session N (Active Chat)
  └──► Companion + Conversation (in-memory turns)
         │
         ▼ (on clean shutdown / explicit session reset, if turns >= min_turns)
       Episode Summarizer (Companion / MemoryWorker helper)
         ├──► Try configured memory provider (short bounded timeout)
         └──► Fallback to deterministic topic/turn extractor if offline/timeout
                │
                ▼
       MemoryManager / Episode Store (additive table, bounded retention)

Session N+1 (Fresh Startup)
  └──► Teacher sends message (or autonomous check runs)
         │
         ▼
       Companion._prepare_turn() / _build_contents()
         ├──► Existing v3.3–v3.10 signals + Address Pin + Memory Ranking
         └──► Recent Episode Loader (max 2 fresh episodes, read-only)
                │
                ▼
       ContextBuilder (formats optional Previous Session section;
                       updates measure_sections() truthfully)
                │
                ▼
       Provider.stream() / Provider.generate() (Local & Gemini identical context)
```

Rules:

- `Companion` remains the **single orchestrator**. `ui/` never builds prompts, never queries SQLite directly for context, and never calls LLM providers directly.
- `ContextBuilder` remains **pure assembly/formatting**; `PromptBuilder` remains **system-prompt assembly**. Neither owns database connections or LLM calls.
- All Qt/PySide6 lifecycle hooks (`closeEvent`, worker cleanup) stay strictly inside `ui/`, delegating session finalization to a clean `Companion` method (e.g., `companion.finalize_session()`).
- Episode loading and formatting must be **100% deterministic and provider-independent** (Local and Gemini receive identical assembled context).
- Normal chat (`_build_contents`) and autonomous flow (`_build_autonomous_contents`) remain separated.

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope |
|---|---|---|
| **Minimum Session Threshold** | Sessions with fewer than `CROSS_SESSION_MIN_MESSAGES` (e.g., `< 4` messages / `< 2` exchanges) or command-only exchanges do not create noisy episode records | `ai/companion.py` |
| **Non-Blocking Shutdown** | `companion.finalize_session()` enforces a strict short timeout (`CROSS_SESSION_SUMMARY_TIMEOUT_SECONDS`, e.g., `8.0s`); if the LLM server is unreachable, busy, or times out, it immediately saves a deterministic fallback summary without delaying app exit | `ai/companion.py`, `ui/window.py` |
| **Deterministic Fallback** | When LLM summarization is unavailable or disabled in tests, a pure deterministic fallback extracts session timestamp, turn count, key topics/anchors, and last user/assistant focus cleanly without raising exceptions | `ai/companion.py` (or small pure helper module) |
| **Bounded Context Budget** | At most `CROSS_SESSION_EPISODE_LIMIT` (default `2`) non-expired episodes within `CROSS_SESSION_EPISODE_TTL_DAYS` (default `7` days) are injected, capped in character length, and tracked accurately in `ContextBuilder.measure_sections()` | `ai/companion.py`, `ai/context_builder.py`, `config/constants.py` |
| **Scope & Precedence** | Episode summaries are framed explicitly as *previous session background* (lower precedence than current-turn explicit instructions, current corrections, and fresh active memory, matching v3.10 scope rules) | `ai/context_builder.py` |
| **Memory GUI Safety** | Existing `MemoryManager.get_all_memories()` and `ui/memory.py` continue to display atomic user memories cleanly without polluting the atomic memory list with raw episode blobs | `database/memory_manager.py`, `ui/memory.py` |
| **Neutral Error Wording** | Hardcoded `"Teacher"` in `ui/chat_worker.py` error fallback strings is replaced with neutral phrasing (e.g., `"Maaf, terjadi gangguan saat memproses pesan..."`) | `ui/chat_worker.py` |

## 4.1 No Per-Turn Summarization Overhead

Episode summarization must **never** execute during normal `chat()` or `chat_stream()` turns. Teacher's local LM Studio server already handles chat generation, post-turn atomic memory extraction, and optional vision; adding per-turn episode summarization would cause server contention.

## 4.2 Idempotent Finalization

Calling `finalize_session()` multiple times (for example, `/clear` followed by window close) must not save duplicate episodes for the same unfinalized conversation slice. Track a simple in-memory watermark/flag on `Conversation` or `Companion` so each conversation segment is finalized at most once.

## 4.3 Interaction with v3.10 Conflict Resolution

If an episode from yesterday says *"Teacher was debugging Flask auth"* and in the new session Teacher says *"Sekarang kita migrasi ke FastAPI"*, v3.10 precedence rules apply: current explicit statements override previous-session episode context without requiring manual episode deletion.

# 5. Phase 0 — Repository & Persistence Audit (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

- `database/memory_manager.py` and `database/persistence_helper.py` (table creation, connection handling, thread safety, existing schema)
- `ai/companion.py` (`__init__`, `_prepare_turn`, `_build_contents`, `_build_autonomous_contents`, `clear_conversation` / reset paths, `_schedule_memory_extraction`)
- `ai/context_builder.py` (`build`, `measure_sections`, section ordering and empty-section omission)
- `ai/memory_extractor.py` and `ai/memory_worker.py` (how provider calls and prompts are structured)
- `ui/window.py` (`closeEvent`, `/clear` command handling, `Companion` lifecycle)
- `ui/chat_worker.py` (hardcoded `"Teacher"` error messages)
- `ui/memory.py` and `ui/memory_service.py` (how memories are listed/edited in GUI)
- `developer/developer.py` and `ui/developer.py` (how `measure_sections()` and context diagnostics are rendered)
- `config/constants.py` and `config/settings.py`

Produce a Phase 0 audit summary covering:

1. **Persistence Safety Audit:** Exact schema of `database/memory.db` and how `MemoryManager` initializes tables so additive `session_episodes` storage guarantees zero impact on Teacher's existing `memories` rows.
2. **Shutdown & Reset Path Audit:** Exact execution path in `ui/window.py` (`closeEvent` and `/clear`) and `main.py` where a session ends, including thread safety with `ChatWorker` and `MemoryWorker`.
3. **Context Assembly & `measure_sections()` Audit:** Exact section order in `ContextBuilder` and how Developer Dashboard consumes `measure_sections()` so adding the optional episode section keeps dashboard counts 100% truthful.
4. **Error Wording Audit:** All occurrences of hardcoded `"Teacher"` in `ui/chat_worker.py`.

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

# 6. Phase 1 — Deterministic & Mocked Test Matrix

All automated tests must run offline without real network calls, GPU, PortAudio, or VTube Studio (using temporary SQLite databases—never mutating `database/memory.db`).

Explicitly distinguish `[APP-CONTROLLED]` automated tests from `[LLM/HARDWARE-CONTROLLED]` manual checks:

| ID | Category | Scenario | Expected Invariant |
|---|---|---|---|
| T01 | `[APP-CONTROLLED]` | Episode persistence schema & isolation | Additive `session_episodes` table initializes cleanly on existing v3.x/v4.0 SQLite DB without altering `memories` rows or `MemoryManager` atomic queries |
| T02 | `[APP-CONTROLLED]` | Minimum turn threshold guard | Sessions below `CROSS_SESSION_MIN_MESSAGES` do not create empty/noisy episodes on `finalize_session()` |
| T03 | `[APP-CONTROLLED]` | LLM-assisted episode summarization | When provider returns a valid summary within timeout, structured episode (summary, topics/anchors, timestamp, turn count) is persisted |
| T04 | `[APP-CONTROLLED]` | Offline / timeout deterministic fallback | When provider raises error, times out, or is `None`, `finalize_session()` completes quickly and saves a valid deterministic fallback episode |
| T05 | `[APP-CONTROLLED]` | Idempotent finalization | Calling `finalize_session()` twice on the same turns persists only once; new turns after `/clear` can form a separate episode |
| T06 | `[APP-CONTROLLED]` | Cross-session retrieval & TTL/limit bounds | New `Companion` session loads at most `CROSS_SESSION_EPISODE_LIMIT` episodes within `CROSS_SESSION_EPISODE_TTL_DAYS`, ordered newest-first, ignoring expired episodes |
| T07 | `[APP-CONTROLLED]` | Empty section omission & `measure_sections()` | When no fresh episodes exist, no episode section appears in `contents` and `measure_sections()` reports `0`; when present, `measure_sections()` matches actual character/token count |
| T08 | `[APP-CONTROLLED]` | Streaming & non-streaming equivalence | `Companion.chat()` and `Companion.chat_stream()` receive identical assembled `contents` including cross-session episode context |
| T09 | `[APP-CONTROLLED]` | Provider independence | Local and Gemini providers receive identical cross-session episode context from `Companion` |
| T10 | `[APP-CONTROLLED]` | Precedence & v3.3–v3.10 preservation | Explicit current-turn instructions, corrections, `_with_address_memory()`, and v3.3 topic references work intact alongside loaded episodes |
| T11 | `[APP-CONTROLLED]` | Autonomous flow separation | `_build_autonomous_contents()` remains isolated and does not fabricate current Teacher instructions from episode summaries |
| T12 | `[APP-CONTROLLED]` | Neutral error message in `ChatWorker` | Simulated provider failure in `ChatWorker` emits neutral error text without hardcoded `"Teacher"` |
| T13 | `[APP-CONTROLLED]` | History cap & DB invariants | `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`; Teacher's original `database/memory.db` file hash is untouched |
| T14 | `[LLM/HARDWARE-CONTROLLED]` | Live restart continuity & shutdown speed in `main_gui.py` | Verified manually by Teacher on Windows (see §10) |

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface small, modular, and well-typed:

1. **Constants & Settings (`config/constants.py`, `config/settings.py`):**
   - Update `VERSION = "4.1.0"`.
   - Add bounded constants in `config/constants.py`: `CROSS_SESSION_EPISODE_LIMIT = 2`, `CROSS_SESSION_EPISODE_TTL_DAYS = 7`, `CROSS_SESSION_MIN_MESSAGES = 4`, `CROSS_SESSION_EPISODE_MAX_CHARS = 600`, `CROSS_SESSION_SUMMARY_TIMEOUT_SECONDS = 8.0`.
   - Optional env override `ARONA_CROSS_SESSION_ENABLED` (default `True`) in `config/settings.py`.
2. **Additive Episode Storage (`database/memory_manager.py`):**
   - Add `session_episodes` table (`id`, `summary`, `topics`, `turn_count`, `created_at`) via `CREATE TABLE IF NOT EXISTS` in `MemoryManager` initialization.
   - Add clean methods: `save_session_episode(...)`, `get_recent_session_episodes(limit, ttl_days)` (returns newest valid episodes, optionally pruning expired rows), keeping all existing `memories` table methods unchanged.
3. **Episode Summarizer & Orchestration (`ai/episode_memory.py` or helper in `ai/`, plus `ai/companion.py`):**
   - Pure deterministic fallback builder (`build_fallback_episode_summary(messages)`) + compact prompt for LLM episode summarization.
   - `Companion.finalize_session()`: checks minimum messages & unfinalized state, attempts bounded summary via configured memory provider (falling back cleanly on any exception/timeout), persists episode, and marks segment finalized.
   - `Companion._load_recent_episodes()` wired into `_prepare_turn()` / `_build_contents()` so fresh sessions automatically receive recent episode continuity.
4. **Context Formatting (`ai/context_builder.py`):**
   - Add optional `episode_context` parameter to `ContextBuilder.build()` and `measure_sections()`, omitted completely when empty, and clearly labeled as previous-session context.
5. **GUI Lifecycle & Neutral Error Wording (`ui/window.py`, `ui/chat_worker.py`):**
   - Call `companion.finalize_session()` safely in `MainWindow.closeEvent()` (and before resetting conversation on `/clear` if meaningful turns exist), ensuring fast non-blocking exit.
   - Replace hardcoded `"Teacher"` in `ui/chat_worker.py` error fallback text with neutral wording.

Implementation constraints:

- Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.
- Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), constants in `config/constants.py`, `@dataclass(frozen=True)` for immutable episode records, and zero duplicate method definitions.
- Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

Ensure `ContextBuilder.measure_sections()` includes the optional `episode` / `cross_session` section size whenever active so existing Developer Dashboard context measurements remain accurate and truthful.

Rules:

- No new dashboard page.
- No fake continuity scores or confidence metrics.
- Keep `measure_sections()` 100% synchronized with `ContextBuilder.build()`.

# 9. Required Regression Coverage

Create `test_v4_1_cross_session_continuity.py` covering T01–T13 from §6, and run all existing offline regression suites:

- `test_v4_1_cross_session_continuity.py` (new)
- `test_v4_0_streaming_presence.py`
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

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Cross-Session Continuity Across App Restart

1. Open `main_gui.py`, have a meaningful 3–4 turn conversation about a specific topic or task (e.g., *"Kita lagi merapikan modul API auth di LeadEstate dan besok mau tes token expiry"*), then close the window cleanly.
2. Reopen `main_gui.py` and greet Arona (*"Halo Arona, lanjut yang terakhir yuk"*).
3. Confirm Arona naturally recalls the previous session's focus without Teacher having to re-explain from scratch, while still addressing Teacher as *"Kepin-sensei"*.

### Scenario B — Fast Shutdown When Local LLM Server Is Offline

1. Have a 2+ turn chat, then stop/close LM Studio before closing `main_gui.py`.
2. Close `main_gui.py` and confirm the window exits promptly without hanging on timeout, saving a deterministic fallback episode for the next startup.

### Scenario C — Atomic Memory GUI Cleanliness

1. Open the **Memory** page in `main_gui.py` after a session restart.
2. Confirm Teacher's atomic memories remain intact and clean (not cluttered by raw multi-line episode dumps).

### Scenario D — v4.0 Carry-Over Confirmation

1. Confirm progressive token-by-token streaming bubble rendering (v4.0 Scenario A) feels smooth with no UI freeze or awkward bubble jitter, and verify Settings displays `Version 4.1.0`.

# 11. Regression and Compile Requirements

- Run `python3 -m py_compile` across all modified and newly created `.py` files.
- Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.
- Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env`, `database/memory.db`, or `config/vtube_token.json`).

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED

- Session episodes persist additively in SQLite without touching existing `memories` rows.
- Shutdown/reset finalization works with both LLM summarization and fast deterministic offline fallback, and is idempotent.
- Fresh sessions load bounded recent episodes identically across Local and Gemini providers.
- All v4.1 tests, v4.0 + v3.3–v3.10 regressions, and compile checks pass with 0 failures.
- Manual Windows restart verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS

- All automated tests, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL

- Existing `memories` records in `database/memory.db` are altered, deleted, or polluted with episode dumps.
- Closing `main_gui.py` hangs when LM Studio / Gemini is offline.
- Per-turn LLM calls are added during normal chat turns.
- `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `ContextBuilder.measure_sections()` drifts from actual assembled context.
- Provider-specific branching is added to `Companion` context assembly.
- Unapproved `v4.2` OS/desktop automation features are introduced.
- Manual runtime verification is falsely claimed as complete without Teacher's report.

# 13. Required Execution Report

Create `V4.1_EXECUTION_REPORT.md` containing:

1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).
2. Phase 0 audit findings and files inspected.
3. Confirmation of additive persistence design and non-blocking shutdown behavior (online & offline fallback).
4. Confirmation of episode context bounds, TTL, and `measure_sections()` alignment.
5. Files changed/created and concise justification for each.
6. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.1 and all v4.0 + v3.3–v3.10 regressions.
7. `py_compile` and import check results.
8. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`.
9. Confirmation that `database/memory.db` existing `memories` records and file hash were untouched.
10. Confirmation that Local and Gemini share identical application-side context assembly.
11. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.
12. Known limitations and recommended next step (`v4.2 — Safe Desktop Automation & Action Execution`, without pre-writing its spec).

# 14. Exact Execution Order for Claude

1. Extract the current project archive (containing v4.0 changes) and verify baseline `v4.0` tests pass.
2. Complete **Phase 0 audit** across `database/memory_manager.py`, `ai/companion.py`, `ai/context_builder.py`, `ui/window.py`, `ui/chat_worker.py`, and `config/` with **zero code changes**.
3. Implement additive `session_episodes` storage in `database/memory_manager.py` and bounded constants/settings in `config/constants.py` & `config/settings.py`.
4. Implement episode summarization + deterministic fallback and `Companion.finalize_session()` / `_load_recent_episodes()` wiring.
5. Update `ai/context_builder.py` (`build` & `measure_sections`), `ui/window.py` (`closeEvent` & `/clear` hook), and `ui/chat_worker.py` (neutral error message).
6. Write and run `test_v4_1_cross_session_continuity.py`, then run all `v4.0` + `v3.3`–`v3.10` + smoke/speech/address/token regressions and `py_compile`.
7. Write `V4.1_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.
8. Stop and wait for Teacher's manual `main_gui.py` verification report.

# 15. Final Principle

V4.1 gives Arona genuine continuity from one day to the next—remembering where she and Teacher left off without bloating the prompt or slowing down shutdown.

**Audit the database first. Summarize at session boundaries only. Fall back deterministically when offline. Never break the deterministic context foundation built in v3–v4.0.**