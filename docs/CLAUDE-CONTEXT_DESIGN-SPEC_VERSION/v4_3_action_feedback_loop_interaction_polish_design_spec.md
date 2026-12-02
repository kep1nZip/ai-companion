# V4.3 — Action Feedback Loop & Interaction Polish

## 0. Milestone Identity

**Version:** v4.3

**Name:** Action Feedback Loop & Interaction Polish

**Status:** PLANNED — audit first, implementation strictly bounded to verified contracts

**Previous milestone:** v4.2 — Safe Desktop Automation & Action Execution

**Primary goal:** Close the conversational feedback loop after desktop action execution so Arona knows the outcome of approved/rejected actions in subsequent turns, synchronize full memory clearing in the GUI with `session_episodes`, and neutralize remaining hardcoded `"Teacher"` fallback strings in the voice pipeline—without breaking the Architecture Freeze or v3.3–v4.2 invariants.

> **Core principle:** Keep post-action context factual, bounded, and strictly non-triggering; ensure "Clear All Memory" leaves no orphaned session episodes; and keep voice error messages consistent with custom user address preferences.

# 1. Why V4.3

Across `v4.0`–`v4.2`, Arona gained progressive token streaming, cross-session episode continuity, and safe GUI-gated desktop automation. However, the execution reports from `v4.1` and `v4.2` documented three concrete quality-of-life gaps in daily use:

1. **Blind Post-Action Follow-Up (`v4.2` Limitation):** When Teacher approves a desktop action (such as `run_safe_command` for `git status` or `open_app`), the result is displayed in the chat UI, **but is never recorded into `Conversation` context**. Consequently, if Teacher asks *"Apa hasilnya tadi?"* or *"Cabang git-nya apa?"* on the very next turn, Arona has no visibility into the action output she just executed.

2. **Asymmetric "Clear All Memory" in Memory GUI (`v4.1` Limitation):** Clicking *"Hapus semua memory"* in the Memory GUI clears the `memories` table, leaving `session_episodes` untouched. If Teacher resets Arona's memory for a fresh start, stale previous-session episode summaries can still resurface on the next startup.

3. **Residual Hardcoded `"Teacher"` in Voice Fallback Messages (`v4.1` Audit Finding):** While `ui/chat_worker.py` was neutralized in `v4.1`, hardcoded `"Teacher"` error/status strings remain in `ui/voice_worker.py` and/or `speech/voice_manager.py`, contradicting Teacher's configured address (*"Kepin-sensei"*).

V4.3 resolves these three carry-over polish items cleanly before expanding read-only workspace inspection in `v4.4`.

## 1.1 Required Outcome

At the end of v4.3, we must be able to state—using inspected code, deterministic tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** Bounded action outcome recording into `Conversation` (with anti-retrigger guard), synchronized episode cleanup on "Clear All Memory", neutralized voice error/status wording, `VERSION = "4.3.0"`, and full regression tests pass, plus Teacher verifies in `main_gui.py`.

2. **CONDITIONAL PASS:** All automated tests, offscreen GUI checks, and compile checks pass, while live Windows verification in `main_gui.py` remains marked **NOT YET VERIFIED** awaiting Teacher's report.

Do not pull `v4.4` (workspace file/log inspection) or `v4.5` (voice streaming / Live2D sync) into this milestone.

# 2. Scope and Non-Goals

## 2.1 In Scope

* **Post-Action Conversational Context Recording:** When `Companion.execute_approved_action(proposal)` finishes (or `reject_action_proposal(proposal)` is explicitly rejected by Teacher), record a compact, bounded factual note into `Conversation` so subsequent turns know what action was approved/rejected and its summarized output/status.

* **Anti-Retrigger & Output Truncation Hygiene:** Cap recorded command output (`AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS`, e.g., `800` chars) to protect the 8,192-token local context window, and format the recorded note clearly as a factual system/tool observation (never phrased like a fresh Teacher action request that could re-trigger `automation/intent.py` or `MemoryExtractor`).

