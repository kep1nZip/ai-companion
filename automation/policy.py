"""v4.2 — AutomationPolicy: validasi deterministik (allowlist), tanpa LLM,
tanpa Qt, tanpa efek samping (hanya membaca filesystem untuk cek folder)."""
from __future__ import annotations

import ntpath
import os
import posixpath
import re
from pathlib import Path
from typing import Mapping, Optional, Sequence, Union
from urllib.parse import urlsplit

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
    ValidationResult,
    parse_line_range,
)
from config.constants import (
    AUTOMATION_ALLOWED_COMMANDS,
    AUTOMATION_BLOCKED_POSIX_PATHS,
    AUTOMATION_BINARY_EXTENSIONS,
    AUTOMATION_BLOCKED_SYSTEM_PATHS,
    AUTOMATION_DEFAULT_ALLOWED_APPS,
    AUTOMATION_FORBIDDEN_EXECUTABLES,
    AUTOMATION_MAX_CLIPBOARD_CHARS,
    AUTOMATION_MAX_URL_CHARS,
    AUTOMATION_SENSITIVE_DB_SUFFIXES,
    AUTOMATION_SENSITIVE_DIRNAMES,
    AUTOMATION_SENSITIVE_EXTENSIONS,
    AUTOMATION_SENSITIVE_FILENAMES,
    AUTOMATION_SENSITIVE_NAME_PREFIXES,
)
from config.logger import logger

# Karakter kontrol (selain tab/newline) tidak pernah valid di target.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Metakarakter shell yang menolak run_safe_command seketika.
_SHELL_META = frozenset(";|&`$<>\n\r(){}")
_DRIVE = re.compile(r"^[a-zA-Z]:")
_EXE_META = frozenset(";|&<>$`\"\n\r")
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def is_sensitive_name(name: str) -> bool:
    """v4.4 — Nama file/folder rahasia (.env*, *.db, token, kunci, credentials*, secret*, .git).
    Dinormalkan dulu: huruf kecil, spasi/titik di ujung dibuang (Windows mengabaikannya),
    dan nama berisi ':' (alternate data stream NTFS) ditolak."""
    n = name.strip().rstrip(". ").casefold()
    if not n or ":" in n:
        return bool(n)
    if n in AUTOMATION_SENSITIVE_DIRNAMES or n in AUTOMATION_SENSITIVE_FILENAMES:
        return True
    if n.startswith(AUTOMATION_SENSITIVE_NAME_PREFIXES):
        return True
    for ext in AUTOMATION_SENSITIVE_EXTENSIONS:
        if n.endswith(ext) or any(n.endswith(ext + suf) for suf in AUTOMATION_SENSITIVE_DB_SUFFIXES):
            return True
    return False


def is_binary_name(name: str) -> bool:
    n = name.strip().rstrip(". ").casefold()
    return n.endswith(AUTOMATION_BINARY_EXTENSIONS)


def parse_allowed_workspaces(raw: str, primary: Optional[Union[str, Path]] = None) -> tuple[Path, ...]:
    """Workspace baca-saja = root proyek Arona (utama) + entri valid dari `raw`
    (`;` atau `,`). Entri non-absolut/tak ada/bukan folder/folder sistem/akar drive
    dilewati dengan peringatan (tidak pernah crash)."""
    base = Path(primary if primary is not None else _PROJECT_ROOT).resolve()
    roots: list[Path] = [base]
    checker = AutomationPolicy()
    for entry in re.split(r"[;,]", raw or ""):
        entry = entry.strip().strip('"').strip("'").strip()
        if not entry:
            continue
        if not (ntpath.isabs(entry) or posixpath.isabs(entry)) or _CONTROL_CHARS.search(entry):
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (harus path absolut).", entry[:100])
            continue
        if entry.startswith("\\\\") or entry.startswith("//"):
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (path jaringan).", entry[:100])
            continue
        if checker._is_blocked(entry):
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (akar/folder sistem).", entry[:100])
            continue
        try:
            resolved = Path(entry).resolve()
        except (OSError, RuntimeError, ValueError):
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (path tidak valid).", entry[:100])
            continue
        if checker._is_blocked(str(resolved)):
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (akar/folder sistem).", entry[:100])
            continue
        if not resolved.is_dir():
            logger.warning("ARONA_ALLOWED_WORKSPACES: entri '{}' dilewati (folder tidak ada).", entry[:100])
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def _reject(reason: str) -> ValidationResult:
    return ValidationResult(False, reason)


