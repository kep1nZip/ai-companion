from __future__ import annotations

import re
from enum import Enum
from typing import Optional


class Expression(Enum):
    NEUTRAL = "neutral"
    HAPPY = "happy"
    SAD = "sad"
    ANGRY = "angry"
    EMBARRASSED = "embarrassed"
    EXCITED = "excited"
    THINKING = "thinking"
    SLEEPY = "sleepy"
    WORRIED = "worried"
    NAUGHTY = "naughty"   # v4.12 — jahil/iseng (senyum usil); hanya dipilih saat playful_mode aktif


_HALO_PATTERN = re.compile(r"\(([^)]*halo[^)]*)\)", re.IGNORECASE)

_HALO_TO_EXPRESSION: dict[str, Expression] = {
    "blue halo": Expression.NEUTRAL,
    "pink heart halo": Expression.HAPPY,
    "green glowing halo": Expression.EXCITED,
    "light blue flake halo": Expression.EMBARRASSED,
    "dark blue dripping halo": Expression.SAD,
    "red irregular halo": Expression.ANGRY,
}


# v4.7 — penyelarasan Emotion/Mood -> Expression (murni, tanpa LLM). Kunci
# berupa nilai string enum supaya modul ini tidak perlu mengimpor behavior/.
_EMOTION_TO_EXPRESSION: dict[str, Expression] = {
    "neutral": Expression.NEUTRAL,
    "happy": Expression.HAPPY,
    "excited": Expression.EXCITED,
    "embarrassed": Expression.EMBARRASSED,
    "sad": Expression.SAD,
    "worried": Expression.WORRIED,
    "thinking": Expression.THINKING,
    "sleepy": Expression.SLEEPY,
    "surprised": Expression.EXCITED,   # v4.7: tak ada sprite 'surprised'
    "proud": Expression.HAPPY,         # v4.7: tak ada sprite 'proud'
}

# Mood jangka panjang -> ekspresi, HANYA dipakai saat emosi sesaat netral.
_MOOD_TO_EXPRESSION: dict[str, Expression] = {
    "sleepy": Expression.SLEEPY,
    "lonely": Expression.WORRIED,
    "curious": Expression.THINKING,
    "focused": Expression.THINKING,
}


def expression_from_emotion(emotion_value: Optional[str]) -> Expression:
    return _EMOTION_TO_EXPRESSION.get((emotion_value or "").strip().lower(), Expression.NEUTRAL)


def expression_from_mood(mood_value: Optional[str]) -> Expression:
    return _MOOD_TO_EXPRESSION.get((mood_value or "").strip().lower(), Expression.NEUTRAL)


# v4.12 — penanda iseng/teasing di balasan (tawa kecil / emoji senyum usil). Non-seksual.
_TEASE_CUE = re.compile(r"\b(?:he(?:he)+|hi(?:hi)+|fu(?:fu)+|ufufu+|ci+e{2,})\b|[\U0001F60F\U0001F61C\U0001F61D\U0001F63C]", re.IGNORECASE)
_PLAYFUL_KEEP = (Expression.SAD, Expression.ANGRY, Expression.WORRIED, Expression.SLEEPY, Expression.THINKING)
_PLAYFUL_TO_NAUGHTY = (Expression.HAPPY, Expression.EXCITED, Expression.EMBARRASSED)
_NSFW_CUE = re.compile(
    r"\b(?:sayang|nakal|goda|menggoda|tergoda|cium|peluk|manja|panas|desah|sensual|ahh+|mmh+|umm+|bibir|pangku|bisik)\b"
    r"|[\U0001F48B\U0001F525\U0001F975\U0001F618\U0001F60D\U0001F495\u2764]",
    re.IGNORECASE,
)


def resolve_expression(
    reply_text: str,
    emotion_value: Optional[str],
    mood_value: Optional[str],
    energy_value: Optional[int],
    sleepy_energy_max: int = 20,
    playful_mode: bool = False,
    nsfw_enabled: bool = False,
) -> Expression:
    """Prioritas deterministik: halo non-netral di balasan -> emosi sesaat
    non-netral -> energi sangat rendah (sleepy) -> mood (sleepy/lonely/curious/
    focused) -> neutral. Tanpa LLM, tanpa I/O.

    v4.12: bila `playful_mode` atau `nsfw_enabled` aktif, hasil dasar HAPPY/EXCITED/
    EMBARRASSED, atau NEUTRAL dengan penanda iseng/menggoda, menjadi NAUGHTY; SAD/ANGRY/WORRIED/
    SLEEPY/THINKING tidak pernah ditimpa."""
    base = _resolve_base_expression(reply_text, emotion_value, mood_value, energy_value, sleepy_energy_max)
    active = bool(playful_mode or nsfw_enabled)
    if not active or base in _PLAYFUL_KEEP:
        return base
    text = reply_text or ""
    has_cue = bool(_TEASE_CUE.search(text)) or (bool(nsfw_enabled) and bool(_NSFW_CUE.search(text)))
    if base in _PLAYFUL_TO_NAUGHTY or (base == Expression.NEUTRAL and has_cue):
        return Expression.NAUGHTY
    return base


def _resolve_base_expression(
    reply_text: str,
    emotion_value: Optional[str],
    mood_value: Optional[str],
    energy_value: Optional[int],
    sleepy_energy_max: int,
) -> Expression:
    halo = HaloMapper().match(reply_text or "")
    if halo is not None and halo != Expression.NEUTRAL:
        return halo
    emotion = expression_from_emotion(emotion_value)
    if emotion != Expression.NEUTRAL:
        return emotion
    if isinstance(energy_value, int) and not isinstance(energy_value, bool) and energy_value <= sleepy_energy_max:
        return Expression.SLEEPY
    return expression_from_mood(mood_value)


class HaloMapper:
    """Memetakan deskripsi halo di teks balasan Arona -> Logical Expression.
    Tidak tahu VTube Studio, tidak tahu parameter model apa pun."""

    def match(self, reply_text: str) -> Optional[Expression]:
        """Seperti map(), tetapi None bila tidak ada halo yang dikenal (bedakan
        '(Blue Halo)' eksplisit dari 'tak ada halo')."""
        found = _HALO_PATTERN.search(reply_text or "")
        if not found:
            return None
        return _HALO_TO_EXPRESSION.get(found.group(1).strip().lower())

    def map(self, reply_text: str) -> Expression:
        match = _HALO_PATTERN.search(reply_text)
        if not match:
            return Expression.NEUTRAL

        halo_text = match.group(1).strip().lower()
        return _HALO_TO_EXPRESSION.get(halo_text, Expression.NEUTRAL)