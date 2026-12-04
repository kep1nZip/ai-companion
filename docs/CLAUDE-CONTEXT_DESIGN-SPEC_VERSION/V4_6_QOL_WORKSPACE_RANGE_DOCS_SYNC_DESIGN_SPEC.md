# V4.6 — Documentation Sync & Read-File Line Range QoL

## 0. Milestone Identity

**Version:** v4.6.0  
**Name:** Documentation Sync & Read-File Line Range QoL  
**Status:** PLANNED — audit first, minimal deterministic implementation  
**Previous milestone:** v4.5.0 — Voice Streaming & Live2D Expression Sync  
**Primary goal:** Synchronize `ARONA_HANDOFF_CONTEXT.md` and `README.md` with the actual `v4.0–v4.5` architecture, and add safe optional line-range inspection (`start_line`, `end_line`) to `read_file` so Teacher can inspect specific sections of long workspace files without changing any security boundaries.

> **Core principle:** Keep project documentation truthful to the actual codebase and enhance workspace inspection ergonomically while preserving every v4.4 security invariant.

---

## 1. Why V4.6

1. **Documentation Drift:** `ARONA_HANDOFF_CONTEXT.md` and `README.md` still reflect the `v3.10` baseline and do not document the `v4.0–v4.5` capabilities (`chat_stream`, idle timeout, `session_episodes`, `automation/` package, `ActionConfirmCard`, post-action context loop, workspace inspection, `VoiceStreamWorker`, model-agnostic Live2D sync, `.env` flags, and current test suites).
2. **Long-File Inspection Limitation (logged in v4.4 §11):** `read_file` currently reads only from the beginning of a file up to `AUTOMATION_READ_FILE_MAX_CHARS = 2400`, preventing Teacher from inspecting middle or later sections of long source or log files.

### 1.1 Required Outcome

- **IMPLEMENTED:** `read_file` supports optional validated `start_line` / `end_line` parameters within all existing workspace/sensitivity/size/confirmation boundaries, and `ARONA_HANDOFF_CONTEXT.md` + `README.md` accurately reflect `v4.6.0`.

---

## 2. Scope & Non-Goals

### 2.1 In Scope
- Add optional `start_line` (1-indexed positive integer, default `1`) and `end_line` (1-indexed integer `>= start_line`, optional) support to `read_file` in `automation/policy.py`, `automation/executor.py`, `automation/action_types.py` (summary formatting), and `prompts/automation_rules.txt`.
- Update `ARONA_HANDOFF_CONTEXT.md` and `README.md` to accurately reflect the `v4.6.0` codebase, configuration keys, architecture, and test suites.
- Bump `VERSION = "4.6.0"` in `config/constants.py`.
- Add deterministic unit + security mutation tests in `test_v4_6_qol_docs_sync.py`.

### 2.2 Out of Scope
- No new action types beyond the existing `v4.4` set (`open_url`, `open_folder`, `open_app`, `clipboard_read`, `clipboard_write`, `run_safe_command`, `read_file`, `list_dir`).
- No file write, edit, delete, or command execution changes.
- No bypass of `ActionConfirmCard` GUI confirmation or `AutomationPolicy` workspace/sensitivity/binary checks.
- No changes to `CONVERSATION_HISTORY_MAX_MESSAGES` (must remain `None`), `database/memory.db` schema/data, or `v3.3–v4.5` core logic.
- No new LLM calls, embeddings, or background workers.

---

## 3. Architecture Guardrails

- `Companion` remains the sole orchestrator; `ContextBuilder` and `PromptBuilder` remain decoupled and untouched.
- `automation/` remains completely free of `PySide6` / `ui/` imports.
- `read_file` without `start_line` / `end_line` must preserve 100% backward-compatible behavior and output format.
- Autonomous flow (`_build_autonomous_contents`) remains strictly isolated from automation rules and execution.

---

## 4. Behavioral Contract for `read_file` Line Ranges