def parse_allowed_apps(raw: str, base: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """Parse `kunci:executable,kunci:executable` (dari .env) dan gabungkan di
    atas `base`. Entri tak valid (tanpa ':', kunci berspasi, metakarakter,
    atau interpreter/shell terlarang) dilewati dengan peringatan."""
    apps: dict[str, str] = dict(base if base is not None else AUTOMATION_DEFAULT_ALLOWED_APPS)
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        if ":" not in entry:
            logger.warning("ARONA_ALLOWED_APPS: entri '{}' dilewati (format kunci:executable).", entry)
            continue
        key, exe = entry.split(":", 1)
        key = key.strip().casefold()
        exe = exe.strip().strip('"')
        if not key or not exe or any(c.isspace() for c in key):
            logger.warning("ARONA_ALLOWED_APPS: entri '{}' dilewati (kunci/executable tidak valid).", entry)
            continue
        if any(c in _EXE_META for c in exe) or _CONTROL_CHARS.search(exe):
            logger.warning("ARONA_ALLOWED_APPS: entri '{}' dilewati (karakter terlarang).", entry)
            continue
        stem = ntpath.basename(exe.replace("/", "\\")).casefold()
        for ext in (".exe", ".cmd", ".bat", ".com"):
            if stem.endswith(ext):
                stem = stem[: -len(ext)]
                break
        if stem in AUTOMATION_FORBIDDEN_EXECUTABLES or key in AUTOMATION_FORBIDDEN_EXECUTABLES:
            logger.warning("ARONA_ALLOWED_APPS: entri '{}' dilewati (shell/interpreter dilarang).", entry)
            continue
        apps[key] = exe
    return apps


class AutomationPolicy:
    def __init__(
        self,
        allowed_apps: Optional[Mapping[str, str]] = None,
        allowed_commands: Optional[tuple[tuple[str, ...], ...]] = None,
        blocked_paths: Optional[tuple[str, ...]] = None,
        blocked_posix_paths: Optional[tuple[str, ...]] = None,
        max_clipboard_chars: int = AUTOMATION_MAX_CLIPBOARD_CHARS,
        max_url_chars: int = AUTOMATION_MAX_URL_CHARS,
        enabled: bool = True,
        workspaces: Optional[Sequence[Union[str, Path]]] = None,
    ) -> None:
        base = allowed_apps if allowed_apps is not None else AUTOMATION_DEFAULT_ALLOWED_APPS
        self.allowed_apps: dict[str, str] = {k.casefold(): v for k, v in base.items()}
        self.allowed_commands: tuple[tuple[str, ...], ...] = tuple(
            tuple(c) for c in (allowed_commands if allowed_commands is not None else AUTOMATION_ALLOWED_COMMANDS)
        )
        self.blocked_paths = tuple(p.casefold() for p in (blocked_paths if blocked_paths is not None else AUTOMATION_BLOCKED_SYSTEM_PATHS))
        self.blocked_posix_paths = tuple(
            p.casefold() for p in (blocked_posix_paths if blocked_posix_paths is not None else AUTOMATION_BLOCKED_POSIX_PATHS)
        )
        self.max_clipboard_chars = max_clipboard_chars
        self.max_url_chars = max_url_chars
        self.enabled = enabled
        # v4.4: workspace[0] = utama (path relatif dihitung darinya); sisanya tambahan.
        roots = [Path(w).resolve() for w in (workspaces if workspaces else (_PROJECT_ROOT,))]
        self.workspaces: tuple[Path, ...] = tuple(dict.fromkeys(roots))

    @classmethod
    def from_settings(cls) -> "AutomationPolicy":
        """Policy dari konfigurasi runtime (.env: ARONA_ALLOWED_APPS)."""
        from config.settings import AUTOMATION_ALLOWED_APPS_RAW, AUTOMATION_ALLOWED_WORKSPACES_RAW, AUTOMATION_ENABLED

        return cls(
            allowed_apps=parse_allowed_apps(AUTOMATION_ALLOWED_APPS_RAW),
            enabled=AUTOMATION_ENABLED,
            workspaces=parse_allowed_workspaces(AUTOMATION_ALLOWED_WORKSPACES_RAW),
        )

    # ------------------------------------------------------------------
    def validate(self, proposal: ActionProposal) -> ValidationResult:
        if not self.enabled:
            return _reject("Otomasi desktop sedang dimatikan (ARONA_AUTOMATION_ENABLED=false).")
        handler = {
            ACTION_OPEN_URL: self._validate_url,
            ACTION_OPEN_FOLDER: self._validate_folder,
            ACTION_OPEN_APP: self._validate_app,
            ACTION_CLIPBOARD_READ: self._validate_clipboard_read,
            ACTION_CLIPBOARD_WRITE: self._validate_clipboard_write,
            ACTION_RUN_SAFE_COMMAND: self._validate_command,
            ACTION_READ_FILE: self._validate_read_file,
            ACTION_LIST_DIR: self._validate_list_dir,
        }.get(proposal.action_type)
        if handler is None:
            return _reject(f"Jenis aksi '{proposal.action_type[:40]}' tidak dikenal.")
        try:
            return handler(proposal)
        except Exception as e:  # noqa: BLE001 — validator tak boleh crash; gagal = tolak
            logger.warning("Automation policy error ({}): {}", proposal.action_type, e)
            return _reject("Aksi tidak bisa divalidasi dengan aman.")

    # ---------------- open_url ----------------
    def _validate_url(self, p: ActionProposal) -> ValidationResult:
        url = p.target.strip()
        if p.args:
            return _reject("open_url tidak menerima argumen.")
        if not url:
            return _reject("URL kosong.")
        if len(url) > self.max_url_chars:
            return _reject("URL terlalu panjang.")
        if re.search(r"\s", url) or "\\" in url or _CONTROL_CHARS.search(url):
            return _reject("URL mengandung spasi/backslash/karakter kontrol.")
        try:
            parts = urlsplit(url)
            _ = parts.port
        except ValueError:
            return _reject("URL tidak valid.")
        if parts.scheme.lower() not in ("http", "https"):
            return _reject("Hanya URL http:// atau https:// yang diizinkan.")
        if not parts.hostname:
            return _reject("URL tidak punya host.")
        if "@" in parts.netloc:
            return _reject("URL dengan user/password (userinfo) tidak diizinkan.")
        return ValidationResult(True, "", url, ())

    # ---------------- open_folder ----------------
    def _normalize_for_block(self, path_text: str) -> tuple[str, bool]:
        """(path ternormalisasi huruf kecil bergaya '/', apakah bergaya Windows)."""
        windows_style = bool(_DRIVE.match(path_text)) or "\\" in path_text
        s = path_text.replace("\\", "/")
        s = _DRIVE.sub("", s)
        s = posixpath.normpath(s) if s else "/"
        if not s.startswith("/"):
            s = "/" + s
        if s.startswith("//"):
            s = "/" + s.lstrip("/")
        return s.casefold(), windows_style

    def _is_blocked(self, path_text: str) -> bool:
        norm, windows_style = self._normalize_for_block(path_text)
        if norm == "/":
            return True  # akar drive / akar sistem
        roots = self.blocked_paths if windows_style else self.blocked_posix_paths
        for root in roots:
            if root == "/":
                continue
            if norm == root or norm.startswith(root + "/"):
                return True
        return False

    def _validate_folder(self, p: ActionProposal) -> ValidationResult:
        raw = p.target.strip().strip('"')
        if p.args:
            return _reject("open_folder tidak menerima argumen.")
        if not raw:
            return _reject("Path folder kosong.")
        if len(raw) > 1024 or _CONTROL_CHARS.search(raw) or "\n" in raw:
            return _reject("Path folder tidak valid.")
        if raw.startswith("\\\\") or raw.startswith("//"):
            return _reject("Path jaringan (UNC) tidak diizinkan.")
        if self._is_blocked(raw):
            return _reject("Folder sistem tidak diizinkan.")
        expanded = os.path.expanduser(raw)
        if not (ntpath.isabs(expanded) or posixpath.isabs(expanded)):
            return _reject("Path harus absolut.")
        resolved = Path(expanded).resolve()
        if self._is_blocked(str(resolved)):
            return _reject("Folder sistem tidak diizinkan.")
        if not resolved.is_dir():
            return _reject("Folder tidak ditemukan (atau targetnya bukan folder).")
        return ValidationResult(True, "", str(resolved), ())

    # ---------------- open_app ----------------
    def _validate_app(self, p: ActionProposal) -> ValidationResult:
        key = p.target.strip().casefold()
        if p.args:
            return _reject("Aplikasi hanya boleh dibuka tanpa argumen.")
        if not key:
            return _reject("Nama aplikasi kosong.")
        if key in self.allowed_apps:
            return ValidationResult(True, "", self.allowed_apps[key], ())
        for exe in self.allowed_apps.values():  # bentuk yang sudah dinormalisasi
            if key == exe.casefold():
                return ValidationResult(True, "", exe, ())
        return _reject(f"Aplikasi '{p.target.strip()[:60]}' tidak ada di allowlist.")

    # ---------------- run_safe_command ----------------
    def _validate_command(self, p: ActionProposal) -> ValidationResult:
        pieces = [p.target, *p.args]
        for piece in pieces:
            if any(c in _SHELL_META for c in piece) or _CONTROL_CHARS.search(piece):
                return _reject("Karakter shell (; | & ` $ < > dll.) tidak diizinkan.")
        if not p.args and " " in p.target.strip():
            pieces = p.target.split()
        argv = tuple(piece.strip() for piece in pieces if piece.strip())
        if not argv:
            return _reject("Perintah kosong.")
        folded = tuple(a.casefold() for a in argv)
        for allowed in self.allowed_commands:
            if tuple(a.casefold() for a in allowed) == folded:
                return ValidationResult(True, "", allowed[0], tuple(allowed[1:]))
        return _reject("Perintah tidak ada di allowlist baca-saja.")

    # ---------------- read_file / list_dir (v4.4, baca-saja) ----------------
    def _workspace_of(self, path: Path) -> Optional[Path]:
        for ws in self.workspaces:
            try:
                if path == ws or path.is_relative_to(ws):
                    return ws
            except ValueError:
                continue
        return None

    def _resolve_inspect_target(self, p: ActionProposal, kind: str) -> tuple[Optional[Path], str]:
        """Urutan (deterministik): bentuk teks -> path (relatif dihitung dari
        workspace utama) -> resolve() (menyelesaikan `..` & symlink) -> HARUS di
        dalam salah satu workspace -> nama sensitif (path asli DAN hasil resolve)
        -> jenis (file/folder) -> ekstensi biner. Hanya stat(); isi file TIDAK dibuka."""
        if p.args and kind != ACTION_READ_FILE:  # v4.6: read_file boleh start_line/end_line (divalidasi terpisah)
            return None, f"{kind} tidak menerima argumen."
        raw = p.target.strip().strip('"').strip("'").strip()
        if not raw:
            if kind == ACTION_LIST_DIR:
                raw = "."
            else:
                return None, "Path file kosong."
        if len(raw) > 1024 or _CONTROL_CHARS.search(raw):
            return None, "Path tidak valid."
        if raw.startswith("\\\\") or raw.startswith("//"):
            return None, "Path jaringan (UNC) tidak diizinkan."
        if (ntpath.isabs(raw) or posixpath.isabs(raw)) and self._is_blocked(raw):
            return None, "Path sistem tidak diizinkan."
        windows_abs = bool(_DRIVE.match(raw)) or raw.startswith("\\")
        if windows_abs and os.name != "nt":
            return None, "Path di luar workspace yang diizinkan."
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.workspaces[0] / candidate
        lexical = Path(os.path.abspath(candidate))
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError, ValueError):
            return None, "Path tidak bisa diselesaikan."
        ws = self._workspace_of(resolved)
        if ws is None:
            return None, "Path di luar workspace yang diizinkan."
        names = list(resolved.relative_to(ws).parts)
        lex_ws = self._workspace_of(lexical)
        if lex_ws is not None:
            names += list(lexical.relative_to(lex_ws).parts)
        if any(is_sensitive_name(n) for n in names):
            return None, "File/folder sensitif (rahasia, database, token, kunci, .git) tidak boleh dibaca."
        if kind == ACTION_READ_FILE:
            if not resolved.is_file():
                return None, "File tidak ditemukan (atau targetnya bukan file)."
            if is_binary_name(resolved.name) or is_binary_name(lexical.name):
                return None, "File biner tidak bisa dibaca sebagai teks."
        else:
            if not resolved.is_dir():
                return None, "Folder tidak ditemukan (atau targetnya bukan folder)."
        return resolved, ""

    def _validate_read_file(self, p: ActionProposal) -> ValidationResult:
        resolved, reason = self._resolve_inspect_target(p, ACTION_READ_FILE)
        if resolved is None:
            return _reject(reason)
        # v4.6: path SELALU divalidasi lebih dulu (workspace/sensitif/biner); lalu rentang baris. Gagal = tolak.
        parsed, why = parse_line_range(p.args)
        if parsed is None:
            return _reject(why)
        start, end = parsed
        norm = () if not p.args else ((str(start),) if end is None else (str(start), str(end)))
        return ValidationResult(True, "", str(resolved), norm)

    def _validate_list_dir(self, p: ActionProposal) -> ValidationResult:
        resolved, reason = self._resolve_inspect_target(p, ACTION_LIST_DIR)
        return _reject(reason) if resolved is None else ValidationResult(True, "", str(resolved), ())

    # ---------------- clipboard ----------------
    def _validate_clipboard_read(self, p: ActionProposal) -> ValidationResult:
        if p.args:
            return _reject("clipboard_read tidak menerima argumen.")
        return ValidationResult(True, "", "", ())

    def _validate_clipboard_write(self, p: ActionProposal) -> ValidationResult:
        text = p.target
        if p.args:
            return _reject("clipboard_write tidak menerima argumen (teks ada di target).")
        if not text:
            return _reject("Tidak ada teks untuk disalin.")
        if len(text) > self.max_clipboard_chars:
            return _reject(f"Teks terlalu panjang (> {self.max_clipboard_chars} karakter).")
        if "\x00" in text:
            return _reject("Teks mengandung karakter NUL.")
        return ValidationResult(True, "", text, ())