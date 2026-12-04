"""v4.2 — ActionExecutor: satu-satunya tempat yang menyentuh OS.

Hanya dipanggil SETELAH konfirmasi eksplisit Teacher (lewat
Companion.execute_approved_action). Executor tetap memvalidasi ULANG lewat
AutomationPolicy sendiri (tidak mempercayai pemanggil). shell=False selalu;
tidak ada API untuk string shell. Semua batas OS bisa disuntik (mock) agar
tes tidak membuka aplikasi/browser/clipboard sungguhan."""
from __future__ import annotations

import codecs
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Callable, Optional, Sequence

from automation.action_types import (
    ACTION_CLIPBOARD_READ,
    ACTION_CLIPBOARD_WRITE,
    ACTION_LIST_DIR,
    ACTION_OPEN_APP,
    ACTION_OPEN_FOLDER,
    ACTION_OPEN_URL,
    ACTION_READ_FILE,
    ACTION_RUN_SAFE_COMMAND,
    ActionExecutionResult,
    ActionProposal,
    format_line_range,
    parse_line_range,
)
from automation.parser import neutralize_action_markup
from automation.policy import AutomationPolicy, is_sensitive_name
from config.constants import (
    AUTOMATION_COMMAND_TIMEOUT_SECONDS,
    AUTOMATION_LIST_DIR_MAX_ENTRIES,
    AUTOMATION_MAX_CLIPBOARD_CHARS,
    AUTOMATION_MAX_OUTPUT_CHARS,
    AUTOMATION_READ_FILE_MAX_BYTES,
    AUTOMATION_READ_FILE_MAX_CHARS,
    AUTOMATION_READ_SCAN_MAX_BYTES,
    AUTOMATION_READ_TRUNCATION_MARKER,
)
from config.logger import logger

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------- default OS backends (diganti mock di tes) ----------------
def _default_folder_opener(path: str) -> None:
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise RuntimeError("Membuka folder hanya didukung di Windows.")
    startfile(path)