* **Synchronized "Clear All Memory" Cleanup:** Audit `ui/memory.py`, `ui/memory_service.py`, `ai/companion.py`, and `database/memory_manager.py`; ensure triggering *"Hapus semua memory"* clears both `memories` and `session_episodes` (and resets unfinalized episode state cleanly if needed) after user confirmation.

* **Neutral Voice Error/Status Wording:** Audit `ui/voice_worker.py` and `speech/voice_manager.py` for hardcoded `"Teacher"` strings in user-facing error/status messages and replace them with neutral Indonesian phrasing matching `ui/chat_worker.py`.

* **Version Alignment:** Update `VERSION` in `config/constants.py` from `"4.2.0"` to `"4.3.0"`.

## 2.2 Out of Scope

V4.3 must NOT:

* Add new desktop action types (`read_file`, `list_dir`, etc. belong to `v4.4`).

* Change `AutomationPolicy` allowlists, URL rules, folder guards, or `ActionConfirmCard` approval gates.

* Automatically trigger a second LLM reply after action execution (the outcome note simply sits in `Conversation` history for Teacher's next message).

* Stream voice/mic responses or change VTube Studio / Live2D animation logic (`v4.5` scope).

* Introduce a second LLM, embeddings, vector DB, or new SQLite tables.

* Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None`).

* Alter v3.3–v3.10 evidence precedence rules or `_with_address_memory()`.

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```
Teacher approves/rejects ActionConfirmCard in MainWindow
      │
      ▼
  Companion.execute_approved_action(proposal)  [or reject_action_proposal]
      ├──► ActionExecutor.execute(validated_proposal)  (unchanged v4.2 guard)
      └──► Companion._record_action_outcome_to_conversation(...)
             └──► Appends bounded factual observation to Conversation
                  (does NOT call LLM, does NOT trigger MemoryExtractor,
                   does NOT satisfy automation/intent.py user-request check)

Teacher clicks "Hapus semua memory" in Memory GUI
      │
      ▼
  MemoryPage / MemoryService / Companion
      ├──► MemoryManager.clear_all()          (clears memories table)
      └──► MemoryManager.clear_session_episodes() (clears session_episodes table)
```

Rules:

* `Companion` remains the **single orchestrator** and sole writer of `Conversation` history. `ui/` and `automation/` never mutate `Conversation` directly.

* `automation/` remains completely free of `PySide6` (`ui/`) and LLM imports.

* Recorded action outcomes must never trigger `MemoryExtractor` by themselves and must never cause `automation/intent.py` to treat the past action as a new user request on the next turn.

* All changes must remain **provider-independent** (Local and Gemini see the exact same recorded action outcome in `Conversation`).

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope |
|---|---|---|
| **Post-Execution Context Recording** | After `execute_approved_action()` completes, `Companion` records a concise factual note (action type, target, success/failure status, and bounded output truncated to `AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS`) into `Conversation` | `ai/companion.py`, `ai/conversation.py` |
| **Post-Rejection Context Recording** | When Teacher explicitly clicks **Tolak** (`reject_action_proposal()`), `Companion` records a brief note that Teacher declined the proposed action so Arona does not keep suggesting the same action repeatedly | `ai/companion.py` |
| **Output Bound Hygiene** | Command stdout/stderr stored in `Conversation` is truncated cleanly (e.g., max `800` chars with `"... [output dipotong]"` marker) so large `git log` or command outputs cannot bloat the 8,192-token local context | `ai/companion.py`, `config/constants.py` |
| **Zero Intent Re-Trigger** | Recording an action outcome into `Conversation` must never cause `automation/intent.py` to inject `automation_rules.txt` on a subsequent unrelated chat message | `ai/companion.py`, `automation/intent.py` |
| **Synchronized Clear All Memory** | Triggering "Clear All Memory" in Memory GUI clears both `memories` and `session_episodes` so restarted sessions start completely clean | `ui/memory_service.py`, `ui/memory.py`, `database/memory_manager.py` |
| **Neutral Voice Wording** | Hardcoded `"Teacher"` strings in user-facing error/status outputs in `ui/voice_worker.py` and `speech/voice_manager.py` are replaced with neutral phrasing | `ui/voice_worker.py`, `speech/voice_manager.py` |

## 4.1 Role & Formatting of Action Outcome in `Conversation`

Inspect `ai/conversation.py` and `ai/companion.py` during Phase 0 to choose the cleanest existing message representation (e.g., an assistant/context note prefixed with `[Catatan eksekusi aksi: ...]` or existing `Conversation` helper) that:

1. Appears chronologically in `contents` so the LLM can answer follow-up questions like *"Tadi branch aktifnya apa?"* accurately.
2. Does **not** break `Conversation` turn pairing, v3.3 anchor extraction (`_recent_conversation_anchor_keywords` inspects user turns), or v3.10 self-correction logic.
3. Is never persisted as a permanent atomic fact in `memories` unless Teacher explicitly discusses it later.

## 4.2 Clear All Memory Safety

When Teacher confirms *"Hapus semua memory"* in `ui/memory.py`:

* Both `memories` and `session_episodes` are cleared.
* If `Companion` is currently open in `MainWindow`, ensure `finalize_session()` on subsequent exit only summarizes turns *after* the clear (or does not resurrect pre-clear history if `/clear` was also used).

# 5. Phase 0 — Repository & Audit Inspection (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

* `ai/companion.py` (`execute_approved_action`, `reject_action_proposal`, `_build_contents`, `_recent_conversation_anchor_keywords`, `clear_history`, `finalize_session`)
* `ai/conversation.py` (message roles, methods for appending/reading messages, pairing assumptions)
* `automation/intent.py` (how user messages vs history are inspected for action intent)
* `ui/memory.py` and `ui/memory_service.py` (exact call chain when "Clear All Memory" is clicked)
* `database/memory_manager.py` (`clear_all`, `clear_session_episodes` or existing episode delete methods)
* `ui/voice_worker.py` and `speech/voice_manager.py` (all occurrences of hardcoded `"Teacher"`)
* `config/constants.py`

Produce a Phase 0 audit summary covering:

1. **Conversation History Representation Audit:** How `Conversation` stores messages and how `Companion._build_contents()` + `automation/intent.py` read them, confirming the safest way to record action outcomes without polluting user-turn anchor extraction or re-triggering action proposals.
2. **Memory GUI Clear Path Audit:** Exact method chain from `ui/memory.py` → `ui/memory_service.py` → `database/memory_manager.py` when clearing all memories.
3. **Voice Wording Audit:** Every occurrence of `"Teacher"` in `ui/voice_worker.py` and `speech/voice_manager.py` (distinguishing internal comments/docstrings from user-facing strings).

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

# 6. Phase 1 — Deterministic & Mocked Test Matrix

All automated tests must run offline without real network calls, GPU, PortAudio, or VTube Studio (using temporary SQLite databases and existing `sys.modules` stubs).

Explicitly distinguish `[APP-CONTROLLED]` automated tests from `[LLM/HARDWARE-CONTROLLED]` manual checks:

| ID | Category | Scenario | Expected Invariant |
|---|---|---|---|
| T01 | `[APP-CONTROLLED]` | Approved action outcome recorded in `Conversation` | After `execute_approved_action()` succeeds, subsequent `Companion._build_contents()` includes the action type, target, and command output in conversation context |
| T02 | `[APP-CONTROLLED]` | Failed / rejected action recorded in `Conversation` | Failed execution and explicit `reject_action_proposal()` record concise factual status notes in `Conversation` |
| T03 | `[APP-CONTROLLED]` | Action output truncation bound | Long output (`> AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS`) is truncated cleanly before entering `Conversation` |
| T04 | `[APP-CONTROLLED]` | No intent re-trigger or anchor pollution | Recorded action outcome does not cause `automation/intent.py` to treat the next non-action message ("terima kasih") as an action request, and does not pollute user-turn anchor keywords |
| T05 | `[APP-CONTROLLED]` | No automatic memory write on action execution | Executing or rejecting an action does not trigger `MemoryExtractor` or insert rows into `memories` |
| T06 | `[APP-CONTROLLED]` | Synchronized "Clear All Memory" | Calling the Memory GUI clear service clears both `memories` and `session_episodes` tables cleanly |
| T07 | `[APP-CONTROLLED]` | Neutral voice error/status wording | User-facing error/status strings emitted by `VoiceWorker` / `VoiceManager` contain zero hardcoded `"Teacher"` references |
| T08 | `[APP-CONTROLLED]` | Provider independence | Local and Gemini receive identical post-action `Conversation` context |
| T09 | `[APP-CONTROLLED]` | Version & core invariants | `VERSION == "4.3.0"`, `CONVERSATION_HISTORY_MAX_MESSAGES is None`, and Teacher's original `database/memory.db` file hash is untouched |
| T10 | `[LLM/HARDWARE-CONTROLLED]` | Live follow-up question after `git status` & Memory clear in `main_gui.py` | Verified manually by Teacher on Windows (see §10) |

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface small and well-typed:

1. **Constants (`config/constants.py`):**
   * Update `VERSION = "4.3.0"`.
   * Add `AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS = 800`.
2. **Post-Action Conversation Context (`ai/companion.py`):**
   * Add a clean helper `_record_action_outcome(proposal, result_or_status)` invoked at the end of `execute_approved_action()` and `reject_action_proposal()`.
   * Format output concisely (including bounded `result.output` when present) so the LLM can naturally reference execution results on the next turn without triggering intent rules.
3. **Synchronized Episode Cleanup (`ui/memory_service.py`, `database/memory_manager.py` if needed):**
   * Ensure `MemoryService.clear_all_memories()` (or equivalent method verified in Phase 0) invokes both `memory_manager.clear_all()` and episode clearing so `session_episodes` is emptied alongside `memories`.
4. **Neutral Voice Wording (`ui/voice_worker.py`, `speech/voice_manager.py`):**
   * Replace hardcoded `"Teacher"` in user-facing error/fallback strings with neutral phrasing matching `ui/chat_worker.py`.

Implementation constraints:

* Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.
* Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), and zero duplicate method definitions.
* Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

No dashboard changes are required unless Phase 0 reveals a diagnostic discrepancy. Existing `measure_sections()` and `get_automation_status()` remain truthful and read-only.

# 9. Required Regression Coverage

Create `test_v4_3_action_feedback_polish.py` covering T01–T09 from §6, and run all existing offline regression suites:

* `test_v4_3_action_feedback_polish.py` (new)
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

Update any strict `VERSION == "4.2.0"` check in `test_v4_2_safe_desktop_automation.py` to `>= "4.2.0"` (mirroring how `v4.1` and `v4.2` handled version progression) without weakening any functional assertion.

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Follow-Up Question After Action Execution

1. Open `main_gui.py` (verify Settings displays `Version 4.3.0`).
2. Ask Arona: *"Cek git status project ini dong"*, then click **Jalankan** on the confirmation card.
3. On the next turn, ask: *"Tadi branch-nya apa dan ada file yang berubah nggak?"* (without running git again).
4. Confirm Arona answers accurately using the output from the action she just executed, and that saying *"Oke makasih"* afterward does **not** trigger another action card.

### Scenario B — Post-Rejection Context Awareness

1. Ask Arona: *"Buka Notepad dong"*, then click **Tolak**.
2. Ask: *"Tadi jadi dibuka nggak?"*
3. Confirm Arona acknowledges that the action was cancelled/not executed without immediately popping up a duplicate Notepad card.

### Scenario C — Synchronized "Clear All Memory"

1. Have a short 2+ turn session, open the **Memory** page, and click **Hapus Semua Memory** (confirming the prompt).
2. Close and reopen `main_gui.py`, then greet Arona (*"Halo Arona"*).
3. Confirm Arona starts completely fresh with no leftover summary from the cleared session.

# 11. Regression and Compile Requirements

* Run `python3 -m py_compile` across all modified and newly created `.py` files.
* Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.
* Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env`, `database/memory.db`, or `config/vtube_token.json`).

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED

