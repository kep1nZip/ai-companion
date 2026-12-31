"""Diagnostik QThread (BUKAN bagian proyek, tidak mengubah apa pun). Jalankan dari folder proyek:

    python diag_qthread.py test_v4_7_avatar_panel.py

Mencetak: (1) setiap QThread yang di-start (kelas + asal), (2) saat pesan
'QThread: Destroyed while thread is still running' muncul -> stack Python penyebabnya
dan daftar thread yang masih jalan, (3) kode keluar proses.
"""
import faulthandler, os, runpy, sys, traceback, weakref
faulthandler.enable()
from PySide6 import QtCore

target = sys.argv[1] if len(sys.argv) > 1 else "test_v4_7_avatar_panel.py"
live = []
_orig_start = QtCore.QThread.start

def _start(self, *a, **k):
    where = "".join(traceback.format_stack(limit=5)[:-1])
    live.append((weakref.ref(self) if False else self, type(self).__name__, where))
    return _orig_start(self, *a, **k)

try:
    QtCore.QThread.start = _start
except Exception as e:  # noqa: BLE001
    print("[diag] tidak bisa memasang hook start():", e)

def _handler(mode, ctx, msg):
    print("[Qt]", msg, flush=True)
    if "Destroyed while thread" in msg:
        print("[diag] === STACK PYTHON saat pesan muncul ===", flush=True)
        traceback.print_stack(file=sys.stdout)
        for t, name, where in live:
            try:
                running = t.isRunning()
            except RuntimeError:
                running = "objek C++ sudah hilang"
            if running:
                print(f"[diag] THREAD MASIH JALAN: {name}\n{where}", flush=True)
        sys.stdout.flush()

QtCore.qInstallMessageHandler(_handler)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen") if False else None
sys.argv = [target]
code = 0
try:
    runpy.run_path(target, run_name="__main__")
except SystemExit as e:
    code = e.code or 0
print(f"[diag] test selesai, kode keluar = {code}", flush=True)
for t, name, where in live:
    try:
        if t.isRunning():
            print(f"[diag] di akhir masih jalan: {name}\n{where}", flush=True)
    except RuntimeError:
        pass
sys.exit(code)
