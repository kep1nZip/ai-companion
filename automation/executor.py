"""v4.2 — ActionExecutor: satu-satunya tempat yang menyentuh OS.

Hanya dipanggil SETELAH konfirmasi eksplisit Teacher (lewat
Companion.execute_approved_action). Executor tetap memvalidasi ULANG lewat
AutomationPolicy sendiri (tidak mempercayai pemanggil). shell=False selalu;
tidak ada API untuk string shell. Semua batas OS bisa disuntik (mock) agar
tes tidak membuka aplikasi/browser/clipboard sungguhan."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Callable, Optional, Sequence

from automation.action_types import (
    ACTION_CLIPBOARD_READ,
    ACTION_CLIPBOARD_WRITE,
    ACTION_OPEN_APP,
    ACTION_OPEN_FOLDER,
    ACTION_OPEN_URL,
    ACTION_RUN_SAFE_COMMAND,
    ActionExecutionResult,
    ActionProposal,
)
from automation.policy import AutomationPolicy
from config.constants import (
    AUTOMATION_COMMAND_TIMEOUT_SECONDS,
    AUTOMATION_MAX_CLIPBOARD_CHARS,
    AUTOMATION_MAX_OUTPUT_CHARS,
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

    def _clipboard_write(self, text: str) -> ActionExecutionResult:
        self._clipboard_writer(text)
        return ActionExecutionResult(True, ACTION_CLIPBOARD_WRITE, f"Teks disalin ke clipboard ({len(text)} karakter).")