* Approved, failed, and rejected desktop actions record bounded factual context into `Conversation` without re-triggering intent rules or mutating permanent memory.
* Clearing all memory in Memory GUI clears both `memories` and `session_episodes`.
* Hardcoded `"Teacher"` in user-facing voice error/status strings is neutralized.
* All v4.3 tests, v4.0–v4.2 + v3.3–v3.10 regressions, and compile checks pass with 0 failures.
* Manual Windows verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS

* All automated tests, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL

* Recorded action outcomes cause false-positive action cards on subsequent non-action messages or mutate `memories` automatically.
* Unbounded command output enters `Conversation` without truncation.
* "Clear All Memory" leaves stale `session_episodes` behind.
* `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `database/memory.db` schema/data is altered unexpectedly.
* Manual runtime verification is falsely claimed as complete without Teacher's report.

# 13. Required Execution Report

Create `V4.3_EXECUTION_REPORT.md` containing:

 1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).
 2. Phase 0 audit findings and files inspected.
 3. Confirmation of post-action `Conversation` recording format, truncation bound, and anti-retrigger safety.
 4. Confirmation of synchronized `Clear All Memory` cleanup (`memories` + `session_episodes`).
 5. Confirmation of neutralized voice error/status strings.
 6. Files changed/created and concise justification for each.
 7. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.3 and all v4.0–v4.2 + v3.3–v3.10 regressions.
 8. `py_compile` and import check results.
 9. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None` and `database/memory.db` original schema/records were untouched.
