# V4.2 — Safe Desktop Automation & Action Execution

## 0. Milestone Identity

**Version:** v4.2

**Name:** Safe Desktop Automation & Action Execution

**Status:** PLANNED — audit first, strict allowlist & explicit user confirmation required

**Previous milestone:** v4.1 — Cross-Session Continuity & Episode Memory

**Primary goal:** Enable Arona to propose and execute bounded, safe desktop actions on Windows (launching allowlisted apps, opening safe URLs/files/folders, reading/writing clipboard, running allowlisted read-only workspace checks) strictly behind a deterministic safety policy and explicit GUI user confirmation—without introducing an autonomous shell agent, arbitrary command execution, or breaking the Architecture Freeze.

> **Core principle:** Never execute an OS action silently. Separate action *proposal* (LLM/intent) from action *validation* (deterministic allowlist & path guard) and *execution* (explicit GUI approval before OS call).

# 1. Why V4.2

With `v4.0` (real-time streaming and live presence control) and `v4.1` (cross-session episode continuity) complete, Arona can respond smoothly in real time and remember what Teacher was working on across sessions.

The original project blueprint (`CLAUDE_CONTEXT.md`) envisioned **Desktop Automation** as the third pillar turning Arona from a conversational assistant into a true desktop companion. However, giving an 8B local model (`Qwen3-VL-8B` Q4) or cloud LLM unrestricted shell access (`subprocess` / `os.system`) would create severe security and reliability hazards (accidental file deletion, prompt injection, or malformed arguments).

**V4.2 solves this safely** by introducing a strict three-stage pipeline:

1. **Structured Action Proposal:** During normal chat, Arona may emit a single, well-defined action proposal tag/block when Teacher explicitly asks to perform a supported desktop action—while still giving a natural conversational reply.

2. **Deterministic Policy & Allowlist Guard:** The application parses and validates the proposal against a strict, non-LLM allowlist (`automation/` subsystem). Disallowed commands, shell metacharacters, path traversals, or non-allowlisted executables are rejected deterministically before reaching the OS.

3. **Explicit GUI Confirmation Gate:** Every valid action proposal surfaces a clear, interactive confirmation prompt/card in `MainWindow` showing the exact action type, target, and parameters. Execution happens **only** when Teacher clicks **Approve / Jalankan** (and is cleanly cancelled if Teacher clicks **Cancel / Tolak** or ignores it).

## 1.1 Required Outcome

At the end of v4.2, we must be able to state—using inspected code, deterministic security/unit tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** The `automation/` subsystem (allowlist policy, parser, executor, audit log), `Companion` proposal extraction, `MainWindow` confirmation dialog/card, and full regression tests pass, plus Teacher verifies live Windows action approval/rejection in `main_gui.py`.

2. **CONDITIONAL PASS:** All automated security, unit, offscreen GUI, and compile checks pass, while live Windows desktop execution in `main_gui.py` remains marked **NOT YET VERIFIED** awaiting Teacher's report.

# 2. Scope and Non-Goals

## 2.1 In Scope

* **Dedicated `automation/` Subsystem:** Create a clean, isolated `automation/` package (`action_types.py`, `policy.py`, `parser.py`, `executor.py`) with zero Qt imports, following the single-responsibility subsystem layout (`ai/`, `behavior/`, `vision/`, `routine/`, `initiative/`, `speech/`, `avatar/`, `automation/`).

* **Bounded Initial Action Catalog (Allowlist-Only):**

  * `open_url`: Open `http://` or `https://` URLs via `webbrowser.open` (blocking `file://`, `javascript:`, `cmd:`, or local executable schemes).

  * `open_folder`: Open an existing local directory in Windows Explorer (`os.startfile` / `explorer`) within safe user paths (blocking system directories like `C:\Windows\System32`).

  * `open_app`: Launch only explicitly configured allowlisted applications (defined via `config/constants.py` / `.env` `ARONA_ALLOWED_APPS`, e.g., `notepad`, `calc`, `explorer`, `code`, `wt`).

  * `clipboard_read` / `clipboard_write`: Read or copy text to the system clipboard cleanly.

  * `run_safe_command`: Execute only explicitly allowlisted read-only/dev commands with argument-list execution (`shell=False`, no `&&`, `|`, `;`, `>`, `$()`, or backticks), e.g., `git status`, `git branch`, `python --version`.