| Case | Expected Handling |
|---|---|
| `read_file` with no `start_line` / `end_line` | Reads from line 1 up to `AUTOMATION_READ_FILE_MAX_CHARS` (2400 chars), identical to v4.4 |
| `read_file` with valid `start_line=50, end_line=120` | Validates path first (workspace, non-sensitive, non-binary); slices lines 50..120 (1-indexed, inclusive), includes clear line-range header in output, truncates at 2400 chars if slice exceeds budget, and sanitizes control chars + `[ACTION_PROPOSAL` / `[Catatan sistem` markers |
| `start_line` only (`start_line=100`, no `end_line`) | Reads from line 100 onward up to `AUTOMATION_READ_FILE_MAX_CHARS` |
| Invalid `start_line` / `end_line` (`<= 0`, non-integer, boolean, or `end_line < start_line`) | Rejected deterministically by `AutomationPolicy.validate()` before any card or disk read |
| `start_line` beyond total line count of file | Executor returns clean informative message (e.g., file only has N lines) without crashing |
| Sensitive file (`.env`, `*.db`, `vtube_token.json`, `.git/*`) with line range | Rejected by `AutomationPolicy` before checking file contents; zero disk leak |

---

## 5. Phase 0 — Audit (NO CODE CHANGES)

Inspect before editing:
- `automation/policy.py`, `automation/executor.py`, `automation/action_types.py`, `automation/intent.py`, `automation/parser.py`
- `prompts/automation_rules.txt` (verify total character length stays within existing `v4.2` prompt-size test limits)
- `config/constants.py`, `config/settings.py`
- `ARONA_HANDOFF_CONTEXT.md`, `README.md`
- `test_v4_2_safe_desktop_automation.py`, `test_v4_4_workspace_inspection.py`, `test_v4_5_voice_streaming_live2d.py` (check any version-string assertions or `automation_rules.txt` length assertions).

---

## 6. Phase 1 — Deterministic Test Matrix (`test_v4_6_qol_docs_sync.py`)

- **T01:** `read_file` default (no range) preserves v4.4 output and truncation behavior.
- **T02:** `read_file` with `start_line` & `end_line` returns exact 1-indexed inclusive slice with line header.
- **T03:** `read_file` with `start_line` only reads from `start_line` to EOF/budget cap.
- **T04:** `read_file` with large line range still enforces `AUTOMATION_READ_FILE_MAX_CHARS` (2400) and sanitizes `[ACTION_PROPOSAL` + `[Catatan sistem` markers.
- **T05:** `read_file` with `start_line > total_lines` handles gracefully without exception.
- **T06:** Invalid line ranges (`start_line=0`, `-5`, `"abc"`, `True`, `end_line < start_line`) fail closed in `AutomationPolicy.validate()`.
- **T07:** Security invariants hold with line ranges: sensitive files, binary files, symlink escapes, and paths outside `allowed_workspaces` are blocked; `ActionConfirmCard` displays line range clearly and never auto-executes.
- **T08:** `prompts/automation_rules.txt` documents `start_line`/`end_line` concisely without exceeding existing prompt length constraints.
- **T09:** `ARONA_HANDOFF_CONTEXT.md` and `README.md` exist, reference `v4.6.0` / `v4.5` architecture accurately, and list current `.env` flags and test suites.
- **T10:** `VERSION == "4.6.0"`, `CONVERSATION_HISTORY_MAX_MESSAGES is None`, `database/memory.db` untouched.

---

## 7. Phase 2 — Minimal Implementation

