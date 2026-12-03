"""v4.2 — Model data aksi desktop (immutable, tanpa Qt, tanpa I/O)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

ACTION_OPEN_URL = "open_url"
ACTION_OPEN_FOLDER = "open_folder"
ACTION_OPEN_APP = "open_app"
ACTION_CLIPBOARD_READ = "clipboard_read"
ACTION_CLIPBOARD_WRITE = "clipboard_write"
ACTION_RUN_SAFE_COMMAND = "run_safe_command"
ACTION_READ_FILE = "read_file"  # v4.4 (baca-saja)
ACTION_LIST_DIR = "list_dir"    # v4.4 (baca-saja)

ALL_ACTION_TYPES: tuple[str, ...] = (
    ACTION_OPEN_URL,
    ACTION_OPEN_FOLDER,
    ACTION_OPEN_APP,
    ACTION_CLIPBOARD_READ,
    ACTION_CLIPBOARD_WRITE,
    ACTION_RUN_SAFE_COMMAND,
    ACTION_READ_FILE,
    ACTION_LIST_DIR,
)

# Aksi inspeksi workspace: tidak mengubah apa pun, tetapi tetap WAJIB konfirmasi.
INSPECTION_ACTION_TYPES: tuple[str, ...] = (ACTION_READ_FILE, ACTION_LIST_DIR)

ACTION_LABELS: dict[str, str] = {
    ACTION_OPEN_URL: "Buka URL di browser",
    ACTION_OPEN_FOLDER: "Buka folder",
    ACTION_OPEN_APP: "Buka aplikasi",
    ACTION_CLIPBOARD_READ: "Baca clipboard",
    ACTION_CLIPBOARD_WRITE: "Salin teks ke clipboard",
    ACTION_RUN_SAFE_COMMAND: "Jalankan perintah baca-saja",
    ACTION_READ_FILE: "Baca isi file (baca-saja)",
    ACTION_LIST_DIR: "Lihat isi folder (baca-saja)",
}


@dataclass(frozen=True)
class ActionProposal:
    """Usulan aksi (dari LLM, atau hasil normalisasi policy). `args` tuple
    supaya immutable & bisa dibandingkan persis (kontrak persetujuan)."""

    action_id: str
    action_type: str
    target: str = ""
    args: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class ValidationResult:
    allowed: bool
    reason: str = ""
    normalized_target: str = ""
    normalized_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionExecutionResult:
    success: bool
    action_type: str
    message: str
    output: str = ""


@dataclass(frozen=True)
class TurnActionOutcome:
    """Hasil pemrosesan aksi untuk SATU giliran chat: teks bersih (tanpa tag),
    proposal tervalidasi yang menunggu konfirmasi (atau None), dan catatan
    untuk Teacher bila proposal diblokir/tak valid."""

    clean_reply: str
    proposal: Optional[ActionProposal] = None
    notice: str = ""


def format_action_summary(proposal: ActionProposal, max_chars: int = 300) -> str:
    """Ringkasan satu baris untuk kartu konfirmasi (target dipotong)."""
    if proposal.action_type == ACTION_CLIPBOARD_READ:
        return "(isi clipboard saat ini)"
    if proposal.action_type == ACTION_CLIPBOARD_WRITE:
        text = proposal.target
        shown = text if len(text) <= max_chars else text[:max_chars] + "…"
        return f"{shown}  [{len(text)} karakter]"
    if proposal.action_type == ACTION_RUN_SAFE_COMMAND:
        text = " ".join((proposal.target, *proposal.args)).strip()
    else:
        text = proposal.target
    return text if len(text) <= max_chars else text[:max_chars] + "…"