10. Confirmation that Local and Gemini share identical post-action context handling.
11. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.
12. Known limitations and recommended next step (`v4.4 — Safe Read-Only Workspace Inspection`, without pre-writing its spec).

# 14. Exact Execution Order for Claude

1. Extract the current project archive (containing v4.2 changes) and verify baseline `v4.2` tests pass.
2. Complete **Phase 0 audit** across `ai/companion.py`, `ai/conversation.py`, `automation/intent.py`, `ui/memory.py`, `ui/memory_service.py`, `database/memory_manager.py`, `ui/voice_worker.py`, `speech/voice_manager.py`, and `config/constants.py` with **zero code changes**.
3. Update `config/constants.py` (`VERSION = "4.3.0"`, `AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS = 800`).
4. Implement bounded post-action context recording in `ai/companion.py` for approved, failed, and rejected proposals.
5. Synchronize `Clear All Memory` in `ui/memory_service.py` (and `database/memory_manager.py` if needed) so `session_episodes` is also cleared.
6. Neutralize hardcoded `"Teacher"` user-facing error/status strings in `ui/voice_worker.py` and `speech/voice_manager.py`.
7. Write and run `test_v4_3_action_feedback_polish.py`, then run all `v4.0`–`v4.2` + `v3.3`–`v3.10` + smoke/speech/address/token regressions and `py_compile`.
8. Write `V4.3_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.
9. Stop and wait for Teacher's manual `main_gui.py` verification report.

# 15. Final Principle

V4.3 polishes the seams between Arona's capabilities—ensuring she remembers the result of actions she just ran, resets cleanly when asked, and addresses Teacher consistently across text and voice.

**Audit first. Keep action outcomes factual and bounded. Never let past outputs re-trigger new actions.**