"""Tes deterministik & hermetik untuk NSFW 18+ Mode & Naughty Expression."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("GEMINI_API_KEY", "x")
for _mod in ("sounddevice", "faster_whisper"):
    try:
        __import__(_mod)
    except (ImportError, OSError):
        sys.modules[_mod] = mock.MagicMock()

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])

from ai import personality as P
from ai.companion import Companion
from ai.context_builder import ContextBuilder
from ai.conversation import Conversation
from ai.providers.base import LanguageModelProvider
from automation import ActionExecutor, AutomationPolicy
from avatar.expression import Expression, resolve_expression
from behavior.behavior_engine import BehaviorEngine
from behavior.behavior_state import DEFAULT_BEHAVIOR_STATE
from config import constants as K
from database.memory_manager import MemoryManager
from developer.performance_debug import PerformanceTracker
from ui.settings_service import SettingsService
import ui.window as W
from vision.vision import Vision

ROOT = Path(__file__).resolve().parent
results: list[tuple[str, bool]] = []


def check(name: str, ok: bool) -> None:
    results.append((name, bool(ok)))


class FakeProvider(LanguageModelProvider):
    def __init__(self, reply: str = "Halo Sensei sayang~"):
        self.reply = reply
        self.seen: list = []

    def generate(self, contents):
        self.seen.append(contents)
        return self.reply

    def stream(self, contents):
        self.seen.append(contents)
        yield self.reply


def make_companion(db_path: str, provider=None, playful: bool = False, nsfw: bool = False) -> Companion:
    c = Companion.__new__(Companion)
    c._conversation = Conversation()
    c._memory_manager = MemoryManager(db_path=db_path)
    c._recall_decision_history = []
    c._memory_decision_history = []
    c._MEMORY_HISTORY_LIMIT = 30
    c._context_builder = ContextBuilder()
    c._performance = None
    c._last_recall_scores = {}
    c._last_temporal_signals = None
    c._last_response_calibration = None
    c._last_conversation_feedback = None
    c._last_memory_context_text = ""
    c._gemini = provider or FakeProvider()
    c._ai_provider_name = "local"
    c._vision = None
    c._routine = None
    c._initiative = None
    c._memory_provider = None
    c._behavior_engine = BehaviorEngine(c._memory_manager)
    c._update_behavior = mock.Mock(return_value=DEFAULT_BEHAVIOR_STATE)
    c._schedule_memory_extraction = mock.Mock()
    c._automation_enabled = False
    c._automation_policy = AutomationPolicy(
        allowed_apps=dict(K.AUTOMATION_DEFAULT_ALLOWED_APPS), enabled=False, workspaces=(ROOT,)
    )
    c._automation_rules_cache = None
    c._issued_actions = {}
    c._turn_outcome = None
    c._last_action_status = ""
    c._automation_executor = ActionExecutor(c._automation_policy)
    c._playful_mode_enabled = playful
    c._nsfw_mode_enabled = nsfw
    return c


def all_texts(contents) -> list[str]:
    return [p.text or "" for m in contents for p in (m.parts or [])]


# T01: Default & .env parsing
check("T01 NSFW_MODE_ENABLED_DEFAULT is False", K.NSFW_MODE_ENABLED_DEFAULT is False)
clean = subprocess.run(
    [sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.NSFW_MODE_ENABLED)"],
    cwd=ROOT,
    env={k: v for k, v in os.environ.items() if k != "ARONA_NSFW_ENABLED"},
    capture_output=True,
    text=True,
).stdout.strip()
check("T01 tanpa env ARONA_NSFW_ENABLED -> False", clean == "False")

on_env = subprocess.run(
    [sys.executable, "-c", "import dotenv; dotenv.load_dotenv=lambda *a, **k: False; import config.settings as S; print(S.NSFW_MODE_ENABLED)"],
    cwd=ROOT,
    env={**os.environ, "ARONA_NSFW_ENABLED": "true"},
    capture_output=True,
    text=True,
).stdout.strip()
check("T01 ARONA_NSFW_ENABLED=true -> True", on_env == "True")

# T02: Template nsfw_rules.txt
nsfw_rules = P.load_nsfw_rules()
check("T02 load_nsfw_rules() terbaca & <= 1200 chars", nsfw_rules.startswith("[MODE NSFW 18+") and len(nsfw_rules) <= 1200)
check("T02 nsfw_rules.txt TIDAK masuk _FILES system prompt statis", "nsfw_rules.txt" not in P._FILES.values())

with tempfile.TemporaryDirectory() as tmp:
    TMP = Path(tmp)

    # T03: Prompt injection & override atas playful_rules ("tidak seksual")
    p_both = FakeProvider()
    c_both = make_companion(str(TMP / "a.db"), p_both, playful=True, nsfw=True)
    c_both.chat("Sini dekat aku Arona")
    sent_texts = all_texts(p_both.seen[-1])
    check("T03 NSFW ON + Playful ON: nsfw_rules disuntikkan", any("[MODE NSFW 18+" in t for t in sent_texts))
    check("T03 NSFW ON + Playful ON: playful_rules ('tidak seksual') TIDAK ikut disuntik", not any("[MODE JAHIL" in t for t in sent_texts))
    check("T03 Pesan Teacher tetap Content terakhir", sent_texts[-1] == "Sini dekat aku Arona")

    # T04: Isolasi autonomous
    c_both._conversation.add_user_message("halo")
    c_both._conversation.add_assistant_message("hai")
    auto_contents = c_both._build_autonomous_contents(DEFAULT_BEHAVIOR_STATE, None, None, None)
    check("T04 Autonomous TIDAK pernah memuat nsfw_rules", not any("[MODE NSFW 18+" in t for t in all_texts(auto_contents)))

    # T05: Ekspresi NAUGHTY pada isyarat rayuan dewasa 18+
    check(
        "T05 nsfw_enabled=False menolak isyarat dewasa menjadi naughty",
        resolve_expression("Sini peluk sayang 💋", None, None, None, nsfw_enabled=False) == Expression.NEUTRAL,
    )
    check(
        "T05 nsfw_enabled=True memetakan rayuan dewasa ke Expression.NAUGHTY",
        resolve_expression("Sini peluk sayang 💋", None, None, None, nsfw_enabled=True) == Expression.NAUGHTY,
    )

    # T06: GUI Settings live toggle
    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as wenv,          mock.patch.object(W, "AvatarWorker", mock.MagicMock()),          mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()),          mock.patch("ui.settings_service.NSFW_MODE_ENABLED", False):
        comp_gui = make_companion(str(TMP / "gui.db"))
        win = W.MainWindow(
            comp_gui,
            Vision(screen_capture=mock.MagicMock(), image_analyzer=mock.MagicMock(), default_ttl=60, provider_name="local", model_name="m"),
            PerformanceTracker(),
        )
        cb = win._settings_page._nsfw_mode_checkbox
        check("T06 [GUI] Checkbox NSFW 18+ tersedia & default OFF", cb.isChecked() is False)
        cb.setChecked(True)
        check(
            "T06 [GUI] Centang NSFW 18+ -> Companion live True & tulis ARONA_NSFW_ENABLED=true",
            comp_gui.is_nsfw_enabled() is True and any(c.args == ("ARONA_NSFW_ENABLED", "true") for c in wenv.call_args_list),
        )
        cb.setChecked(False)
        check("T06 [GUI] Lepas centang -> Companion live False", comp_gui.is_nsfw_enabled() is False)
        win._autonomous_timer.stop()
        win._avatar_window.shutdown()
        win.hide()

# T07: Dynamic System Prompt Override & Relationship=100 Boost
from ai.prompt_builder import build_system_prompt
from ai.providers.local_provider import LocalProvider
nsfw_sys = build_system_prompt(P.load_nsfw_prompts())
check("T07 Dynamic System Prompt Override & Relationship=100 Boost: menghapus 'only Teacher\'s assistant'", "only Teacher's assistant" not in nsfw_sys and "Adult 18+" in nsfw_sys)
lp = LocalProvider(system_prompt="BASE_SYS", model_name="qwen")
lp.set_nsfw_mode(True, nsfw_sys)
check("T07 LocalProvider hot-swaps system prompt saat NSFW ON", lp._system_prompt == nsfw_sys and lp._temperature >= 0.92)
lp.set_nsfw_mode(False)
check("T07 LocalProvider mengembalikan system prompt asli saat NSFW OFF", lp._system_prompt == "BASE_SYS")

with tempfile.TemporaryDirectory() as tmp2:
    p_boost = FakeProvider()
    c_boost = make_companion(str(Path(tmp2) / "boost.db"), p_boost, nsfw=True)
    c_boost.chat("Peluk aku sekarang")
    ephemeral_msg = all_texts(p_boost.seen[-1])[0]
    check("T07 Ephemeral Context memproyeksikan Trust/Affection 100 saat NSFW ON", "Trust: 100" in ephemeral_msg and "Affection: 100" in ephemeral_msg)

failed = 0
for name, ok in results:
    print("✅" if ok else "❌", name)
    if not ok:
        failed += 1
print(f"Total: {len(results)} | Passed: {len(results) - failed} | Failed: {failed}")
raise SystemExit(1 if failed else 0)
