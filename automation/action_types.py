"""v4.2 — Model data aksi desktop (immutable, tanpa Qt, tanpa I/O)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

from config.constants import AUTOMATION_MAX_LINE_NUMBER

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


_LINE_NUMBER_RE = re.compile(r"[0-9]{1,9}")


def parse_line_range(args: Sequence[object]) -> tuple[Optional[tuple[int, Optional[int]]], str]:
    """v4.6 — Murni (tanpa I/O): `args` read_file = () | (start,) | (start, end) -> ((start, end|None), "")
    atau (None, alasan). Hanya bilangan bulat 1..AUTOMATION_MAX_LINE_NUMBER; bool/desimal/teks lain DITOLAK;
    end < start ditolak. Tanpa args: start=1, end=None (perilaku v4.4)."""
    items = list(args)
    if not items:
        return (1, None), ""
    if len(items) > 2:
        return None, "read_file hanya menerima start_line dan end_line."
    numbers: list[int] = []
    for item in items:
        if isinstance(item, bool):
            return None, "Nomor baris harus bilangan bulat (bukan boolean)."
        if isinstance(item, int):
            value = item
        elif isinstance(item, str) and _LINE_NUMBER_RE.fullmatch(item.strip()):
            value = int(item.strip())
        else:
            return None, "Nomor baris harus bilangan bulat positif."
        if value < 1 or value > AUTOMATION_MAX_LINE_NUMBER:
            return None, "Nomor baris di luar batas yang diizinkan."
        numbers.append(value)
    start = numbers[0]
    end = numbers[1] if len(numbers) == 2 else None
    if end is not None and end < start:
        return None, "end_line tidak boleh lebih kecil dari start_line."
    return (start, end), ""


def format_line_range(start: int, end: Optional[int]) -> str:
    """Teks rentang untuk kartu/pesan: 'baris 120–180' / 'baris 100 sampai akhir'."""
    if end is None:
        return f"baris {start} sampai akhir"
    return f"baris {start}" if end == start else f"baris {start}–{end}"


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
    elif proposal.action_type == ACTION_READ_FILE and proposal.args:
        parsed, _ = parse_line_range(proposal.args)
        rng = f" ({format_line_range(*parsed)})" if parsed is not None else " (rentang baris tidak valid)"
        shown = proposal.target if len(proposal.target) <= max_chars - len(rng) else proposal.target[: max(0, max_chars - len(rng) - 1)] + "…"
        return shown + rng
    else:
        text = proposal.target
    return text if len(text) <= max_chars else text[:max_chars] + "…"