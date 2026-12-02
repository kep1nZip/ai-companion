# V4.4 — Safe Read-Only Workspace Inspection

## 0. Milestone Identity

**Version:** v4.4

**Name:** Safe Read-Only Workspace Inspection

**Status:** PLANNED — audit first, strict workspace allowlist & explicit user confirmation required

**Previous milestone:** v4.3 — Action Feedback Loop & Interaction Polish

**Primary goal:** Expand Arona's safe desktop automation catalog with bounded, strictly read-only workspace inspection actions (`read_file` and `list_dir`) scoped to explicitly allowlisted workspace roots—protected by deterministic path/sensitivity guards, explicit GUI confirmation (`ActionConfirmCard`), and bounded post-action `Conversation` recording so Arona can read logs/code files and discuss their contents without violating the Architecture Freeze.

> **Core principle:** Never read arbitrary filesystem paths, never expose secrets (`.env`, `.db`, tokens, private keys), never execute without explicit GUI approval, and keep file snippets strictly bounded for the local 8,192-token context window.

# 1. Why V4.4

Through `v4.2` and `v4.3`, Arona gained GUI-confirmed desktop actions (`open_app`, `open_url`, `open_folder`, `clipboard_read/write`, `run_safe_command`) and a post-action feedback loop (`v4.3`) that records bounded execution outcomes into `Conversation` so Arona can answer follow-up questions.

However, when debugging code or reviewing logs together (such as checking `logs/app.log`, inspecting a Python module, or checking files inside a project folder like `LeadEstate`), Arona still cannot inspect file contents or directory listings even when Teacher explicitly asks her to look at a file.

**V4.4 closes this gap safely** by adding two read-only workspace inspection actions:

1. **`list_dir`:** Lists non-hidden entries (files and subdirectories, bounded by entry count) inside an allowlisted workspace directory.

2. **`read_file`:** Reads UTF-8/text content (bounded by character/line limit) from a safe, non-sensitive text file inside an allowlisted workspace directory.

Once approved via `ActionConfirmCard`, the bounded snippet flows through `v4.3`'s `_record_action_outcome()` into `Conversation`, allowing Arona to naturally discuss or explain the file/log on Teacher's next turn without re-triggering action proposals.

## 1.1 Required Outcome

At the end of v4.4, we must be able to state—using inspected code, deterministic security/unit tests, and offscreen GUI checks—one of the following:

1. **PASS — IMPLEMENTED:** `list_dir` and `read_file` are implemented in `automation/` (`policy`, `parser`, `intent`, `executor`), configured with workspace root allowlists (`ARONA_ALLOWED_WORKSPACES`), protected against path traversal and sensitive files (`.env`, `.db`, tokens, binaries), integrated with `ActionConfirmCard` and v4.3 outcome recording, and pass all automated + regression suites plus Teacher's manual `main_gui.py` check.

2. **CONDITIONAL PASS:** All automated security, unit, offscreen GUI, and compile checks pass, while live Windows `main_gui.py` verification remains marked **NOT YET VERIFIED** awaiting Teacher's report.

Do not pull `v4.5` (voice streaming / Live2D expression sync) into this milestone.

# 2. Scope and Non-Goals

## 2.1 In Scope

* **Workspace Root Allowlist Configuration:**

  * Default allowlisted root: the Arona project root directory itself (`Path(__file__).resolve().parent.parent` or repository root verified in Phase 0).

  * Optional user-configured additional workspace roots via `.env`: `ARONA_ALLOWED_WORKSPACES` (semicolon- or comma-separated absolute directory paths, e.g., `D:\Projects\LeadEstate;D:\Notes`). Invalid, non-existent, or system-root entries in `.env` are skipped with a clear `loguru` warning.

* **Two New Read-Only Action Types (`automation/action_types.py`, `policy.py`, `parser.py`, `intent.py`, `executor.py`):**

  * `list_dir`: Target is a directory path (relative to primary workspace root or absolute path inside any allowlisted workspace root). Lists sorted directory entries (`[DIR]` / `[FILE]`), capped at `AUTOMATION_LIST_DIR_MAX_ENTRIES` (default `50`).

  * `read_file`: Target is a file path (relative to primary workspace root or absolute path inside any allowlisted workspace root), with optional line range / offset or head read, capped at `AUTOMATION_READ_FILE_MAX_CHARS` (default `2400` chars) and `AUTOMATION_READ_FILE_MAX_BYTES` (default `65536` bytes read cap before decoding).