def _default_app_launcher(argv: Sequence[str]) -> None:
    subprocess.Popen(  # noqa: S603 — argv list, shell=False, executable dari allowlist
        list(argv),
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def _windows_clipboard_set(text: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Clipboard hanya didukung di Windows.")
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k32.GlobalFree.argtypes = [ctypes.c_void_p]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.restype = ctypes.c_void_p
    u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]

    data = (text + "\0").encode("utf-16-le")
    handle = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise RuntimeError("Gagal mengalokasikan memori clipboard.")
    ptr = k32.GlobalLock(handle)
    if not ptr:
        k32.GlobalFree(handle)
        raise RuntimeError("Gagal mengunci memori clipboard.")
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(handle)
    if not u32.OpenClipboard(None):
        k32.GlobalFree(handle)
        raise RuntimeError("Clipboard sedang dipakai aplikasi lain.")
    try:
        u32.EmptyClipboard()
        if not u32.SetClipboardData(CF_UNICODETEXT, handle):
            k32.GlobalFree(handle)
            raise RuntimeError("Gagal menulis clipboard.")
    finally:
        u32.CloseClipboard()


def _windows_clipboard_get() -> str:
    if sys.platform != "win32":
        raise RuntimeError("Clipboard hanya didukung di Windows.")
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.restype = ctypes.c_void_p
    u32.GetClipboardData.argtypes = [wintypes.UINT]

    if not u32.OpenClipboard(None):
        raise RuntimeError("Clipboard sedang dipakai aplikasi lain.")
    try:
        handle = u32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = k32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


_NOTE_MARKER_RE = re.compile(r"\[\s*catatan\s+sistem", re.IGNORECASE)


def _bounded(text: str, limit: int, marker: str) -> tuple[str, bool]:
    """Potong ke `limit` karakter TERMASUK penanda (hasil akhir <= limit)."""
    if len(text) <= limit:
        return text, False
    return text[: max(0, limit - len(marker))].rstrip() + marker, True


def _clean_text(text: str) -> str:
    """Isi file/nama berkas = data tak tepercaya: buang karakter kontrol (selain tab/newline),
    rapikan baris kosong berlebih, lumpuhkan markup [ACTION_PROPOSAL...]."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_CHARS.sub("", text)
    text = neutralize_action_markup(text)
    # v4.6: "[Catatan sistem" di isi file = kemungkinan catatan palsu -> lumpuhkan (jadi "(Catatan sistem").
    text = _NOTE_MARKER_RE.sub("(Catatan sistem", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "\n… (dipotong)"


class ActionExecutor:
    def __init__(
        self,
        policy: Optional[AutomationPolicy] = None,
        *,
        url_opener: Optional[Callable[[str], object]] = None,
        folder_opener: Optional[Callable[[str], object]] = None,
        app_launcher: Optional[Callable[[Sequence[str]], object]] = None,
        command_runner: Optional[Callable[..., "subprocess.CompletedProcess"]] = None,
        clipboard_reader: Optional[Callable[[], str]] = None,
        clipboard_writer: Optional[Callable[[str], object]] = None,
        which: Optional[Callable[[str], Optional[str]]] = None,
        cwd: Optional[str] = None,
        timeout: float = AUTOMATION_COMMAND_TIMEOUT_SECONDS,
    ) -> None:
        self._policy = policy or AutomationPolicy()
        self._url_opener = url_opener or webbrowser.open
        self._folder_opener = folder_opener or _default_folder_opener
        self._app_launcher = app_launcher or _default_app_launcher
        self._command_runner = command_runner or subprocess.run
        self._clipboard_reader = clipboard_reader or _windows_clipboard_get
        self._clipboard_writer = clipboard_writer or _windows_clipboard_set
        self._which = which or shutil.which
        self._cwd = cwd or str(_PROJECT_ROOT)
        self._timeout = timeout

    # ------------------------------------------------------------------
    def execute(self, proposal: ActionProposal) -> ActionExecutionResult:
        validation = self._policy.validate(proposal)
        kind = proposal.action_type
        if not validation.allowed:
            logger.warning("Automation EXEC DIBLOKIR: type={} alasan={}", kind, validation.reason)
            return ActionExecutionResult(False, kind, f"Diblokir kebijakan keamanan: {validation.reason}")

        target, args = validation.normalized_target, validation.normalized_args
        logger.info(
            "Automation EXEC: id={} type={} target={!r} args={}",
            proposal.action_id, kind,
            (f"<{len(target)} karakter>" if kind == ACTION_CLIPBOARD_WRITE else target[:200]), args,
        )
        try:
            if kind == ACTION_OPEN_URL:
                return self._open_url(target)
            if kind == ACTION_OPEN_FOLDER:
                return self._open_folder(target)
            if kind == ACTION_OPEN_APP:
                return self._open_app(target)
            if kind == ACTION_RUN_SAFE_COMMAND:
                return self._run_command((target, *args))
            if kind == ACTION_CLIPBOARD_READ:
                return self._clipboard_read()
            if kind == ACTION_CLIPBOARD_WRITE:
                return self._clipboard_write(target)
            if kind == ACTION_READ_FILE:
                return self._read_file(target, args)
            if kind == ACTION_LIST_DIR:
                return self._list_dir(target)
            return ActionExecutionResult(False, kind, "Jenis aksi tidak didukung.")
        except Exception as e:  # noqa: BLE001 — kegagalan OS dilaporkan, bukan crash
            logger.warning("Automation EXEC gagal: type={} error={}", kind, e)
            return ActionExecutionResult(False, kind, f"Gagal menjalankan aksi: {e}")

    # ------------------------------------------------------------------
    def _open_url(self, url: str) -> ActionExecutionResult:
        ok = self._url_opener(url)
        if ok is False:
            return ActionExecutionResult(False, ACTION_OPEN_URL, "Browser tidak bisa dibuka.")
        return ActionExecutionResult(True, ACTION_OPEN_URL, f"URL dibuka di browser: {url}")

    def _open_folder(self, path: str) -> ActionExecutionResult:
        self._folder_opener(path)
        return ActionExecutionResult(True, ACTION_OPEN_FOLDER, f"Folder dibuka: {path}")

    def _open_app(self, exe: str) -> ActionExecutionResult:
        resolved = self._which(exe)
        if not resolved:
            return ActionExecutionResult(False, ACTION_OPEN_APP, f"Aplikasi '{exe}' tidak ditemukan di komputer ini.")
        self._app_launcher([resolved])
        return ActionExecutionResult(True, ACTION_OPEN_APP, f"Aplikasi dijalankan: {exe}")

    def _run_command(self, argv: tuple[str, ...]) -> ActionExecutionResult:
        resolved = self._which(argv[0])
        if not resolved:
            return ActionExecutionResult(False, ACTION_RUN_SAFE_COMMAND, f"Perintah '{argv[0]}' tidak ditemukan.")
        env = dict(os.environ)
        env.update({"GIT_PAGER": "cat", "PAGER": "cat", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
        full = [resolved, *argv[1:]]
        label = " ".join(argv)
        try:
            proc = self._command_runner(
                full,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout,
                cwd=self._cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            return ActionExecutionResult(False, ACTION_RUN_SAFE_COMMAND, f"`{label}` melebihi batas waktu {self._timeout:g} detik.")
        output = _clip(((proc.stdout or "") + (proc.stderr or "")), AUTOMATION_MAX_OUTPUT_CHARS)
        if proc.returncode == 0:
            return ActionExecutionResult(True, ACTION_RUN_SAFE_COMMAND, f"`{label}` selesai.", output)
        return ActionExecutionResult(False, ACTION_RUN_SAFE_COMMAND, f"`{label}` berakhir dengan kode {proc.returncode}.", output)

    def _clipboard_read(self) -> ActionExecutionResult:
        text = self._clipboard_reader() or ""
        shown = _clip(text, AUTOMATION_MAX_CLIPBOARD_CHARS)
        return ActionExecutionResult(True, ACTION_CLIPBOARD_READ, f"Clipboard dibaca ({len(text)} karakter).", shown)

    def _read_file(self, path: str, args: Sequence[str] = ()) -> ActionExecutionResult:
        """Baca-saja & terbatas: paling banyak MAX_BYTES dari disk, harus teks UTF-8
        (byte NUL/UTF-8 tak valid = biner = ditolak), hasil <= MAX_CHARS termasuk penanda.
        v4.6: `args` = () | (start,) | (start, end) (sudah dinormalisasi policy) -> baca rentang baris."""
        name = Path(path).name
        if args:
            parsed, why = parse_line_range(args)
            if parsed is None:  # tak mungkin lolos policy; jaga-jaga (fail closed)
                return ActionExecutionResult(False, ACTION_READ_FILE, f"Rentang baris tidak valid: {why}")
            return self._read_file_range(path, name, parsed[0], parsed[1])
        with open(path, "rb") as fh:
            chunk = fh.read(AUTOMATION_READ_FILE_MAX_BYTES + 1)
        byte_truncated = len(chunk) > AUTOMATION_READ_FILE_MAX_BYTES
        chunk = chunk[:AUTOMATION_READ_FILE_MAX_BYTES]
        if b"\x00" in chunk:
            return ActionExecutionResult(False, ACTION_READ_FILE, f"'{name}' berisi data biner, tidak dibaca.")
        try:
            text = codecs.getincrementaldecoder("utf-8-sig")(errors="strict").decode(chunk, final=not byte_truncated)
        except UnicodeDecodeError:
            return ActionExecutionResult(False, ACTION_READ_FILE, f"'{name}' bukan teks UTF-8, tidak dibaca.")
        cleaned = _clean_text(text).strip("\n")
        shown, cut = _bounded(cleaned, AUTOMATION_READ_FILE_MAX_CHARS, AUTOMATION_READ_TRUNCATION_MARKER)
        cut = cut or byte_truncated
        if byte_truncated and not shown.endswith(AUTOMATION_READ_TRUNCATION_MARKER):
            shown, _ = _bounded(shown + AUTOMATION_READ_TRUNCATION_MARKER, AUTOMATION_READ_FILE_MAX_CHARS, AUTOMATION_READ_TRUNCATION_MARKER)
        note = " (dipotong)" if cut else ""
        logger.info("Automation read_file: {} byte dibaca, {} karakter ditampilkan{}", len(chunk), len(shown), note)
        return ActionExecutionResult(True, ACTION_READ_FILE, f"File dibaca: {name}{note}.", shown)

    def _read_file_range(self, path: str, name: str, start: int, end: Optional[int]) -> ActionExecutionResult:
        """v4.6 — Baca baris start..end (1-indexed, inklusif). File dipindai per baris tanpa menyimpan
        baris sebelum `start`; pemindaian dibatasi AUTOMATION_READ_SCAN_MAX_BYTES, baris terpilih
        dibatasi MAX_BYTES, keluaran MAX_CHARS (termasuk header & penanda). NUL = biner = ditolak."""
        selected: list[bytes] = []
        picked = 0
        scanned = 0
        total = 0
        reached_eof = True
        byte_cut = False
        line_limit = AUTOMATION_READ_FILE_MAX_BYTES + 1
        with open(path, "rb") as fh:
            while True:
                raw = fh.readline(line_limit)  # readline(n) membatasi memori untuk baris sangat panjang
                if not raw:
                    break
                scanned += len(raw)
                if scanned > AUTOMATION_READ_SCAN_MAX_BYTES:
                    reached_eof = False
                    break
                if b"\x00" in raw:
                    return ActionExecutionResult(False, ACTION_READ_FILE, f"'{name}' berisi data biner, tidak dibaca.")
                total += 1
                over_long = len(raw) >= line_limit and not raw.endswith(b"\n")
                if over_long:
                    raw = raw[:AUTOMATION_READ_FILE_MAX_BYTES]
                if total >= start and (end is None or total <= end):
                    room = AUTOMATION_READ_FILE_MAX_BYTES - picked
                    if len(raw) > room:
                        raw = raw[:room]
                        byte_cut = True
                    if raw:
                        selected.append(raw)
                        picked += len(raw)
                    if byte_cut or over_long:
                        byte_cut = True
                        reached_eof = False
                        break
                if end is not None and total >= end:
                    reached_eof = False  # berhenti di end_line; total baris tak diketahui
                    break
                if over_long:
                    reached_eof = False
                    break
        if not selected:
            if reached_eof:
                msg = f"File '{name}' hanya memiliki {total} baris; {format_line_range(start, end)} melewati akhir file."
            else:
                limit_kb = AUTOMATION_READ_SCAN_MAX_BYTES // 1024
                msg = f"Baris {start} berada di luar batas baca ({limit_kb} KB pertama file '{name}')."
            logger.info("Automation read_file range: kosong ({} baris, eof={})", total, reached_eof)
            return ActionExecutionResult(True, ACTION_READ_FILE, msg, "")
        try:
            text = codecs.getincrementaldecoder("utf-8-sig")(errors="strict").decode(b"".join(selected), final=not byte_cut)
        except UnicodeDecodeError:
            return ActionExecutionResult(False, ACTION_READ_FILE, f"'{name}' bukan teks UTF-8, tidak dibaca.")
        last = start + len(selected) - 1
        known_total = f" dari {total}" if reached_eof else ""
        header = f"[{name}: baris {start}–{last}{known_total}]" if last != start else f"[{name}: baris {start}{known_total}]"
        cleaned = _clean_text(text).strip("\n")
        body, cut = _bounded(cleaned, max(0, AUTOMATION_READ_FILE_MAX_CHARS - len(header) - 1), AUTOMATION_READ_TRUNCATION_MARKER)
        if byte_cut and not body.endswith(AUTOMATION_READ_TRUNCATION_MARKER):
            body, _ = _bounded(body + AUTOMATION_READ_TRUNCATION_MARKER, max(0, AUTOMATION_READ_FILE_MAX_CHARS - len(header) - 1), AUTOMATION_READ_TRUNCATION_MARKER)
        cut = cut or byte_cut
        shown = f"{header}\n{body}"
        note = " (dipotong)" if cut else ""
        logger.info("Automation read_file range: {}–{}, {} byte dipilih, {} karakter ditampilkan{}", start, last, picked, len(shown), note)
        return ActionExecutionResult(True, ACTION_READ_FILE, f"File dibaca: {name} ({format_line_range(start, None if end is None else last)}){note}.", shown)

    def _list_dir(self, path: str) -> ActionExecutionResult:
        """Daftar entri non-tersembunyi, terurut (folder dulu), maks N entri. Entri
        tersembunyi (diawali '.'), sensitif, atau symlink keluar workspace tidak ditampilkan."""
        dirs: list[str] = []
        files: list[str] = []
        hidden = 0
        with os.scandir(path) as it:
            for entry in it:
                name = entry.name
                if name.startswith(".") or is_sensitive_name(name):
                    hidden += 1
                    continue
                try:
                    if entry.is_symlink() and self._policy._workspace_of(Path(entry.path).resolve()) is None:
                        hidden += 1
                        continue
                    (dirs if entry.is_dir() else files).append(_clean_text(name).replace("\n", " "))
                except OSError:
                    hidden += 1
        dirs.sort(key=str.casefold)
        files.sort(key=str.casefold)
        lines = [f"[DIR]  {n}" for n in dirs] + [f"[FILE] {n}" for n in files]
        total = len(lines)
        extra = max(0, total - AUTOMATION_LIST_DIR_MAX_ENTRIES)
        lines = lines[:AUTOMATION_LIST_DIR_MAX_ENTRIES]
        if extra:
            lines.append(f"... (+{extra} entri lain tidak ditampilkan)")
        if hidden:
            lines.append(f"({hidden} entri tersembunyi/sensitif tidak ditampilkan)")
        body = "\n".join(lines) if lines else "(folder kosong)"
        shown, cut = _bounded(body, AUTOMATION_READ_FILE_MAX_CHARS, AUTOMATION_READ_TRUNCATION_MARKER)
        logger.info("Automation list_dir: {} entri, {} tersembunyi", total, hidden)
        return ActionExecutionResult(True, ACTION_LIST_DIR, f"Isi folder: {Path(path).name or path} ({total} entri).", shown)

    def _clipboard_write(self, text: str) -> ActionExecutionResult:
        self._clipboard_writer(text)
        return ActionExecutionResult(True, ACTION_CLIPBOARD_WRITE, f"Teks disalin ke clipboard ({len(text)} karakter).")