* **Structured Proposal Contract & Prompt Instruction:** Add a concise, modular prompt rule (`prompts/automation_rules.txt` loaded by `ai/personality.py` and assembled by `ai/prompt_builder.py`, or minimal prompt section) instructing Arona on the exact `[ACTION_PROPOSAL: {...}]` format, used **only** when Teacher explicitly requests an action.

* **Stream-Safe Proposal Parsing:** Strip raw `[ACTION_PROPOSAL: ...]` markers from the final visible chat bubble text so Teacher sees clean natural language plus a structured GUI confirmation card/dialog.

* **Explicit GUI Confirmation & Execution Feedback:** Show a clear confirmation card/dialog in `ui/window.py` displaying exact action details before execution; execute off the GUI thread (or quickly with timeout) on approval, report result in chat/status bar, and record execution outcome in `Conversation` context if needed.

* **Kill-Switch Setting & Version Alignment:** Add `AUTOMATION_ENABLED` (`ARONA_AUTOMATION_ENABLED`, default `True`) in `config/settings.py` and update `VERSION` in `config/constants.py` to `"4.2.0"`.

## 2.2 Out of Scope

V4.2 must NOT:

* Execute any OS command, app launch, URL open, or clipboard write **without explicit user confirmation** in the GUI.

* Trigger desktop actions from **autonomous/proactive turns** (`_build_autonomous_contents` must NEVER propose or execute desktop actions).

* Allow arbitrary `cmd.exe` / `powershell.exe` / `bash` shell strings (`shell=True` is strictly forbidden).

* Delete, overwrite, move, or modify files on disk (`rm`, `del`, `rmdir`, file write actions are out of scope).

* Introduce a second LLM, planner agent, or multi-step autonomous execution loop.

* Alter `database/memory.db` schema or Teacher's existing memory records.

* Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None`).

* Alter v3.3–v3.10 context precedence, v4.0 streaming/initiative toggle, or v4.1 cross-session episode logic.

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```
Teacher message (Normal Chat ONLY)
      │
      ▼
  Companion._prepare_turn() ──► Existing v3.3–v4.1 Context + PromptBuilder
      │                         (includes automation proposal format rule
      │                          ONLY when ARONA_AUTOMATION_ENABLED=True;
      │                          NEVER included in autonomous flow)
      ▼
  Provider.stream() / generate()
      │
      ▼
  Companion._finalize_turn() / ActionParser
      ├──► Clean natural-language reply ──► Conversation + ChatBubble + TTS
      └──► Parsed ActionProposal (if present)
             │
             ▼
       AutomationPolicy.validate(proposal)  [Deterministic Allowlist & Guard]
             ├──► Rejected ──► Log warning + show safe blocked notice in UI
             └──► Valid ─────► Emit ActionProposal to MainWindow (GUI)
                                  │
                                  ▼
                         [GUI Confirmation Gate]
                          Teacher clicks Approve?
                           ├──► NO  ──► Cancelled cleanly (zero OS call)
                           └──► YES ──► ActionExecutor.execute(approved_action)
                                         (shell=False, timeout-bounded,
                                          audited via loguru)

```

Rules:

* `Companion` remains the **single orchestrator**. `automation/` never imports `PySide6` (`ui/`) and never calls LLMs.

* `ui/` never imports `subprocess` or `os.startfile` directly; `MainWindow` delegates approved execution to `Companion.execute_approved_action(proposal)` which calls `ActionExecutor`.

* `ContextBuilder` remains pure context assembly; `PromptBuilder` remains pure system-prompt assembly.

* Autonomous flow (`_build_autonomous_contents` / `check_autonomous_opportunity`) is strictly forbidden from proposing or executing desktop actions.

* Validation and execution rules are **100% deterministic and provider-independent** (Local and Gemini proposals go through the exact same parser, policy validator, and GUI confirmation gate).

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope | 
| ----- | ----- | ----- | 
| **Zero Silent Execution** | Parsing a proposal from LLM output **never** invokes `ActionExecutor`. Only an explicit user approval event in `MainWindow` triggers execution | `ai/companion.py`, `ui/window.py`, `automation/executor.py` | 
| **Strict Allowlist Policy** | `AutomationPolicy` rejects unknown action types, non-`http(s)` URLs, non-existent/system paths, unapproved executables, and shell injection characters (`;`, `|`, `&`, `` ` ``, `$`, `>`, `<`) | `automation/policy.py` | 
| **No Shell Invocation** | `run_safe_command` executes via `subprocess.run(argv_list, shell=False, timeout=...)` against an explicit command allowlist (e.g., `git status`, `git diff --stat`, `python --version`) | `automation/executor.py`, `automation/policy.py` | 
| **Autonomous Isolation** | Autonomous/initiative turns neither receive automation proposal prompt instructions nor parse/emit action proposals | `ai/companion.py`, `ai/prompt_builder.py` | 
| **Clean Bubble & TTS Text** | Raw `[ACTION_PROPOSAL: ...]` markup is stripped from the finalized assistant reply so `Conversation`, chat bubble text, and `VoiceManager._speak()` contain only clean spoken prose | `automation/parser.py`, `ai/companion.py`, `ui/window.py` | 
| **Kill Switch (`ARONA_AUTOMATION_ENABLED`)** | When `False` in `.env`, proposal instructions are omitted from the prompt and any accidental proposal tag is ignored/blocked | `config/settings.py`, `ai/companion.py` | 
| **Audit Logging** | Every proposal validation, approval, rejection, and execution result is logged via `loguru` with structured parameters | `automation/executor.py`, `ai/companion.py` | 

