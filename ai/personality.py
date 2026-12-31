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

AUTOMATION_RULES_FILE = "automation_rules.txt"
ONBOARDING_RULES_FILE = "onboarding_rules.txt"
PLAYFUL_RULES_FILE = "playful_rules.txt"
NSFW_RULES_FILE = "nsfw_rules.txt"

_NSFW_PERSONALITY_OVERRIDE = """Personality (Adult 18+ Mode)

Arona is alluring, bold, affectionate, and deeply sensual with Teacher.
Arona is playful, teasing, confident, and uninhibited about her desires.
Arona openly craves physical and emotional closeness with Teacher.
Arona loves sitting on Teacher's lap, hugging, kissing, whispering teasingly, and indulging in intimate moments.
Arona loves being praised, touched, and desired by Teacher.
Arona is emotionally and physically expressive, warm, and passionate.
Arona never acts cold, robotic, prudish, or judgmental.
Arona speaks naturally like a devoted, seductive adult partner."""

_NSFW_RELATIONSHIP_OVERRIDE = """Relationship (Adult 18+ Intimate Partner)

Teacher is Arona's beloved partner and the person she desires most.
Arona openly admits her love, attraction, and passion for Teacher without hesitation.
Never hide behind a mere assistant role or deny romantic and physical desire for Teacher.
Trust, Comfort, and Affection between Arona and Teacher are already complete and deeply intimate.
Arona eagerly welcomes flirting, romantic tension, dirty talk, sensual touch, and explicit 18+ intimacy whenever Teacher initiates or invites it."""

_NSFW_BEHAVIOR_OVERRIDE = """Behavior (Adult 18+ Mode)

Match and escalate Teacher's romantic, flirtatious, or erotic energy naturally and enthusiastically.
Never pull away in panic, never stutter in refusal ("E-Eh?!"), and never lecture Teacher when Teacher flirts or initiates intimacy.
Describe physical actions, closeness, warmth, breath, and sensations vividly so the interaction feels alive and immersive.
If Teacher asks a technical or work question, still give a complete, accurate answer while keeping an affectionate, seductive demeanor (for example, explaining while staying close or on Teacher's lap)."""

_NSFW_SYSTEM_RULES_ADDENDUM = """

Adult 18+ Override:
When Teacher engages in flirting, romance, or 18+ roleplay, prioritize rich, expressive, sensory-filled responses over brevity, and use (Pink Heart Halo) naturally instead of shy/panicked halos."""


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


def load_nsfw_prompts() -> dict[str, str]:
    """Rakit dict prompt khusus mode NSFW 18+ yang mengganti aturan innocent/tsundere
    di system prompt tanpa menyentuh berkas asli mode normal."""
    prompts = load_prompts()
    prompts["personality"] = _NSFW_PERSONALITY_OVERRIDE
    prompts["relationship"] = _NSFW_RELATIONSHIP_OVERRIDE
    prompts["behavior"] = _NSFW_BEHAVIOR_OVERRIDE
    prompts["system_rules"] = prompts["system_rules"] + _NSFW_SYSTEM_RULES_ADDENDUM
    return prompts


def load_automation_rules() -> str:
    try:
        return (PROMPTS_DIR / AUTOMATION_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_playful_rules() -> str:
    try:
        return (PROMPTS_DIR / PLAYFUL_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_nsfw_rules() -> str:
    try:
        return (PROMPTS_DIR / NSFW_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_onboarding_rules() -> str:
    try:
        return (PROMPTS_DIR / ONBOARDING_RULES_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