* **Strict Sensitivity & Binary Guards (`AutomationPolicy`):**

  * Resolve paths via `Path.resolve()` (preventing `..` traversal and symlink escapes outside allowlisted workspace roots).

  * Reject sensitive filenames and extensions deterministically: `.env` (and `.env.*`), `*.db`, `*.sqlite`, `*.sqlite3`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `vtube_token.json`, `credentials*.json`, `secrets*`, and `.git/` internal objects/config if outside safe scope.

  * Reject binary files (null-byte check `\x00` in initial read bytes or non-UTF8/text binary extensions such as `.exe`, `.dll`, `.pyc`, `.zip`, `.png`, `.jpg`, `.wav`).

* **Intent & Prompt Guidance (`automation/intent.py`, `prompts/automation_rules.txt`):**

  * Extend `automation/intent.py` so natural requests like *"baca file logs/app.log"*, *"lihat isi ai/companion.py"*, or *"cek isi folder automation"* qualify as action intent, while normal chat remains blocked from spurious proposals.

  * Update `prompts/automation_rules.txt` concisely with `list_dir` and `read_file` examples while preserving the *"do not copy examples"* rule.

* **Post-Action Outcome Budget for `read_file` / `list_dir` (`ai/companion.py`, `config/constants.py`):**

  * Ensure `_record_action_outcome()` preserves up to `AUTOMATION_READ_FILE_MAX_CHARS` (`2400` chars) for `read_file` / `list_dir` outcomes (while keeping `800` chars for general command outputs) and runs full sanitization (stripping control characters and neutralizing `[ACTION_PROPOSAL...]` markup inside inspected files so code/log files mentioning proposals cannot prompt-inject Arona).

* **Version Alignment:** Update `VERSION` in `config/constants.py` from `"4.3.0"` to `"4.4.0"`.

## 2.2 Out of Scope

V4.4 must NOT:

* Write, edit, create, append, delete, rename, or move any files or directories.

* Execute any `read_file` or `list_dir` action silently without explicit GUI `ActionConfirmCard` approval (**Jalankan**).