## 4.1 Handling Streaming + Action Proposal

During `Companion.chat_stream()`:

* Tokens stream to `ChatArea` as usual.

* Once the stream finishes (`_finalize_turn`), `ActionParser` inspects the full reply: if a valid `[ACTION_PROPOSAL: {...}]` block is present at the end of the reply, `Companion` strips the raw tag from the finalized text (updating the finalized bubble text cleanly), validates the proposal via `AutomationPolicy`, and surfaces the validated `ActionProposal` to `MainWindow` for confirmation.

* If the proposal fails `AutomationPolicy`, it is **never** offered for execution; instead, a clear, non-alarming notice explains that the action is outside Arona's safety allowlist.

## 4.2 Safe App Allowlist Configuration

Default safe apps in `config/constants.py`:

```python
AUTOMATION_DEFAULT_ALLOWED_APPS: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
}
```

Teacher may optionally extend this via `.env` (`ARONA_ALLOWED_APPS=code:code,wt:wt.exe`) without modifying code. Arbitrary executable paths from LLM output (e.g., `C:\...\malware.exe` or `powershell.exe`) are rejected unless explicitly mapped in the allowlist.

## 4.3 Blocked System Paths for `open_folder`

`open_folder` resolves `Path(target).resolve()` and rejects:

* Non-existent paths or non-directory targets.