1. Update `AutomationPolicy._validate_read_file` to parse and validate optional `start_line` and `end_line` (reject `bool`, non-int, `< 1`, or `end_line < start_line`), storing normalized integer values in `ActionProposal.args`.
2. Update `format_action_summary` in `automation/action_types.py` so `ActionConfirmCard` shows the requested line range (e.g., `Baca file: ai/companion.py (baris 120–180)`) when specified.
3. Update `ActionExecutor._read_file` to slice decoded text lines according to `start_line`..`end_line` while keeping the `65536`-byte read cap, `2400`-char output cap, binary NUL/UTF-8 check, and marker sanitization intact.
4. Update `prompts/automation_rules.txt` concisely with `start_line`/`end_line` usage (respecting existing max char test limits).
5. Update `ARONA_HANDOFF_CONTEXT.md` and `README.md` to match `v4.6.0`.
6. Update `VERSION = "4.6.0"` in `config/constants.py` (and adjust any strict `== "4.5.0"` version check in `test_v4_5_voice_streaming_live2d.py` to `>= "4.5.0"` if needed, without weakening any other assertion).

---

## 8. Phase 3 — Developer Dashboard

No changes required; existing read-only diagnostics remain sufficient.

---

## 9. Required Regression & Mutation Coverage

- Run `test_v4_6_qol_docs_sync.py` (including security mutation checks for line-range validation, max-char truncation, sanitization, and sensitive-file blocking).
- Run full regression suites: `test_v4_5_voice_streaming_live2d.py` through `test_v4_0_streaming_presence.py`, `test_v3_10_evidence_consistency.py` through `test_v3_3_reference_recall.py`, `test_address_memory.py`, `test_speech_toggle.py`, `test_local_max_tokens.py`, and `test_gui_smoke.py`.

---

## 10. Manual Runtime Verification (`main_gui.py`)

- **Scenario A:** Check Settings shows `Version 4.6.0`. Ask `"Baca file ai/companion.py baris 1 sampai 40"` -> verify `ActionConfirmCard` displays line range `1–40` -> click **Jalankan** -> verify lines 1–40 appear cleanly.
- **Scenario B:** Ask `"Baca file .env baris 1 sampai 5"` -> verify blocked with no confirmation card and no file content leaked.

---

## 11. Compile & Import Requirements

- `python -m py_compile` on all modified and new `.py` files must exit 0.
- Clean import verification of `automation.*`, `ai.companion`, and `config.*`.

---

## 12. PASS / CONDITIONAL PASS / FAIL Criteria

- **PASS — IMPLEMENTED:** All automated tests, security mutation checks, regression suites, and manual Scenarios A–B pass; docs match `v4.6.0`.
- **CONDITIONAL PASS:** Automated suite and compile checks pass, awaiting Teacher's manual confirmation of Scenarios A–B.
- **FAIL:** Any regression in `v3.3–v4.5`, sensitive file or path-traversal bypass via line-range args, `automation_rules.txt` exceeding prompt budget, or accidental mutation of `database/memory.db`.

---

## 13. Required Execution Report (`V4.6_EXECUTION_REPORT.md`)

Must include: (1) Final status, (2) Phase 0 audit findings, (3) Line-range & documentation summary, (4) Files changed/created, (5) Exact test & mutation check results, (6) Compile/import results, (7) Confirmation `CONVERSATION_HISTORY_MAX_MESSAGES` is `None`, (8) Confirmation `database/memory.db` untouched, (9) Provider parity confirmation, (10) Manual checklist marked **NOT YET VERIFIED**, (11) Known limitations.

---

## 14. Exact Execution Order for Claude

1. Extract project archive (with full `v4.5.0` changes) and verify baseline.
2. Execute Phase 0 audit with zero code changes.
3. Implement minimal changes in `automation/`, `prompts/automation_rules.txt`, `config/constants.py`, `ARONA_HANDOFF_CONTEXT.md`, and `README.md`.
4. Write and run `test_v4_6_qol_docs_sync.py` + mutation checks.
5. Run full `v3.3–v4.5` regression suites and `py_compile`.
6. Write `V4.6_EXECUTION_REPORT.md` with manual checklist marked **NOT YET VERIFIED**.
7. Output ONLY changed/new files preserving directory structure (no `.zip`, no `.env`, no `database/memory.db`).

---

## 15. Final Principle

**Keep documentation honest to the running code, and make workspace inspection sharper without relaxing a single security gate.**