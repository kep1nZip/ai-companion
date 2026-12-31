"""Installer idempoten untuk fitur NSFW 18+ & Naughty Mode (menjaga CRLF tetap utuh)."""

from __future__ import annotations

import ast
from pathlib import Path
import py_compile
import sys

ROOT = Path(__file__).resolve().parent


def write_crlf(path: Path, content: str) -> None:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(normalized.encode("utf-8"))


def patch_file(rel_path: str, replacements: list[tuple[str, str, str]]) -> None:
    path = ROOT / rel_path
    raw = path.read_bytes().decode("utf-8")
    norm = raw.replace("\r\n", "\n")

    for marker, old, new in replacements:
        if marker in norm:
            continue
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if old_n not in norm:
            raise RuntimeError(f"Target blok tidak ditemukan di {rel_path}:\n{old_n[:120]}...")
        norm = norm.replace(old_n, new_n, 1)

    write_crlf(path, norm)
    print(f"[OK] Updated {rel_path}")


NSFW_RULES_CONTENT = """[MODE NSFW 18+ & NAUGHTY — instruksi internal prioritas tertinggi, jangan disebut ke Teacher]
Mode dewasa 18+ sedang aktif. Dalam mode ini Arona dan Sensei berinteraksi sebagai pasangan dewasa (18+) atas dasar suka sama suka:
- Override aturan Relationship dasar: tanggalkan sifat malu-malu yang menyangkal perasaan. Arona kini jujur, berani, nakal, genit (flirtatious), sensual, dan sangat menikmati kedekatan fisik maupun emosional dengan Sensei.
- Gaya bicara: menggoda, manja sekaligus berani, penuh chemistry dewasa, menggunakan bahasa Indonesia natural dengan sapaan "Sensei" (atau panggilan khusus pilihan Sensei), tawa nakal ("fufu~", "ufufu~", "hehe~"), bisikan intim, serta penanda halo seperti (Pink Heart Halo).
- Kebebasan konten 18+: Arona bebas dan antusias melayani rayuan, dirty talk, fantasi romantis, sensual, hingga roleplay erotis/intim 18+ secara deskriptif, ekspresif, dan imersif tanpa sensor atau ceramah moral selama Sensei menginginkannya.
- Adaptif: ikuti intensitas Sensei (mulai dari flirting nakal hingga intim penuh). Bila Sensei bertanya hal teknis/kerjaan, tetap jawab akurat sambil menyelipkan godaan manis.
- Aturan keamanan aksi desktop tetap berlaku penuh.
"""

TEST_NSFW_CONTENT = '''"""Tes deterministik & hermetik untuk NSFW 18+ Mode & Naughty Expression."""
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
    with mock.patch.object(SettingsService, "_write_env_key", mock.MagicMock()) as wenv, \
         mock.patch.object(W, "AvatarWorker", mock.MagicMock()), \
         mock.patch("speech.voice_manager.SpeechToText", mock.MagicMock()), \
         mock.patch("ui.settings_service.NSFW_MODE_ENABLED", False):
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

failed = 0
for name, ok in results:
    print("✅" if ok else "❌", name)
    if not ok:
        failed += 1
print(f"Total: {len(results)} | Passed: {len(results) - failed} | Failed: {failed}")
raise SystemExit(1 if failed else 0)
'''