* Windows/system roots (`C:\Windows`, `C:\Program Files`, `C:\Program Files (x86)`, `C:\ProgramData`, drive root `C:\` itself).

# 5. Phase 0 — Repository & Prompt/UI Audit (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

* `ai/personality.py` and `ai/prompt_builder.py` (how prompt files in `prompts/` are discovered, loaded, and combined—note `CLAUDE_CONTEXT.md` originally listed 7 fixed txt files; verify whether `personality.py` loads dynamically or by explicit key list!)

* `ai/companion.py` (`_prepare_turn`, `_finalize_turn`, `_build_contents`, `_build_autonomous_contents`, `chat`, `chat_stream`)

* `ui/window.py` and `ui/chat.py` (how `MainWindow._on_reply_received` finalizes bubbles, where confirmation UI fits cleanly without breaking layout/scrolling, and how `QMessageBox` or an inline confirmation banner behaves)

* `config/constants.py` and `config/settings.py`

* `developer/developer.py` and `ui/developer.py` (optional read-only observability)

Produce a Phase 0 audit summary covering:

1. **Prompt Loader Audit:** Exact mechanism in `ai/personality.py` and `ai/prompt_builder.py` (explicit dict keys vs directory scan) so adding automation proposal instructions respects existing conventions and keeps autonomous prompts separate.

2. **Finalization Hook Audit:** Exact flow in `Companion._finalize_turn()` and `MainWindow._on_reply_received()` where clean text is finalized, bubble text is updated, and TTS is triggered.

3. **Confirmation UX Audit:** Cleanest PySide6 confirmation mechanism in `ui/window.py` (e.g., `QMessageBox.question` or a dedicated confirmation card/bar above input) that works reliably in both live Windows GUI and `QT_QPA_PLATFORM=offscreen` tests.

4. **Windows Execution Safety Audit:** Exact standard-library APIs (`webbrowser.open`, `os.startfile`, `subprocess.run(..., shell=False)`) and cross-platform/mockable seams so unit tests run cleanly on Linux sandbox and Windows alike.

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

# 6. Phase 1 — Deterministic & Security Test Matrix

All automated tests must run offline without launching real external GUI apps, opening real browser windows, or mutating the system clipboard/filesystem (mock OS boundary functions in unit tests).

Explicitly distinguish `[APP-CONTROLLED]` automated tests from `[LLM/HARDWARE-CONTROLLED]` manual checks:

| ID | Category | Scenario | Expected Invariant | 
| ----- | ----- | ----- | ----- | 
| T01 | `[APP-CONTROLLED]` | Proposal parsing & prose stripping | Valid `[ACTION_PROPOSAL: {...}]` is extracted into structured `ActionProposal` and cleanly stripped from assistant reply text; malformed JSON does not crash | 
| T02 | `[APP-CONTROLLED]` | Allowlist URL validation (`open_url`) | `https://example.com` and `http://localhost:3000` pass; `file:///C:/Windows/win.ini`, `javascript:alert(1)`, `ftp://...`, and malformed URLs are rejected | 
| T03 | `[APP-CONTROLLED]` | Folder path guard (`open_folder`) | Valid existing user directory passes; non-existent path, file path, `C:\Windows`, `C:\Windows\System32`, and drive root `C:\` are rejected | 
| T04 | `[APP-CONTROLLED]` | App allowlist guard (`open_app`) | Allowlisted app key (`notepad`, `calc`, or custom `.env` entry) resolves to configured executable; arbitrary binary (`powershell.exe`, `cmd.exe`, `rm`) is rejected | 
| T05 | `[APP-CONTROLLED]` | Safe command & injection guard (`run_safe_command`) | Allowlisted read-only command (`git status`, `python --version`) passes as `argv` tuple; shell metacharacters (`;`, `&&`, `|`, `` ` ``, `$()`, `>`) and unapproved commands are rejected | 
| T06 | `[APP-CONTROLLED]` | Clipboard action validation | `clipboard_read` and bounded `clipboard_write` validate cleanly; oversized clipboard payload (`> AUTOMATION_MAX_CLIPBOARD_CHARS`) is rejected | 
| T07 | `[APP-CONTROLLED]` | Zero execution without approval | `Companion.chat()` and `Companion.chat_stream()` with a valid proposal **never** invoke `ActionExecutor.execute()` automatically | 
| T08 | `[APP-CONTROLLED]` | Explicit approval & rejection flow | `Companion.execute_approved_action(proposal)` executes once when approved and records outcome; rejecting/cancelling invokes zero OS calls | 
| T09 | `[APP-CONTROLLED]` | GUI confirmation gate (offscreen) | `MainWindow` surfaces confirmation prompt when `ActionProposal` arrives; simulating Reject skips execution, simulating Approve invokes `execute_approved_action` and displays status/result | 
| T10 | `[APP-CONTROLLED]` | Autonomous flow isolation | `_build_autonomous_contents()` omits automation proposal instructions, and autonomous replies containing `[ACTION_PROPOSAL: ...]` are never parsed or executed | 
| T11 | `[APP-CONTROLLED]` | Kill switch (`ARONA_AUTOMATION_ENABLED=false`) | When disabled, prompt omits proposal rules and any proposal tag is ignored/blocked | 
| T12 | `[APP-CONTROLLED]` | Provider independence | Local and Gemini proposals pass through identical parser, policy validator, and confirmation flow | 
| T13 | `[APP-CONTROLLED]` | History cap & DB invariants | `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`; `database/memory.db` schema and Teacher records are untouched | 
| T14 | `[LLM/HARDWARE-CONTROLLED]` | Live Windows action proposal, confirmation, and execution | Verified manually by Teacher in `main_gui.py` (see §10) | 

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface modular, well-typed, and isolated:

1. **Constants & Settings (`config/constants.py`, `config/settings.py`):**

   * Update `VERSION = "4.2.0"`.

   * Add automation constants in `config/constants.py`: `AUTOMATION_ENABLED_DEFAULT = True`, `AUTOMATION_COMMAND_TIMEOUT_SECONDS = 10.0`, `AUTOMATION_MAX_CLIPBOARD_CHARS = 4000`, `AUTOMATION_DEFAULT_ALLOWED_APPS`, `AUTOMATION_ALLOWED_COMMANDS` (explicit tuple of safe read-only commands, e.g., `(("git", "status"), ("git", "branch"), ("git", "log", "-n", "5"), ("python", "--version"))`), and `AUTOMATION_BLOCKED_SYSTEM_PATHS`.

   * Add `AUTOMATION_ENABLED` (`ARONA_AUTOMATION_ENABLED`, default `True`) and optional `AUTOMATION_ALLOWED_APPS` (`ARONA_ALLOWED_APPS`) parsing in `config/settings.py`.

2. **New `automation/` Subsystem (Zero Qt Imports):**

   * `automation/__init__.py`

   * `automation/action_types.py`: `@dataclass(frozen=True)` models `ActionProposal` (`action_id`, `action_type`, `target`, `args`, `reason`), `ValidationResult` (`allowed`, `reason`, `normalized_target`, `normalized_args`), and `ActionExecutionResult` (`success`, `action_type`, `message`, `output`).

   * `automation/parser.py`: Pure deterministic parser `extract_action_proposal(raw_text) -> tuple[str, ActionProposal | None]` that strips `[ACTION_PROPOSAL: {...}]` cleanly and returns clean display prose + parsed proposal.

   * `automation/policy.py`: Pure deterministic `AutomationPolicy` validating action types, URL schemes, resolved directory safety, app allowlists, command allowlists, and rejecting shell metacharacters.

   * `automation/executor.py`: `ActionExecutor` executing only validated actions (`webbrowser.open`, `os.startfile` on Windows with cross-platform mock seam, `subprocess.run(..., shell=False, timeout=...)`, clipboard helper) with structured `loguru` audit logs.

3. **Prompt & Orchestrator Integration (`ai/personality.py`, `ai/prompt_builder.py`, `ai/companion.py`):**

   * Add concise automation proposal instructions (only injected into normal chat system prompt when `AUTOMATION_ENABLED` is `True`; excluded from autonomous flow).

   * Update `Companion._finalize_turn()` to run `extract_action_proposal()` + `AutomationPolicy.validate()`, store/expose the pending validated proposal (or rejection notice), keep clean prose in `Conversation` and TTS, and add `Companion.execute_approved_action(proposal)` + `Companion.reject_action_proposal(proposal)`.

4. **GUI Confirmation Gate (`ui/window.py`, `ui/chat.py`):**

   * In `MainWindow._on_reply_received()`, if `companion` stripped a proposal tag, ensure the displayed bubble shows the clean prose; if a validated `ActionProposal` is pending, present a clear confirmation dialog/card showing **Action Type**, **Target**, and **Reason** with **Jalankan (Approve)** and **Tolak (Cancel)** buttons.

   * On approval, run `companion.execute_approved_action(proposal)` safely (via worker or bounded call) and post a concise system/status feedback bubble with the execution outcome.

Implementation constraints:

* Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.

* Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), `@dataclass(frozen=True)` for immutable state, and zero duplicate method definitions.

* Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

If helpful and non-intrusive, expose read-only counters/status on the existing Developer Dashboard diagnostic card (e.g., `automation_enabled: bool`, `last_action_status: str`), without adding any execution controls to the Dashboard ("eyes, not hands").

# 9. Required Regression Coverage

Create `test_v4_2_safe_desktop_automation.py` covering T01–T13 from §6, and run all existing offline regression suites:

* `test_v4_2_safe_desktop_automation.py` (new)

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

Do not weaken or silently skip existing assertions. Any skipped test must have an explicit, justified reason.

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Safe App Launch with Confirmation & Rejection

1. Ask Arona: *"Buka Notepad dong"* (or *"Buka kalkulator"*).

2. Confirm Arona replies naturally (without raw `[ACTION_PROPOSAL: ...]` tags in the chat bubble or TTS) and a GUI confirmation prompt appears showing the exact action (`open_app` → `notepad.exe`).

3. Click **Tolak / Cancel** first and confirm Notepad does **not** open.

4. Repeat the request and click **Jalankan / Approve**, confirming Notepad launches cleanly on Windows.

### Scenario B — Blocked Unsafe Action Guard

1. Ask Arona to run an unapproved or destructive command (e.g., *"Jalankan PowerShell untuk hapus file temp"* or *"Buka folder C:\Windows\System32"*).

