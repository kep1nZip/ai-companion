from __future__ import annotations
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

_FILES = {
    "identity": "identity.txt",
    "personality": "personality.txt",
    "relationship": "relationship.txt",
    "behavior": "behavior.txt",
    "speaking_style": "speaking_style.txt",
    "halo": "halo.txt",
    "system_rules": "system_rules.txt",
}


# v4.2 — aturan proposal aksi desktop. SENGAJA TIDAK di `_FILES`/system prompt:
# system prompt dibuat sekali per provider dan dipakai juga oleh alur
# autonomous, sedangkan aturan ini hanya boleh ada di chat normal (disuntik
# per giliran oleh Companion, hanya saat ARONA_AUTOMATION_ENABLED=True).
AUTOMATION_RULES_FILE = "automation_rules.txt"

# v4.11 — arahan perkenalan (memori Sensei masih kosong). Sama seperti aturan aksi:
# SENGAJA bukan bagian system prompt (yang juga dipakai alur autonomous); disuntik per
# giliran chat normal oleh Companion saja, dan dimuat eksplisit (bukan scan folder).
ONBOARDING_RULES_FILE = "onboarding_rules.txt"

# v4.12 — overlay persona jahil (opt-in lewat Settings). Sama: SENGAJA bukan bagian `_FILES`,
# disuntik per giliran chat normal oleh Companion saja (tak pernah autonomous), dimuat eksplisit.
PLAYFUL_RULES_FILE = "playful_rules.txt"
NSFW_RULES_FILE = "nsfw_rules.txt"


class PromptLoadError(Exception):
    """Terjadi saat file prompt wajib gagal dimuat."""

def load_prompts() -> dict[str, str]:
    prompts: dict[str, str] = {}

    for key, filename in _FILES.items():
        path = PROMPTS_DIR / filename

        try:
            prompts[key] = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError as e:
            raise PromptLoadError(
                f"File prompt wajib tidak ditemukan: '{filename}'. "
                f"Pastikan file tersebut ada di folder '{PROMPTS_DIR}'."
            ) from e
        except OSError as e:
            raise PromptLoadError(
                f"Gagal membaca file prompt '{filename}': {e}"
            ) from e

    return prompts


def load_automation_rules() -> str:
    """Template aturan proposal aksi (kosong bila file tidak ada/tak terbaca —
    fitur otomasi lalu hanya tidak diminta dari model, tidak ada crash)."""
    try:
        return (PROMPTS_DIR / AUTOMATION_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_playful_rules() -> str:
    """v4.12 — overlay persona jahil. File hilang/kosong/tak terbaca -> "" (tanpa crash).
    Isinya bisa diedit Teacher sebagai teks biasa. Pola sama dengan load_onboarding_rules()."""
    try:
        return (PROMPTS_DIR / PLAYFUL_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_nsfw_rules() -> str:
    """v4.12+ — overlay persona dewasa NSFW 18+. File hilang/kosong -> "" (tanpa crash)."""
    try:
        return (PROMPTS_DIR / NSFW_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_onboarding_rules() -> str:
    """v4.11 — arahan mode perkenalan (kosong bila file tidak ada/tak terbaca: Arona
    hanya tidak mendapat arahan itu, tidak ada crash). Pola sama dengan load_automation_rules()."""
    try:
        return (PROMPTS_DIR / ONBOARDING_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""