"""Smoke test GUI (offscreen): UI baru (ganti-ui) + tombol suara tetap utuh.

Membangun MainWindow SUNGGUHAN (Companion asli, provider/vision/hardware di-mock),
tanpa layar, mic, speaker, VTube Studio, atau network.
"""
import os
import sys
import tempfile
import types
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")

# Stub hardware HANYA bila library-nya tidak tersedia di mesin ini.
for _name in ("sounddevice", "faster_whisper"):
    try:
        __import__(_name)
    except (ImportError, OSError):
        sys.modules[_name] = types.ModuleType(_name)
if not hasattr(sys.modules["sounddevice"], "InputStream"):
    sd = sys.modules["sounddevice"]
    sd.play = lambda *a, **k: None; sd.wait = lambda: None; sd.stop = lambda: None; sd.InputStream = mock.MagicMock()
if not hasattr(sys.modules["faster_whisper"], "WhisperModel"):
    sys.modules["faster_whisper"].WhisperModel = mock.MagicMock()

from PySide6.QtWidgets import QApplication  # noqa: E402

results = []
def check(name, ok): results.append((name, bool(ok)))

app = QApplication.instance() or QApplication([])
from ui.theme import DARK_STYLESHEET  # noqa: E402
app.setStyleSheet(DARK_STYLESHEET)

import ui.window as W  # noqa: E402
from ai.companion import Companion  # noqa: E402
from developer.performance_debug import PerformanceTracker  # noqa: E402
from vision.vision import Vision  # noqa: E402

with mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
     mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
     mock.patch("ui.settings_service.SettingsService.save_speech_enabled", mock.MagicMock()):
    perf = PerformanceTracker()
    vision = Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60,
                    provider_name="local", model_name="m")
    comp = Companion(vision=vision, performance_tracker=perf, provider=mock.MagicMock(),
                     memory_provider=mock.MagicMock(), ai_model_name="mock", memory_model_name="mock")
    win = W.MainWindow(comp, vision, perf)
    win.resize(900, 600); win.show(); app.processEvents()

    pages = ["chat", "memory", "voice", "avatar", "settings", "vision", "routine"]
    check("7 halaman terdaftar", list(win._page_widgets) == pages)
    ok_nav = True
    for p in pages:
        win._on_navigate(p); app.processEvents()
        ok_nav &= win._pages.currentWidget() is win._page_widgets[p]
    check("navigasi ke semua halaman", ok_nav)
    check("tombol suara ada & bergaya mic", win._speech_button.objectName() == "micButton")
    start = win._voice_manager.speech_enabled
    win._handle_speech_toggle(); app.processEvents()
    check("klik 1 membalik state + ikon", win._voice_manager.speech_enabled is (not start) and win._speech_button.text() == ("🔇" if start else "🔊"))
    win._handle_speech_toggle(); app.processEvents()
    check("klik 2 mengembalikan", win._voice_manager.speech_enabled is start)
    win._set_mic_recording(True)
    check("mic recording memakai style recording", win._mic_button.objectName() == "micButtonRecording")
    win._set_mic_recording(False)
    check("mic kembali normal", win._mic_button.objectName() == "micButton")
    win._apply_avatar_status("Ready")
    check("status avatar berwarna (pill OK)", win._avatar_status_label.objectName() == "statusPillOk")
    # --- Timestamp di bawah bubble chat ---
    import re
    from datetime import datetime
    from PySide6.QtWidgets import QLabel
    win._on_navigate("chat"); app.processEvents()
    area = win._chat_area
    before = datetime.now().strftime("%H:%M")
    area.add_message("pesan teacher", is_user=True)
    after = datetime.now().strftime("%H:%M")
    area.add_message("balasan arona", is_user=False, timestamp=datetime(2026, 10, 16, 9, 5, 7))
    app.processEvents()
    times = [l for l in area.findChildren(QLabel) if l.objectName() == "bubbleTime"]
    check("tiap bubble punya label jam", len(times) >= 2)
    check("format jam HH:MM", all(re.fullmatch(r"\d{2}:\d{2}", l.text()) for l in times))
    user_time = next(l for l in times if l.parent().objectName() == "userBubble")
    check("default = waktu saat pesan ditambahkan", user_time.text() in (before, after))
    check("timestamp eksplisit dipakai (09:05) + tooltip tanggal", any(l.text() == "09:05" and l.toolTip() == "16/10/2026 09:05:07" for l in times))
    win.close()

failed = 0
for n, ok in results:
    print("✅" if ok else "❌", n); failed += (not ok)
print(f"Total: {len(results)} | Failed: {failed}")
raise SystemExit(1 if failed else 0)