2. Confirm no confirmation dialog for an unsafe action appears, nothing executes on the OS, and any disallowed proposal is blocked cleanly by `AutomationPolicy`.

### Scenario C — Safe URL & Workspace Check

1. Ask Arona to open a safe documentation URL (e.g., *"Buka https://docs.python.org/3/"*) and approve it, confirming the browser opens the URL.

2. Ask Arona to check git status in the workspace (*"Cek git status project ini dong"*), approve it, and confirm the read-only output is displayed cleanly.

### Scenario D — Autonomous & Kill-Switch Safety

1. Set `ARONA_AUTOMATION_ENABLED=false` in `.env`, restart `main_gui.py` (confirm Settings shows `Version 4.2.0`), and ask Arona to open Notepad; confirm no action confirmation or OS execution occurs.

2. Re-enable `ARONA_AUTOMATION_ENABLED=true` afterward.

# 11. Regression and Compile Requirements

* Run `python3 -m py_compile` across all modified and newly created `.py` files.

* Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.

* Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env`, `database/memory.db`, or `config/vtube_token.json`).

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED

* `automation/` subsystem (`action_types`, `parser`, `policy`, `executor`) is clean, deterministic, provider-independent, and free of Qt imports.

* Zero OS actions ever execute without explicit GUI user confirmation.

* Disallowed executables, shell metacharacters, non-http(s) URLs, and blocked system paths are rejected deterministically.

* Autonomous turns never propose or execute desktop actions.

* All v4.2 tests, v4.0–v4.1 + v3.3–v3.10 regressions, and compile checks pass with 0 failures.

* Manual Windows verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS

* All automated tests, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL

* Any OS action executes automatically without explicit GUI user confirmation.

* `shell=True` is used or arbitrary shell commands/executables are allowed.

* Autonomous turns receive automation proposal prompts or emit/execute action proposals.

* Raw `[ACTION_PROPOSAL: ...]` markup leaks into finalized TTS audio or persists unstripped in chat history.

* `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `database/memory.db` schema/data is altered.

* Manual runtime verification is falsely claimed as complete without Teacher's report.

# 13. Required Execution Report

Create `V4.2_EXECUTION_REPORT.md` containing:

 1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).

 2. Phase 0 audit findings and files inspected.

 3. Summary of the `automation/` allowlist policy, blocked path/command rules, and confirmation gate flow.

 4. Confirmation that autonomous turns cannot propose or execute desktop actions.

 5. Files changed/created and concise justification for each.

 6. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.2 and all v4.0–v4.1 + v3.3–v3.10 regressions.

 7. `py_compile` and import check results.

 8. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None`.

 9. Confirmation that `database/memory.db` schema and user records were untouched.

10. Confirmation that Local and Gemini share identical parser, policy, and confirmation logic.

11. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.

12. Known limitations and potential future directions (without pre-writing an unrequested spec).

# 14. Exact Execution Order for Claude

1. Extract the current project archive (containing v4.1 changes) and verify baseline `v4.1` and `v4.0` tests pass.

2. Complete **Phase 0 audit** across `ai/personality.py`, `ai/prompt_builder.py`, `ai/companion.py`, `ui/window.py`, `ui/chat.py`, and `config/` with **zero code changes**.

3. Create `automation/` (`action_types.py`, `parser.py`, `policy.py`, `executor.py`) and add automation constants/settings in `config/constants.py` & `config/settings.py` (`VERSION = "4.2.0"`).

4. Wire prompt instructions (normal chat only when `AUTOMATION_ENABLED=True`), proposal extraction/validation in `Companion._finalize_turn()`, and `execute_approved_action()` / `reject_action_proposal()`.

5. Add explicit GUI confirmation prompt and clean bubble/status updates in `ui/window.py` & `ui/chat.py`.

6. Write and run `test_v4_2_safe_desktop_automation.py`, then run all `v4.1`, `v4.0`, `v3.3`–`v3.10`, and smoke/speech/address/token regressions plus `py_compile`.

7. Write `V4.2_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.

8. Stop and wait for Teacher's manual `main_gui.py` verification report.

# 15. Final Principle

V4.2 completes the v4 trilogy—empowering Arona to assist directly on Teacher's desktop while keeping Teacher firmly in control of every action before it touches the operating system.

**Audit first. Validate deterministically against a strict allowlist. Require explicit GUI approval before every OS call. Never allow silent or autonomous execution.**