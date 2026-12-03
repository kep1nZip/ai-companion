"""v4.2 — Grounding niat (deterministik, tanpa LLM/Qt/I-O).

Model kecil bisa mengeluarkan tag aksi di luar permintaan (mis. menyalin contoh
`notepad` saat Teacher hanya berterima kasih). Keamanan utama tetap policy +
konfirmasi GUI; modul ini menambah dua penjaga yang TIDAK bergantung pada
kepatuhan model:
  1. `looks_like_action_request` — aturan proposal hanya disuntik ke prompt (dan
     proposal hanya diterima) bila pesan Teacher SAAT INI terdengar seperti
     permintaan aksi.
  2. `request_grounds_action` — target proposal harus benar-benar disebut di pesan
     Teacher (aplikasi/URL/folder/perintah/clipboard). Gagal = tidak ada kartu."""
from __future__ import annotations

import ntpath
import re
from urllib.parse import urlsplit
from typing import Mapping

from automation.action_types import (
    ACTION_CLIPBOARD_READ,
    ACTION_CLIPBOARD_WRITE,
    ACTION_LIST_DIR,
    ACTION_OPEN_APP,
    ACTION_OPEN_FOLDER,
    ACTION_OPEN_URL,
    ACTION_READ_FILE,
    ACTION_RUN_SAFE_COMMAND,
    ActionProposal,
)

# Kata kerja permintaan (batas kata: "bukan" BUKAN cue "buka") + URL + kata clipboard.
_CUE_RE = re.compile(
    r"\b(?:buka(?:kan|in|k)?|bukak|jalan(?:kan|in)?|run|open|launch|start|mulai(?:kan)?|nyala(?:kan|in)?|"
    r"cek(?:in)?|periksa|check|lihat(?:in)?|tampil(?:kan)?|show|salin|copy|kopi(?:kan)?|"
    r"tempel(?:kan)?|paste|baca(?:kan)?|read|list|intip|tengok|inspect)\b|"
    r"\bisi\s+(?:file|folder|direktori|dir|berkas)\b|https?://|clipboard|papan\s*klip",
    re.IGNORECASE,
)

# Nama lain untuk aplikasi allowlist bawaan (bahasa sehari-hari Teacher).
_APP_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("calc", "calculator", "kalkulator", "kalku"),
    ("notepad", "note pad"),
    ("explorer", "file explorer"),
)

_CLIPBOARD_READ_TERMS = ("clipboard", "papan klip", "papanklip", "clip board")
_CLIPBOARD_WRITE_TERMS = _CLIPBOARD_READ_TERMS + ("salin", "copy", "kopi")


# Sasaran umum "folder proyek" untuk list_dir tanpa nama folder spesifik.
_WORKSPACE_ROOT_TERMS = ("proyek", "project", "workspace", "root", "folder ini", "direktori ini", "folder arona", "folder utama")


def _path_in_text(path: str, text: str) -> bool:
    """True bila `path` (atau nama berkasnya) disebut utuh di `text` (batas kata,
    garis miring seragam). 'ui' TIDAK cocok dengan 'build'; 'constants.py' cocok
    dengan 'baca config/constants.py'."""
    wanted = _path_norm(path)
    if wanted.startswith("./"):
        wanted = wanted[2:]
    if not wanted:
        return False
    haystack = text.replace("\\", "/")
    base = wanted.rsplit("/", 1)[-1]
    for needle in {wanted, base}:
        if needle and re.search(r"(?<![\w.\-/])" + re.escape(needle) + r"(?![\w\-])", haystack):
            return True
    return False


def looks_like_action_request(text: str) -> bool:
    return bool(_CUE_RE.search(text or ""))


def _path_norm(s: str) -> str:
    return s.strip().strip("\"'").casefold().replace("\\", "/").rstrip("/")


def _app_terms(target: str, allowed_apps: Mapping[str, str]) -> set[str]:
    key = target.strip().casefold()
    exe = allowed_apps.get(key, key)
    stem = ntpath.basename(exe.replace("/", "\\")).casefold()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if stem.endswith(ext):
            stem = stem[: -len(ext)]
            break
    terms = {key, stem}
    for group in _APP_ALIAS_GROUPS:
        if terms & set(group):
            terms.update(group)
    return {t for t in terms if t}


def request_grounds_action(proposal: ActionProposal, user_text: str, allowed_apps: Mapping[str, str]) -> bool:
    """True bila pesan Teacher menyebut sasaran aksi yang diajukan."""
    text = (user_text or "").casefold()
    if not text.strip():
        return False
    kind, target = proposal.action_type, proposal.target
    if kind == ACTION_OPEN_APP:
        return any(t in text for t in _app_terms(target, allowed_apps))
    if kind == ACTION_OPEN_URL:
        host = (urlsplit(target.strip()).hostname or "").casefold()
        return bool(host) and (host in text or target.strip().casefold().rstrip("/") in text)
    if kind == ACTION_OPEN_FOLDER:
        wanted = _path_norm(target)
        return bool(wanted) and wanted in text.replace("\\", "/")
    if kind == ACTION_RUN_SAFE_COMMAND:
        tokens = [t.strip("-").casefold() for t in (target.split() + list(proposal.args))]
        words = {t for t in tokens if t.isalpha() and len(t) >= 3}
        if "version" in words:
            words.add("versi")
        return any(w in text for w in words)
    if kind in (ACTION_READ_FILE, ACTION_LIST_DIR):
        if kind == ACTION_LIST_DIR and _path_norm(target) in ("", "."):
            return any(t in text for t in _WORKSPACE_ROOT_TERMS)
        return _path_in_text(target, text)
    if kind == ACTION_CLIPBOARD_READ:
        return any(t in text for t in _CLIPBOARD_READ_TERMS)
    if kind == ACTION_CLIPBOARD_WRITE:
        return any(t in text for t in _CLIPBOARD_WRITE_TERMS)
    return False