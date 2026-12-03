"""v4.2 — Safe Desktop Automation.

Paket ini TIDAK mengimpor PySide6/ui dan TIDAK memanggil LLM. Tiga tahap
terpisah: proposal (parser) -> validasi deterministik (policy) -> eksekusi
(executor, hanya setelah konfirmasi eksplisit Teacher di GUI)."""
from __future__ import annotations

from automation.action_types import (
    ACTION_CLIPBOARD_READ,
    ACTION_CLIPBOARD_WRITE,
    ACTION_OPEN_APP,
    ACTION_OPEN_FOLDER,
    ACTION_LIST_DIR,
    ACTION_OPEN_URL,
    ACTION_READ_FILE,
    ACTION_RUN_SAFE_COMMAND,
    ALL_ACTION_TYPES,
    INSPECTION_ACTION_TYPES,
    ActionExecutionResult,
    ActionProposal,
    TurnActionOutcome,
    ValidationResult,
    format_action_summary,
)
from automation.executor import ActionExecutor
from automation.intent import looks_like_action_request, request_grounds_action
from automation.parser import (
    ParsedReply, StreamMarkerFilter, extract_action_proposal, neutralize_action_markup, parse_reply, strip_action_markup,
)
from automation.policy import AutomationPolicy, is_sensitive_name, parse_allowed_apps, parse_allowed_workspaces

__all__ = [
    "ACTION_CLIPBOARD_READ", "ACTION_CLIPBOARD_WRITE", "ACTION_OPEN_APP", "ACTION_OPEN_FOLDER",
    "ACTION_OPEN_URL", "ACTION_RUN_SAFE_COMMAND", "ACTION_READ_FILE", "ACTION_LIST_DIR", "ALL_ACTION_TYPES",
    "INSPECTION_ACTION_TYPES", "neutralize_action_markup", "is_sensitive_name", "parse_allowed_workspaces",
    "ActionExecutionResult", "ActionProposal", "TurnActionOutcome", "ValidationResult",
    "format_action_summary", "ActionExecutor", "ParsedReply", "StreamMarkerFilter",
    "extract_action_proposal", "parse_reply", "strip_action_markup",
    "AutomationPolicy", "parse_allowed_apps", "looks_like_action_request", "request_grounds_action",
]