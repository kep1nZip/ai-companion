"""v4.2 — Parser proposal aksi (murni deterministik, tanpa Qt/LLM/I-O).

Kontrak: `[ACTION_PROPOSAL: {"action_type": "...", "target": "...", "args": [], "reason": "..."}]`
Tag SELALU dibuang dari teks yang tampil/diucapkan, valid ataupun tidak —
markup mentah tidak boleh bocor ke bubble, TTS, maupun Conversation."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Optional

from automation.action_types import ActionProposal
from config.constants import AUTOMATION_MAX_REASON_CHARS

MARKER = "[ACTION_PROPOSAL"  # bentuk kanonik (dokumentasi/prompt)

# Model kecil sering menulis variasi: `[ ACTION_PROPOSAL: {...} ]`, `[action_proposal:`,
# `[ACTION PROPOSAL:`. SEMUA dikenali (dibuang & di-parse) supaya markup tak bocor ke bubble/TTS.
_MARKER_RE = re.compile(r"\[\s*ACTION[\s_\-]*PROPOSAL\b", re.IGNORECASE)
_MARKER_OPEN_RE = re.compile(r"\[(\s*ACTION[\s_\-]*PROPOSAL)", re.IGNORECASE)
# v4.4.1 — "Catatan sistem" HANYA ditulis aplikasi (v4.3 _record_action_outcome), tak pernah
# oleh model. Model kecil meniru format itu dari riwayat dan MENGARANG hasil aksi (mis. isi
# .env palsu seolah berhasil dibaca). Teks dari "[Catatan sistem" sampai akhir balasan = palsu -> dibuang.
_FORGED_NOTE_RE = re.compile(r"\[\s*catatan\s+sistem\b", re.IGNORECASE)
_MARKER_PREFIX_MAX = 48  # batas teks yang ditahan filter stream untuk awalan marker


def cut_forged_note(text: str) -> str:
    """Buang catatan-sistem palsu buatan model (dari "[Catatan sistem" sampai akhir)."""
    m = _FORGED_NOTE_RE.search(text or "")
    return text[: m.start()].rstrip() if m else (text or "")


def _is_forged_prefix(s: str) -> bool:
    if not s.startswith("["):
        return False
    norm = re.sub(r"\s+", " ", s[1:].lstrip().lower())
    return len(norm) <= len("catatan sistem") and "catatan sistem".startswith(norm)


def _is_marker_prefix(s: str) -> bool:
    """True bila `s` bisa menjadi AWAL dari marker toleran (untuk filter stream)."""
    if not s.startswith("["):
        return False
    up = s[1:].lstrip().upper()
    n = min(len(up), 6)
    if up[:n] != "ACTION"[:n]:
        return False
    if len(up) <= 6:
        return True
    tail = up[6:].lstrip(" \t\r\n_-")
    n = min(len(tail), 8)
    return tail[:n] == "PROPOSAL"[:n]

_TYPE_KEYS = ("action_type", "type", "action")


@dataclass(frozen=True)
class ParsedReply:
    clean_text: str
    proposal: Optional[ActionProposal]
    markup_found: bool
    error: str = ""


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def _locate_block(text: str, start: int) -> tuple[int, Optional[dict], str]:
    """Dari `start` (posisi MARKER) kembalikan (end, payload|None, error).
    `end` = indeks tepat setelah blok. Blok rusak -> dibuang sampai akhir
    teks (lebih baik membuang daripada membocorkan markup mentah)."""
    m = _MARKER_RE.match(text, start)
    i = _skip_ws(text, m.end() if m else start + len(MARKER))
    if i < len(text) and text[i] == ":":
        i = _skip_ws(text, i + 1)
    if i >= len(text) or text[i] != "{":
        return len(text), None, "payload bukan objek JSON"
    try:
        payload, j = json.JSONDecoder().raw_decode(text, i)
    except ValueError:
        return len(text), None, "JSON tidak valid"
    j = _skip_ws(text, j)
    if j >= len(text) or text[j] != "]":
        return len(text), None, "penutup ']' tidak ditemukan"
    if not isinstance(payload, dict):
        return j + 1, None, "payload bukan objek JSON"
    return j + 1, payload, ""


def _build_proposal(payload: dict) -> tuple[Optional[ActionProposal], str]:
    action_type = ""
    for key in _TYPE_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            action_type = value.strip().lower()
            break
    if not action_type:
        return None, "action_type tidak ada"

    target = payload.get("target", "")
    if target is None:
        target = ""
    if not isinstance(target, str):
        return None, "target bukan teks"

    raw_args = payload.get("args", [])
    if raw_args is None:
        raw_args = []
    if not isinstance(raw_args, list) or not all(isinstance(a, (str, int, float)) and not isinstance(a, bool) for a in raw_args):
        return None, "args harus daftar teks"

    if action_type == "read_file" and ("start_line" in payload or "end_line" in payload):
        # v4.6: rentang baris sebagai key terpisah -> args posisi (start, end). Bool/non-int ditolak di sini.
        if raw_args:
            return None, "gunakan start_line/end_line ATAU args, bukan keduanya"
        extra = [payload.get("start_line"), payload.get("end_line")]
        if extra[0] is None and extra[1] is None:
            extra = []
        else:
            if any(isinstance(v, bool) or not isinstance(v, (int, str)) for v in extra if v is not None):
                return None, "start_line/end_line harus bilangan bulat"
            extra = [1 if extra[0] is None else extra[0], extra[1]]
            if extra[1] is None:
                extra = extra[:1]
        raw_args = extra

    reason = payload.get("reason", "")
    if not isinstance(reason, str):
        reason = ""
    reason = " ".join(reason.split())[:AUTOMATION_MAX_REASON_CHARS]

    return (
        ActionProposal(
            action_id=uuid.uuid4().hex[:12],  # SELALU dibuat di sini; id dari LLM tidak dipercaya
            action_type=action_type,
            target=target,
            args=tuple(str(a) for a in raw_args),
            reason=reason,
        ),
        "",
    )


def _join(before: str, after: str) -> str:
    before = before.rstrip()
    after = after.strip()
    if before and after:
        return f"{before}\n\n{after}"
    return before or after


def parse_reply(raw_text: str) -> ParsedReply:
    """Parse lengkap: teks bersih + (maks satu) proposal + status markup.
    Lebih dari satu blok proposal = ambigu -> tidak ada proposal."""
    text = cut_forged_note(raw_text or "")
    if not _MARKER_RE.search(text):
        return ParsedReply(text, None, False)

    proposals: list[ActionProposal] = []
    errors: list[str] = []
    clean = ""
    pos = 0
    while True:
        m = _MARKER_RE.search(text, pos)
        idx = m.start() if m else -1
        if idx < 0:
            clean = _join(clean, text[pos:]) if clean else text[pos:]
            break
        end, payload, error = _locate_block(text, idx)
        piece = text[pos:idx]
        clean = _join(clean, piece) if clean else piece
        if payload is None:
            errors.append(error)
        else:
            proposal, perr = _build_proposal(payload)
            if proposal is None:
                errors.append(perr)
            else:
                proposals.append(proposal)
        pos = end
        if pos >= len(text):
            break

    clean = clean.strip()
    if len(proposals) == 1 and not errors:
        return ParsedReply(clean, proposals[0], True)
    if len(proposals) + len(errors) > 1:
        return ParsedReply(clean, None, True, "lebih dari satu proposal dalam satu balasan")
    return ParsedReply(clean, None, True, errors[0] if errors else "proposal tidak valid")


def extract_action_proposal(raw_text: str) -> tuple[str, Optional[ActionProposal]]:
    """Antarmuka sesuai spec: (teks bersih untuk tampilan, proposal | None)."""
    parsed = parse_reply(raw_text)
    return parsed.clean_text, parsed.proposal


def neutralize_action_markup(text: str) -> str:
    """v4.4 — Lumpuhkan (BUKAN membuang) markup aksi di teks tak tepercaya (isi file,
    output perintah) yang akan masuk konteks LLM: `[ACTION_PROPOSAL` -> `(ACTION-PROPOSAL`.
    Isi lain tetap utuh (kode yang menyebut tag tetap terbaca), tetapi tak ada lagi
    marker `[` yang bisa dikenali parser; kata ACTION_PROPOSAL mentah ikut dinormalkan."""
    text = _MARKER_OPEN_RE.sub(lambda m: "(" + m.group(1), text or "")
    return re.sub(r"ACTION_PROPOSAL", "ACTION-PROPOSAL", text, flags=re.IGNORECASE)


def strip_action_markup(raw_text: str) -> str:
    """Hanya MEMBUANG markup (tanpa membentuk proposal). Dipakai alur
    autonomous: balasan inisiatif tak pernah di-parse jadi aksi."""
    text = cut_forged_note(raw_text or "")
    if not _MARKER_RE.search(text):
        return text
    clean = ""
    pos = 0
    while True:
        m = _MARKER_RE.search(text, pos)
        idx = m.start() if m else -1
        if idx < 0:
            clean = _join(clean, text[pos:]) if clean else text[pos:]
            break
        end, _payload, _err = _locate_block(text, idx)
        piece = text[pos:idx]
        clean = _join(clean, piece) if clean else piece
        pos = end
        if pos >= len(text):
            break
    return clean.strip()


class StreamMarkerFilter:
    """Penyaring potongan stream: teks yang sama dengan awal MARKER ditahan
    sementara, dan begitu MARKER terdeteksi seluruh sisanya disembunyikan —
    jadi bubble streaming tak pernah menampilkan `[ACTION_PROPOSAL...`.
    Teks final bubble tetap diganti teks bersih dari `parse_reply`."""

    def __init__(self) -> None:
        self._held = ""
        self._suppress = False

    @property
    def suppressing(self) -> bool:
        return self._suppress

    def feed(self, delta: str) -> str:
        if self._suppress or not delta:
            return ""
        buf = self._held + delta
        m = _MARKER_RE.search(buf)
        f = _FORGED_NOTE_RE.search(buf)
        if f and (m is None or f.start() < m.start()):
            m = f
        if m:
            self._suppress = True
            self._held = ""
            return buf[: m.start()]
        keep = 0
        for k in range(min(_MARKER_PREFIX_MAX, len(buf)), 0, -1):
            if buf[-k] == "[" and (_is_marker_prefix(buf[-k:]) or _is_forged_prefix(buf[-k:])):
                keep = k
                break
        self._held = buf[len(buf) - keep:] if keep else ""
        return buf[: len(buf) - keep]

    def flush(self) -> str:
        if self._suppress:
            return ""
        out, self._held = self._held, ""
        return out