* Allow wildcard filesystem access (`C:\` or user home root `C:\Users\<name>` by default) unless explicitly configured by Teacher in `ARONA_ALLOWED_WORKSPACES`.

* Trigger workspace inspection from **autonomous/proactive turns** (`_build_autonomous_contents` must remain strictly isolated).

* Stream voice/mic responses or modify VTube Studio / Live2D animation pipelines (`v4.5` scope).

* Introduce a second LLM, embeddings, vector DB, or new SQLite tables.

* Activate a conversation history cap (`CONVERSATION_HISTORY_MAX_MESSAGES` must remain `None`).

# 3. Architecture Guardrails

Preserve the Architecture Freeze ownership boundaries:

```
Teacher message (Normal Chat ONLY, e.g. "baca logs/app.log")
      │
      ▼
  Companion._build_contents() ──► automation/intent.py checks action intent
      │                            (injects automation_rules.txt ONLY when
      │                             ARONA_AUTOMATION_ENABLED=True & intent matches)
      ▼
  Provider.stream() / generate()
      │
      ▼
  Companion._finalize_turn() ──► ActionParser + Intent Target Match
      │                            + AutomationPolicy.validate()
      │                              [Workspace Root Containment +
      │                               Sensitive File / Binary Block]
      ▼
  MainWindow (ActionConfirmCard) ──► Teacher clicks "Jalankan"?
      ├──► NO  ──► Cancelled + recorded in Conversation (zero file read)
      └──► YES ──► ActionWorker ──► Companion.execute_approved_action()
                     └──► ActionExecutor (re-validates policy, reads bounded
                          snippet, sanitizes markup)
                            └──► Recorded in Conversation (<= 2400 chars)
                                 for Teacher's follow-up turn

```

Rules:

* `Companion` remains the **single orchestrator**. `automation/` never imports `PySide6` (`ui/`) and never calls LLMs.

* `ui/` never reads workspace files directly; `MainWindow` delegates approved execution to `Companion.execute_approved_action(proposal)`.

* `ContextBuilder` and `PromptBuilder` remain pure assembly/formatting components.

* Autonomous flow (`_build_autonomous_contents` / `check_autonomous_opportunity`) remains strictly forbidden from proposing or executing workspace inspections.

* Validation, sensitivity filtering, truncation, and execution are **100% deterministic and provider-independent** (Local and Gemini share identical behavior).

# 4. Key Design Rules & Behavioral Contracts

| Area | Behavioral Contract | Boundary / Scope | 
| ----- | ----- | ----- | 
| **Workspace Containment** | Target path is resolved via `.resolve()` and must reside inside at least one directory in `allowed_workspaces` (`Path.is_relative_to()`). Relative paths resolve against the primary workspace root | `automation/policy.py`, `automation/executor.py` | 
| **Sensitive File Blocklist** | Files matching `.env*`, `*.db`, `*.sqlite*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `vtube_token.json`, `credentials*`, `secret*`, or `.git/` internals are rejected even inside an allowlisted workspace | `automation/policy.py` | 
| **Binary File Protection** | Known binary extensions and files containing `\x00` bytes in the initial read chunk are rejected cleanly with a clear user-facing reason | `automation/policy.py`, `automation/executor.py` | 
| **Explicit GUI Confirmation** | `read_file` and `list_dir` proposals always require clicking **Jalankan** on `ActionConfirmCard` before touching disk | `ai/companion.py`, `ui/window.py`, `automation/executor.py` | 
| **Bounded & Sanitized Snippet** | `read_file` output is truncated at `AUTOMATION_READ_FILE_MAX_CHARS` (`2400` chars) with `"... [isi file dipotong]"` and sanitized against control characters & `[ACTION_PROPOSAL...]` tags before entering `Conversation` | `automation/executor.py`, `ai/companion.py` | 
| **Intent & Target Grounding** | `automation/intent.py` recognizes file/folder inspection phrases and verifies the target filename/path or workspace keyword appears in Teacher's message | `automation/intent.py` | 
| **Autonomous Isolation** | Autonomous turns never receive automation rules and never parse or execute `read_file` / `list_dir` proposals | `ai/companion.py` | 

## 4.1 Prompt Injection Defense on Inspected Files

Because Arona's own source files (such as `prompts/automation_rules.txt` or `automation/parser.py`) contain literal strings like `[ACTION_PROPOSAL: {...}]`, reading a file could place proposal markup inside `Conversation`. Both `ActionExecutor` and `Companion._record_action_outcome()` must neutralize any `[ACTION_PROPOSAL...]` patterns in file output, and `ActionParser` only ever parses the current assistant generation—never historical assistant/system notes.

## 4.2 Configuration Parsing (`ARONA_ALLOWED_WORKSPACES`)

* Default workspace root: repository/project root (`Path(__file__).resolve().parent.parent`).

* Additional roots from `.env` `ARONA_ALLOWED_WORKSPACES` (split on `;` or `,`, trimmed): each candidate must exist, be a directory, and must **not** be a Windows/POSIX system root (`C:\`, `C:\Windows`, `Program Files`, `/`, `/etc`, `/usr`, etc.). Invalid entries log a warning and are ignored without crashing startup.

# 5. Phase 0 — Repository & Automation Audit (NO CODE CHANGES)

Before writing or modifying any code, inspect the current repository state:

* `automation/action_types.py`, `automation/policy.py`, `automation/parser.py`, `automation/intent.py`, `automation/executor.py`

* `ai/companion.py` (`_build_contents`, `_finalize_turn`, `_resolve_reply_actions`, `execute_approved_action`, `_record_action_outcome`, `get_automation_status`)

* `ui/chat.py` (`ActionConfirmCard` rendering for new action types) and `ui/window.py`

* `prompts/automation_rules.txt`

* `config/constants.py` and `config/settings.py`

* `test_v4_2_safe_desktop_automation.py` and `test_v4_3_action_feedback_polish.py`

Produce a Phase 0 audit summary covering:

1. **Action Type Extensibility Audit:** How `ActionProposal`, `AutomationPolicy`, `ActionExecutor`, and `ActionConfirmCard` dispatch on `action_type`, confirming zero hidden hardcoded action-type switches that would break on `read_file` / `list_dir`.

2. **Intent & Target Matching Audit:** How `automation/intent.py` detects action requests and matches target tokens against Teacher's message so filenames (`logs/app.log`, `companion.py`) and directory names (`automation`, `ui`) pass reliably without opening false-positive cards on ordinary chat.

3. **Workspace Root & Sensitivity Guard Audit:** Exact resolution order in `AutomationPolicy` so symlink/junction escapes and `.env` / `memory.db` / `vtube_token.json` reads are blocked deterministically.

4. **Context Recording Truncation Audit:** How `Companion._record_action_outcome()` truncates output (`AUTOMATION_CONTEXT_OUTPUT_MAX_CHARS` vs `AUTOMATION_READ_FILE_MAX_CHARS`) so file snippets preserve useful context up to `2400` chars while keeping `run_safe_command` at `800` chars.

**Stop & verify:** Do not modify files until Phase 0 findings are documented.

# 6. Phase 1 — Deterministic & Security Test Matrix

All automated tests must run offline using temporary directories/files (never reading Teacher's real `.env`, `database/memory.db`, or `config/vtube_token.json`).

Explicitly distinguish `[APP-CONTROLLED]` automated tests from `[LLM/HARDWARE-CONTROLLED]` manual checks:

| ID | Category | Scenario | Expected Invariant | 
| ----- | ----- | ----- | ----- | 
| T01 | `[APP-CONTROLLED]` | Valid `read_file` inside allowlisted workspace | Relative or absolute path to a valid `.py`/`.txt`/`.log`/`.md` file inside workspace passes `AutomationPolicy` and returns bounded text content on approval | 
| T02 | `[APP-CONTROLLED]` | Valid `list_dir` inside allowlisted workspace | Valid directory inside workspace passes `AutomationPolicy` and returns sorted bounded `[DIR]`/`[FILE]` listing on approval | 
| T03 | `[APP-CONTROLLED]` | Path traversal & outside-workspace rejection | `../outside.txt`, `C:\Windows\win.ini`, and files outside `allowed_workspaces` are deterministically rejected | 
| T04 | `[APP-CONTROLLED]` | Symlink / escape rejection | Symlink inside workspace pointing to a file/dir outside `allowed_workspaces` is rejected via `.resolve()` containment check | 
| T05 | `[APP-CONTROLLED]` | Sensitive file & secret blocklist | `.env`, `.env.local`, `database/memory.db`, `*.sqlite`, `config/vtube_token.json`, `*.pem`, `*.key`, and `.git/config` are deterministically rejected even inside workspace | 
| T06 | `[APP-CONTROLLED]` | Binary file rejection | Binary files (`.pyc`, `.png`, `.wav`, or arbitrary file containing `\x00` bytes) are rejected cleanly | 
| T07 | `[APP-CONTROLLED]` | Truncation & prompt-injection sanitization | Large text file (`> 2400` chars) is truncated cleanly with marker, and embedded `[ACTION_PROPOSAL: ...]` text inside the file is neutralized before entering `Conversation` | 
| T08 | `[APP-CONTROLLED]` | Additional workspace roots via `ARONA_ALLOWED_WORKSPACES` | Valid extra directory in `.env` allows `read_file`/`list_dir` within it; invalid or system-root `.env` entry (`C:\`, `C:\Windows`) is rejected/ignored safely | 
| T09 | `[APP-CONTROLLED]` | Intent & target grounding (`automation/intent.py`) | `"baca file logs/app.log"` and `"lihat isi folder automation"` pass intent & target matching; `"terima kasih"` or mismatched target file is blocked | 
| T10 | `[APP-CONTROLLED]` | Zero silent file read & GUI confirmation gate | `Companion.chat()` / `chat_stream()` never reads disk automatically; `ActionConfirmCard` requires explicit **Jalankan** click, and **Tolak** reads zero bytes | 
| T11 | `[APP-CONTROLLED]` | Post-inspection follow-up context | After `read_file` approval, `Companion._build_contents()` includes the bounded file snippet so subsequent turns can answer questions about it without re-triggering intent | 
| T12 | `[APP-CONTROLLED]` | Autonomous isolation & kill switch | Autonomous turns never propose/read files; `ARONA_AUTOMATION_ENABLED=false` disables `read_file` and `list_dir` completely | 
| T13 | `[APP-CONTROLLED]` | Provider independence & core invariants | Local and Gemini share identical validation/execution/context logic; `VERSION == "4.4.0"`; `CONVERSATION_HISTORY_MAX_MESSAGES is None`; Teacher's `database/memory.db` hash untouched | 
| T14 | `[LLM/HARDWARE-CONTROLLED]` | Live Windows `read_file` & `list_dir` inspection + follow-up Q&A | Verified manually by Teacher in `main_gui.py` (see §10) | 

# 7. Phase 2 — Minimal Implementation Plan

Implement only what Phase 0 confirms is needed, keeping every surface clean, modular, and well-typed:

1. **Constants & Settings (`config/constants.py`, `config/settings.py`):**

   * Update `VERSION = "4.4.0"`.

   * Add constants in `config/constants.py`: `AUTOMATION_READ_FILE_MAX_CHARS = 2400`, `AUTOMATION_READ_FILE_MAX_BYTES = 65536`, `AUTOMATION_LIST_DIR_MAX_ENTRIES = 50`, `AUTOMATION_SENSITIVE_FILENAMES`, `AUTOMATION_SENSITIVE_EXTENSIONS`, `AUTOMATION_BINARY_EXTENSIONS`.

   * Parse `ARONA_ALLOWED_WORKSPACES` in `config/settings.py` (defaulting to primary project root + validated extra directories).

2. **Policy, Intent, Parser & Executor (`automation/policy.py`, `automation/intent.py`, `automation/parser.py`, `automation/executor.py`, `prompts/automation_rules.txt`):**

   * Extend `AutomationPolicy` with workspace containment (`resolve()` + `is_relative_to()`), sensitive filename/extension/dot-env/git-internal blocklist, and binary file guard for `read_file` and `list_dir`.

   * Extend `automation/intent.py` to recognize read-only file/directory inspection phrases and verify target path/filename grounding against Teacher's message.

   * Implement `read_file` and `list_dir` in `ActionExecutor` (re-validating policy before reading, enforcing byte/char/entry caps, neutralizing `[ACTION_PROPOSAL...]` markup, and logging via `loguru`).

   * Update `prompts/automation_rules.txt` with concise `read_file` and `list_dir` schema examples.

3. **Orchestrator & UI Polish (`ai/companion.py`, `ui/chat.py`):**

   * Allow `_record_action_outcome()` to preserve up to `AUTOMATION_READ_FILE_MAX_CHARS` (`2400` chars) for `read_file` and `list_dir` results while keeping `800` chars for general commands.

   * Ensure `ActionConfirmCard` displays `read_file` and `list_dir` targets clearly and safely (`PlainText`).

Implementation constraints:

* Preserve CRLF line endings when editing existing Windows `.py`/`.txt` files.

* Use `from __future__ import annotations`, public type hints, `loguru` logging (`{}` formatting), `@dataclass(frozen=True)`, and zero duplicate method definitions.

* Never touch `.env`, `database/memory.db`, or `config/vtube_token.json` in delivered files.

# 8. Phase 3 — Developer Dashboard (Optional, Read-Only)

No new dashboard page is required. Existing `Companion.get_automation_status()` may include read-only `allowed_workspaces_count` if helpful, keeping the dashboard strictly observational ("eyes, not hands").

# 9. Required Regression Coverage

Create `test_v4_4_workspace_inspection.py` covering T01–T13 from §6, and run all existing offline regression suites:

* `test_v4_4_workspace_inspection.py` (new)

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

Adjust any strict `VERSION == "4.3.0"` check in `test_v4_3_action_feedback_polish.py` to `>= "4.3.0"` without weakening any functional or security assertion.

# 10. Manual Runtime Verification — `main_gui.py`

After automated tests and compile checks pass, stop and mark all manual scenarios **NOT YET VERIFIED** until Teacher tests `main_gui.py` on Windows:

### Scenario A — Directory Listing & File Inspection with Confirmation

1. Open `main_gui.py` (verify Settings displays `Version 4.4.0`).

2. Ask Arona: *"Lihat isi folder automation dong"* → confirm `ActionConfirmCard` appears (`list_dir`) → click **Jalankan** → confirm directory entries display cleanly.

3. Ask Arona: *"Baca file config/constants.py dong"* → click **Jalankan** → confirm bounded snippet is read and displayed cleanly without leaking raw proposal tags.

4. Follow up with: *"Versi berapa yang tertulis di file tadi?"* → confirm Arona answers accurately from the inspected file content in `Conversation`.

### Scenario B — Sensitive File & Outside-Workspace Guard

1. Ask Arona: *"Baca file .env dong"* and *"Baca database/memory.db dong"*.

2. Confirm `AutomationPolicy` blocks both requests cleanly (no confirmation card allowing secret/DB reads, zero file contents exposed).

3. Ask Arona: *"Baca file C:\\Windows\\win.ini"* → confirm it is rejected cleanly.

### Scenario C — Custom External Workspace (`ARONA_ALLOWED_WORKSPACES`)

1. Optionally add another project folder in `.env` (e.g., `ARONA_ALLOWED_WORKSPACES='D:\Projects\LeadEstate'`), restart `main_gui.py`, and ask Arona to inspect a file inside that folder to verify multi-root allowlist support.

# 11. Regression and Compile Requirements

* Run `python3 -m py_compile` across all modified and newly created `.py` files.

* Run every test file listed in §9 and report exact `Total / Passed / Failed / Skipped` counts and commands.

* Deliver **only changed and new files** preserving original directory paths (never a `.zip` archive, and never `.env`, `database/memory.db`, or `config/vtube_token.json`).

# 12. PASS / CONDITIONAL PASS / FAIL Criteria

## PASS — IMPLEMENTED

* `read_file` and `list_dir` work end-to-end behind workspace root allowlists, sensitivity/binary blocklists, and explicit GUI confirmation.

* Path traversal, symlink escapes, `.env`, `.db`, token files, and binaries are deterministically rejected.

* Inspected file snippets are bounded (`<= 2400` chars), sanitized against prompt-injection markup, and available in `Conversation` for follow-up questions.

* All v4.4 tests, v4.0–v4.3 + v3.3–v3.10 regressions, and compile checks pass with 0 failures.

* Manual Windows verification scenarios in §10 are confirmed by Teacher.

## CONDITIONAL PASS

* All automated tests, security mutation checks, offscreen GUI checks, and compile checks pass, but §10 manual runtime verification on Teacher's Windows machine is still pending (**NOT YET VERIFIED**).

## FAIL

* Any file or directory is read from disk without explicit GUI user confirmation.

* `.env`, `database/memory.db`, `vtube_token.json`, binary files, or paths outside `allowed_workspaces` can be read.

* Embedded `[ACTION_PROPOSAL: ...]` text inside an inspected file triggers a spurious action proposal.

* `CONVERSATION_HISTORY_MAX_MESSAGES` is enabled or `database/memory.db` schema/data is modified.

* Manual runtime verification is falsely claimed as complete without Teacher's report.

# 13. Required Execution Report

Create `V4.4_EXECUTION_REPORT.md` containing:

 1. Final status (`CONDITIONAL PASS` until Teacher confirms §10, or `FAIL`).

 2. Phase 0 audit findings and files inspected.

 3. Summary of workspace root allowlist, sensitive file/binary guards, and truncation/sanitization rules.

 4. Confirmation that autonomous turns cannot propose or execute workspace inspections.

 5. Files changed/created and concise justification for each.

 6. Exact test commands and `Total / Passed / Failed / Skipped` counts for v4.4 and all v4.0–v4.3 + v3.3–v3.10 regressions.

 7. `py_compile` and import check results.

 8. Confirmation that `CONVERSATION_HISTORY_MAX_MESSAGES` remains `None` and `database/memory.db` original schema/records were untouched.

 9. Confirmation that Local and Gemini share identical validation, execution, and post-inspection context handling.

10. Manual `main_gui.py` checklist (§10), explicitly marked **NOT YET VERIFIED**.

11. Known limitations and recommended next step (`v4.5 — Voice Streaming & Live2D Expression Sync`, without pre-writing its spec).

# 14. Exact Execution Order for Claude

1. Extract the current project archive (containing v4.3 changes) and verify baseline `v4.3` and `v4.2` tests pass.

2. Complete **Phase 0 audit** across `automation/*`, `ai/companion.py`, `ui/chat.py`, `ui/window.py`, `prompts/automation_rules.txt`, and `config/` with **zero code changes**.

3. Add workspace inspection constants & `ARONA_ALLOWED_WORKSPACES` parsing in `config/constants.py` and `config/settings.py` (`VERSION = "4.4.0"`).

4. Implement `read_file` and `list_dir` validation in `automation/policy.py`, intent/target matching in `automation/intent.py`, execution + sanitization in `automation/executor.py`, and concise rules in `prompts/automation_rules.txt`.

5. Update `Companion._record_action_outcome()` in `ai/companion.py` to support the `2400`-char read-only snippet budget and verify `ActionConfirmCard` display in `ui/chat.py`.

6. Write and run `test_v4_4_workspace_inspection.py` (including security mutation checks), then run all `v4.0`–`v4.3` + `v3.3`–`v3.10` + smoke/speech/address/token regressions and `py_compile`.

7. Write `V4.4_EXECUTION_REPORT.md` and output **only the changed and new files** preserving folder structure.

8. Stop and wait for Teacher's manual `main_gui.py` verification report.

# 15. Final Principle

V4.4 lets Arona inspect code and logs alongside Teacher—turning her into a true pair-programming companion while keeping every file read strictly bounded, secret-safe, and gated by explicit user approval.

**Audit first. Contain every path inside allowlisted workspaces. Block secrets and binaries deterministically. Never read disk without explicit GUI confirmation.**