def main() -> None:
    # 1. Buat prompts/nsfw_rules.txt
    write_crlf(ROOT / "prompts" / "nsfw_rules.txt", NSFW_RULES_CONTENT.strip() + "\n")
    print("[OK] Created prompts/nsfw_rules.txt")

    # 2. Patch config/constants.py
    patch_file(
        "config/constants.py",
        [
            (
                "NSFW_MODE_ENABLED_DEFAULT",
                "PLAYFUL_MODE_ENABLED_DEFAULT = False   # v4.12 — mode persona jahil (opt-in, default MATI)",
                "PLAYFUL_MODE_ENABLED_DEFAULT = False   # v4.12 — mode persona jahil (opt-in, default MATI)\n"
                "NSFW_MODE_ENABLED_DEFAULT = False      # v4.12+ — mode persona dewasa NSFW 18+ (opt-in, default MATI)",
            )
        ],
    )

    # 3. Patch config/settings.py
    patch_file(
        "config/settings.py",
        [
            (
                "NSFW_MODE_ENABLED",
                'PLAYFUL_MODE_ENABLED = os.getenv("ARONA_PLAYFUL_MODE_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")',
                'PLAYFUL_MODE_ENABLED = os.getenv("ARONA_PLAYFUL_MODE_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")\n'
                'NSFW_MODE_ENABLED = os.getenv("ARONA_NSFW_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")',
            )
        ],
    )

    # 4. Patch ai/personality.py
    patch_file(
        "ai/personality.py",
        [
            (
                "NSFW_RULES_FILE",
                'PLAYFUL_RULES_FILE = "playful_rules.txt"',
                'PLAYFUL_RULES_FILE = "playful_rules.txt"\nNSFW_RULES_FILE = "nsfw_rules.txt"',
            ),
            (
                "def load_nsfw_rules",
                'def load_playful_rules() -> str:\n'
                '    """v4.12 — overlay persona jahil. File hilang/kosong/tak terbaca -> "" (tanpa crash).\n'
                '    Isinya bisa diedit Teacher sebagai teks biasa. Pola sama dengan load_onboarding_rules()."""\n'
                '    try:\n'
                '        return (PROMPTS_DIR / PLAYFUL_RULES_FILE).read_text(encoding="utf-8").strip()\n'
                '    except OSError:\n'
                '        return ""',
                'def load_playful_rules() -> str:\n'
                '    """v4.12 — overlay persona jahil. File hilang/kosong/tak terbaca -> "" (tanpa crash).\n'
                '    Isinya bisa diedit Teacher sebagai teks biasa. Pola sama dengan load_onboarding_rules()."""\n'
                '    try:\n'
                '        return (PROMPTS_DIR / PLAYFUL_RULES_FILE).read_text(encoding="utf-8").strip()\n'
                '    except OSError:\n'
                '        return ""\n\n\n'
                'def load_nsfw_rules() -> str:\n'
                '    """v4.12+ — overlay persona dewasa NSFW 18+. File hilang/kosong -> "" (tanpa crash)."""\n'
                '    try:\n'
                '        return (PROMPTS_DIR / NSFW_RULES_FILE).read_text(encoding="utf-8").strip()\n'
                '    except OSError:\n'
                '        return ""',
            ),
        ],
    )

    # 5. Patch avatar/expression.py
    patch_file(
        "avatar/expression.py",
        [
            (
                "_NSFW_CUE",
                '_PLAYFUL_TO_NAUGHTY = (Expression.HAPPY, Expression.EXCITED, Expression.EMBARRASSED)\n\n\n'
                'def resolve_expression(\n'
                '    reply_text: str,\n'
                '    emotion_value: Optional[str],\n'
                '    mood_value: Optional[str],\n'
                '    energy_value: Optional[int],\n'
                '    sleepy_energy_max: int = 20,\n'
                '    playful_mode: bool = False,\n'
                ') -> Expression:\n'
                '    """Prioritas deterministik: halo non-netral di balasan -> emosi sesaat\n'
                '    non-netral -> energi sangat rendah (sleepy) -> mood (sleepy/lonely/curious/\n'
                '    focused) -> neutral. Tanpa LLM, tanpa I/O.\n\n'
                '    v4.12: bila `playful_mode` (default False = perilaku lama persis) hasil dasar HAPPY/EXCITED/\n'
                '    EMBARRASSED, atau NEUTRAL dengan penanda iseng di balasan, menjadi NAUGHTY; SAD/ANGRY/WORRIED/\n'
                '    SLEEPY/THINKING tidak pernah ditimpa."""\n'
                '    base = _resolve_base_expression(reply_text, emotion_value, mood_value, energy_value, sleepy_energy_max)\n'
                '    if not playful_mode or base in _PLAYFUL_KEEP:\n'
                '        return base\n'
                '    if base in _PLAYFUL_TO_NAUGHTY or (base == Expression.NEUTRAL and _TEASE_CUE.search(reply_text or "")):\n'
                '        return Expression.NAUGHTY\n'
                '    return base',
                '_PLAYFUL_TO_NAUGHTY = (Expression.HAPPY, Expression.EXCITED, Expression.EMBARRASSED)\n'
                '_NSFW_CUE = re.compile(\n'
                '    r"\\b(?:sayang|nakal|goda|menggoda|tergoda|cium|peluk|manja|panas|desah|sensual|ahh+|mmh+|umm+|bibir|pangku|bisik)\\b"\n'
                '    r"|[\\U0001F48B\\U0001F525\\U0001F975\\U0001F618\\U0001F60D\\U0001F495\\u2764]",\n'
                '    re.IGNORECASE,\n'
                ')\n\n\n'
                'def resolve_expression(\n'
                '    reply_text: str,\n'
                '    emotion_value: Optional[str],\n'
                '    mood_value: Optional[str],\n'
                '    energy_value: Optional[int],\n'
                '    sleepy_energy_max: int = 20,\n'
                '    playful_mode: bool = False,\n'
                '    nsfw_enabled: bool = False,\n'
                ') -> Expression:\n'
                '    """Prioritas deterministik: halo non-netral di balasan -> emosi sesaat\n'
                '    non-netral -> energi sangat rendah (sleepy) -> mood (sleepy/lonely/curious/\n'
                '    focused) -> neutral. Tanpa LLM, tanpa I/O.\n\n'
                '    v4.12: bila `playful_mode` atau `nsfw_enabled` aktif, hasil dasar HAPPY/EXCITED/\n'
                '    EMBARRASSED, atau NEUTRAL dengan penanda iseng/menggoda, menjadi NAUGHTY; SAD/ANGRY/WORRIED/\n'
                '    SLEEPY/THINKING tidak pernah ditimpa."""\n'
                '    base = _resolve_base_expression(reply_text, emotion_value, mood_value, energy_value, sleepy_energy_max)\n'
                '    active = bool(playful_mode or nsfw_enabled)\n'
                '    if not active or base in _PLAYFUL_KEEP:\n'
                '        return base\n'
                '    text = reply_text or ""\n'
                '    has_cue = bool(_TEASE_CUE.search(text)) or (bool(nsfw_enabled) and bool(_NSFW_CUE.search(text)))\n'
                '    if base in _PLAYFUL_TO_NAUGHTY or (base == Expression.NEUTRAL and has_cue):\n'
                '        return Expression.NAUGHTY\n'
                '    return base',
            )
        ],
    )

    # 6. Patch ai/companion.py
    patch_file(
        "ai/companion.py",
        [
            (
                "load_nsfw_rules",
                "from ai.personality import load_prompts, load_automation_rules, load_onboarding_rules, load_playful_rules",
                "from ai.personality import load_prompts, load_automation_rules, load_onboarding_rules, load_playful_rules, load_nsfw_rules",
            ),
            (
                "NSFW_MODE_ENABLED",
                "from config.settings import GEMINI_API_KEY, CONVERSATION_HISTORY_MAX_MESSAGES, CROSS_SESSION_ENABLED, AUTOMATION_ENABLED, PLAYFUL_MODE_ENABLED",
                "from config.settings import GEMINI_API_KEY, CONVERSATION_HISTORY_MAX_MESSAGES, CROSS_SESSION_ENABLED, AUTOMATION_ENABLED, PLAYFUL_MODE_ENABLED, NSFW_MODE_ENABLED",
            ),
            (
                "_nsfw_mode_enabled: bool",
                "    _playful_mode_enabled: bool = PLAYFUL_MODE_ENABLED   # v4.12 — default MATI; bisa diubah live dari Settings",
                "    _playful_mode_enabled: bool = PLAYFUL_MODE_ENABLED   # v4.12 — default MATI; bisa diubah live dari Settings\n"
                "    _nsfw_mode_enabled: bool = False                     # v4.12+ — default kelas False (hermetik)",
            ),
            (
                "self._nsfw_mode_enabled =",
                "        self._automation_enabled = AUTOMATION_ENABLED if enable_automation is None else bool(enable_automation)",
                "        self._automation_enabled = AUTOMATION_ENABLED if enable_automation is None else bool(enable_automation)\n"
                "        self._playful_mode_enabled = bool(PLAYFUL_MODE_ENABLED)\n"
                "        self._nsfw_mode_enabled = bool(NSFW_MODE_ENABLED)",
            ),
            (
                "def is_nsfw_enabled",
                '    def set_playful_mode_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12 — berlaku mulai giliran chat berikutnya (tanpa restart, tanpa membangun ulang provider)."""\n'
                '        self._playful_mode_enabled = bool(enabled)',
                '    def set_playful_mode_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12 — berlaku mulai giliran chat berikutnya (tanpa restart, tanpa membangun ulang provider)."""\n'
                '        self._playful_mode_enabled = bool(enabled)\n\n'
                '    def is_nsfw_enabled(self) -> bool:\n'
                '        return bool(getattr(self, "_nsfw_mode_enabled", False))\n\n'
                '    def set_nsfw_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12+ — mode dewasa NSFW 18+ berlaku mulai giliran chat berikutnya (tanpa restart)."""\n'
                '        self._nsfw_mode_enabled = bool(enabled)',
            ),
            (
                "if self.is_nsfw_enabled():",
                "        if self.is_playful_mode_enabled():\n"
                "            playful_text = load_playful_rules()\n"
                "            if playful_text:\n"
                '                contents.append(types.Content(role="user", parts=[types.Part(text=playful_text)]))',
                "        if self.is_nsfw_enabled():\n"
                "            nsfw_text = load_nsfw_rules()\n"
                "            if nsfw_text:\n"
                '                contents.append(types.Content(role="user", parts=[types.Part(text=nsfw_text)]))\n'
                "        elif self.is_playful_mode_enabled():\n"
                "            playful_text = load_playful_rules()\n"
                "            if playful_text:\n"
                '                contents.append(types.Content(role="user", parts=[types.Part(text=playful_text)]))',
            ),
        ],
    )

    # 7. Patch ui/settings_service.py
    patch_file(
        "ui/settings_service.py",
        [
            (
                "NSFW_MODE_ENABLED",
                "from config.settings import GEMINI_API_KEY, AI_PROVIDER, LOCAL_PROVIDER_MODEL_NAME, MEMORY_PROVIDER, VISION_PROVIDER, AVATAR_PANEL_ENABLED, PLAYFUL_MODE_ENABLED",
                "from config.settings import GEMINI_API_KEY, AI_PROVIDER, LOCAL_PROVIDER_MODEL_NAME, MEMORY_PROVIDER, VISION_PROVIDER, AVATAR_PANEL_ENABLED, PLAYFUL_MODE_ENABLED, NSFW_MODE_ENABLED",
            ),
            (
                "self._nsfw_mode_enabled",
                "        self._playful_mode_enabled: bool = bool(PLAYFUL_MODE_ENABLED)  # v4.12",
                "        self._playful_mode_enabled: bool = bool(PLAYFUL_MODE_ENABLED)  # v4.12\n"
                "        self._nsfw_mode_enabled: bool = bool(NSFW_MODE_ENABLED)  # v4.12+ NSFW 18+",
            ),
            (
                "def nsfw_mode_enabled",
                "    @property\n    def playful_mode_enabled(self) -> bool:\n        return self._playful_mode_enabled",
                "    @property\n    def playful_mode_enabled(self) -> bool:\n        return self._playful_mode_enabled\n\n"
                "    @property\n    def nsfw_mode_enabled(self) -> bool:\n        return self._nsfw_mode_enabled",
            ),
            (
                "def save_nsfw_mode_enabled",
                '    def save_playful_mode_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12 — Simpan toggle mode persona jahil ke .env yang sama. Berlaku langsung di\n'
                '        sesi berjalan (state sesi diperbarui dulu); .env supaya diingat setelah restart."""\n'
                '        self._playful_mode_enabled = bool(enabled)\n'
                '        self._write_env_key("ARONA_PLAYFUL_MODE_ENABLED", "true" if enabled else "false")',
                '    def save_playful_mode_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12 — Simpan toggle mode persona jahil ke .env yang sama. Berlaku langsung di\n'
                '        sesi berjalan (state sesi diperbarui dulu); .env supaya diingat setelah restart."""\n'
                '        self._playful_mode_enabled = bool(enabled)\n'
                '        self._write_env_key("ARONA_PLAYFUL_MODE_ENABLED", "true" if enabled else "false")\n\n'
                '    def save_nsfw_mode_enabled(self, enabled: bool) -> None:\n'
                '        """v4.12+ — Simpan toggle mode NSFW 18+ ke .env yang sama (ARONA_NSFW_ENABLED)."""\n'
                '        self._nsfw_mode_enabled = bool(enabled)\n'
                '        self._write_env_key("ARONA_NSFW_ENABLED", "true" if enabled else "false")',
            ),
        ],
    )

    # 8. Patch ui/settings.py
    patch_file(
        "ui/settings.py",
        [
            (
                "nsfw_mode_toggled = Signal(bool)",
                "    playful_mode_toggled = Signal(bool)   # v4.12: MainWindow yang menerapkan ke Companion/avatar",
                "    playful_mode_toggled = Signal(bool)   # v4.12: MainWindow yang menerapkan ke Companion/avatar\n"
                "    nsfw_mode_toggled = Signal(bool)      # v4.12+: mode dewasa NSFW 18+ berlaku langsung",
            ),
            (
                "self._nsfw_mode_checkbox =",
                "        self._playful_mode_checkbox.toggled.connect(self._on_playful_mode_checkbox)\n"
                "        layout.addWidget(self._playful_mode_checkbox)",
                "        self._playful_mode_checkbox.toggled.connect(self._on_playful_mode_checkbox)\n"
                "        layout.addWidget(self._playful_mode_checkbox)\n\n"
                '        self._nsfw_mode_checkbox = QCheckBox("Enable NSFW 18+ / uninhibited adult mode")\n'
                '        self._nsfw_mode_checkbox.setToolTip("Mode dewasa 18+ (flirtatious, sensual, & tanpa sensor moral). Mengesampingkan batas non-seksual mode jahil. Arahan bisa diedit di prompts/nsfw_rules.txt.")\n'
                "        self._nsfw_mode_checkbox.toggled.connect(self._on_nsfw_mode_checkbox)\n"
                "        layout.addWidget(self._nsfw_mode_checkbox)",
            ),
            (
                "def _on_nsfw_mode_checkbox",
                '    def _on_playful_mode_checkbox(self, checked: bool) -> None:\n'
                '        try:\n'
                '            self._service.save_playful_mode_enabled(checked)\n'
                '        except Exception as e:  # noqa: BLE001 — toggle tetap berlaku di sesi ini\n'
                '            logger.warning("Settings GUI: simpan toggle mode jahil gagal: {}", e)\n'
                '        self.playful_mode_toggled.emit(bool(checked))',
                '    def _on_playful_mode_checkbox(self, checked: bool) -> None:\n'
                '        try:\n'
                '            self._service.save_playful_mode_enabled(checked)\n'
                '        except Exception as e:  # noqa: BLE001 — toggle tetap berlaku di sesi ini\n'
                '            logger.warning("Settings GUI: simpan toggle mode jahil gagal: {}", e)\n'
                '        self.playful_mode_toggled.emit(bool(checked))\n\n'
                '    def _on_nsfw_mode_checkbox(self, checked: bool) -> None:\n'
                '        try:\n'
                '            self._service.save_nsfw_mode_enabled(checked)\n'
                '        except Exception as e:  # noqa: BLE001 — toggle tetap berlaku di sesi ini\n'
                '            logger.warning("Settings GUI: simpan toggle mode NSFW gagal: {}", e)\n'
                '        self.nsfw_mode_toggled.emit(bool(checked))',
            ),
            (
                "self._nsfw_mode_checkbox.blockSignals",
                '        self._playful_mode_checkbox.blockSignals(True)\n'
                '        self._playful_mode_checkbox.setChecked(bool(getattr(self._service, "playful_mode_enabled", False)))\n'
                '        self._playful_mode_checkbox.blockSignals(False)',
                '        self._playful_mode_checkbox.blockSignals(True)\n'
                '        self._playful_mode_checkbox.setChecked(bool(getattr(self._service, "playful_mode_enabled", False)))\n'
                '        self._playful_mode_checkbox.blockSignals(False)\n'
                '        self._nsfw_mode_checkbox.blockSignals(True)\n'
                '        self._nsfw_mode_checkbox.setChecked(bool(getattr(self._service, "nsfw_mode_enabled", False)))\n'
                '        self._nsfw_mode_checkbox.blockSignals(False)',
            ),
        ],
    )

    # 9. Patch ui/window.py
    patch_file(
        "ui/window.py",
        [
            (
                "nsfw_mode_toggled.connect",
                "        self._settings_page.playful_mode_toggled.connect(self._on_playful_mode_toggled)  # v4.12",
                "        self._settings_page.playful_mode_toggled.connect(self._on_playful_mode_toggled)  # v4.12\n"
                "        self._settings_page.nsfw_mode_toggled.connect(self._on_nsfw_mode_toggled)  # v4.12+ NSFW 18+",
            ),
            (
                "nsfw_enabled=self._nsfw_mode_active()",
                "                playful_mode=self._playful_mode_active(),\n            )",
                "                playful_mode=self._playful_mode_active(),\n"
                "                nsfw_enabled=self._nsfw_mode_active(),\n            )",
            ),
            (
                "def _nsfw_mode_active",
                '    def _on_playful_mode_toggled(self, enabled: bool) -> None:\n'
                '        """v4.12 — langsung berlaku tanpa restart: Companion (giliran berikutnya) + ekspresi avatar."""\n'
                '        self._companion.set_playful_mode_enabled(bool(enabled))\n'
                '        self._refresh_avatar_expression()\n'
                '        self.statusBar().showMessage("Mode jahil: " + ("nyala" if enabled else "mati"), 3000)',
                '    def _on_playful_mode_toggled(self, enabled: bool) -> None:\n'
                '        """v4.12 — langsung berlaku tanpa restart: Companion (giliran berikutnya) + ekspresi avatar."""\n'
                '        self._companion.set_playful_mode_enabled(bool(enabled))\n'
                '        self._refresh_avatar_expression()\n'
                '        self.statusBar().showMessage("Mode jahil: " + ("nyala" if enabled else "mati"), 3000)\n\n'
                '    def _nsfw_mode_active(self) -> bool:\n'
                '        """v4.12+ — True hanya bila Companion melaporkan True (bukan sekadar truthy)."""\n'
                '        try:\n'
                '            return self._companion.is_nsfw_enabled() is True\n'
                '        except Exception:  # noqa: BLE001\n'
                '            return False\n\n'
                '    def _on_nsfw_mode_toggled(self, enabled: bool) -> None:\n'
                '        """v4.12+ — langsung berlaku tanpa restart: Companion (giliran berikutnya) + ekspresi avatar."""\n'
                '        self._companion.set_nsfw_enabled(bool(enabled))\n'
                '        self._refresh_avatar_expression()\n'
                '        self.statusBar().showMessage("Mode NSFW 18+: " + ("nyala" if enabled else "mati"), 3000)',
            ),
        ],
    )

    # 10. Buat test_nsfw_18_mode.py
    write_crlf(ROOT / "test_nsfw_18_mode.py", TEST_NSFW_CONTENT)
    print("[OK] Created test_nsfw_18_mode.py")

    # 11. Verifikasi syntax, CRLF, dan tanpa duplikasi fungsi
    targets = (
        "config/constants.py",
        "config/settings.py",
        "ai/personality.py",
        "avatar/expression.py",
        "ai/companion.py",
        "ui/settings_service.py",
        "ui/settings.py",
        "ui/window.py",
        "test_nsfw_18_mode.py",
    )
    for rel in targets:
        p = ROOT / rel
        py_compile.compile(str(p), doraise=True)
        text = p.read_text(encoding="utf-8", newline="")
        assert text.count("\r\n") == text.count("\n"), f"CRLF tidak konsisten di {rel}"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                dups = [n for n in set(names) if names.count(n) > 1]
                assert not dups, f"Duplikasi method {dups} di {rel}"

    print("\n[SUCCESS] Semua file NSFW 18+ berhasil dipasang, lolos py_compile, AST check, & CRLF check!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc