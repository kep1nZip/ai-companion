from __future__ import annotations

import json
import re
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Optional, TypeVar

from google.genai import types

from ai.providers.base import LanguageModelProvider
from ai.reference_signals import extract_keywords, filter_search_keywords
from config.logger import logger
from config.constants import (
    CROSS_SESSION_EPISODE_MAX_CHARS,
    CROSS_SESSION_MAX_TOPICS,
    CROSS_SESSION_PROMPT_MAX_MESSAGES,
    CROSS_SESSION_PROMPT_MESSAGE_MAX_CHARS,
)

T = TypeVar("T")

# Satu pesan = (role, teks); role "user" (Teacher) atau "model" (Arona),
# sama dengan `types.Content.role` di Conversation.
Message = tuple[str, str]


@dataclass(frozen=True)
class EpisodeContext:
    """v4.1 — bentuk episode yang diserahkan Companion ke ContextBuilder
    (hanya data tampilan; ContextBuilder tidak mengenal database)."""
    summary: str
    topics: tuple[str, ...]
    turn_count: int
    created_at: str  # ISO 8601 UTC

# Kata fungsi/sapaan umum yang bukan topik. Daftar kecil & statis; sengaja
# tidak berusaha menjadi stopword list lengkap.
_TOPIC_STOPWORDS = frozenset(
    "yang dengan untuk dari kita kamu bisa tidak akan juga saja aku dong nih sih deh lagi mau udah sudah "
    "tadi nanti terus tapi karena sama apa ini itu ada gimana bagaimana kalau jadi lanjut halo hai arona "
    "teacher sensei tolong coba ayo yuk banget sekali sedang lagi aja gak nggak enggak masih belum".split()
)


def _truncate(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def call_with_timeout(fn: Callable[[], T], timeout_seconds: float) -> T:
    """Jalankan `fn` di thread DAEMON dan tunggu paling lama `timeout_seconds`.
    Bila lewat batas -> TimeoutError SEGERA (thread dibiarkan berjalan di
    latar dan mati bersama proses; ia tidak menahan keluar aplikasi).
    Sengaja BUKAN ThreadPoolExecutor: thread executor di-join saat interpreter
    keluar sehingga justru bisa membuat penutupan aplikasi menggantung.
    Exception dari `fn` diteruskan apa adanya."""
    box: dict[str, object] = {}

    def _target() -> None:
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 — diteruskan ke pemanggil
            box["error"] = e

    thread = threading.Thread(target=_target, name="episode-summary", daemon=True)
    thread.start()
    thread.join(timeout_seconds)
    if thread.is_alive():
        raise TimeoutError(f"Ringkasan episode melewati batas {timeout_seconds:.1f} detik.")
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    return box["value"]  # type: ignore[return-value]


def build_fallback_episode(messages: list[Message]) -> tuple[str, list[str]]:
    """Ringkasan DETERMINISTIK tanpa LLM (dipakai saat server LLM offline/
    lambat/tak valid). Isi: jumlah pesan, topik (kata kunci paling sering
    dari pesan Teacher), serta fokus terakhir Teacher & Arona. Tidak pernah
    raise untuk input apa pun; hasilnya <= CROSS_SESSION_EPISODE_MAX_CHARS."""
    user_texts = [t for role, t in messages if role == "user" and (t or "").strip()]
    model_texts = [t for role, t in messages if role != "user" and (t or "").strip()]

    counts: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    for text in user_texts:
        for word in filter_search_keywords(extract_keywords(text, min_length=5)):
            if word in _TOPIC_STOPWORDS:
                continue
            counts[word] += 1
            first_seen.setdefault(word, len(first_seen))
    ranked = sorted(counts, key=lambda w: (-counts[w], first_seen[w]))
    topics = ranked[:CROSS_SESSION_MAX_TOPICS]

    parts = [f"Sesi {len(messages)} pesan (ringkasan otomatis)."]
    parts.append(f"Topik: {', '.join(topics)}." if topics else "Topik: tidak terdeteksi.")
    if user_texts:
        parts.append(f"Terakhir Teacher: \"{_truncate(user_texts[-1], 160)}\".")
    if model_texts:
        parts.append(f"Terakhir Arona: \"{_truncate(model_texts[-1], 160)}\".")
    return _truncate(" ".join(parts), CROSS_SESSION_EPISODE_MAX_CHARS), topics


def build_episode_prompt(messages: list[Message]) -> str:
    """Prompt ringkasan ringkas untuk provider memory. Provider memory
    dikonfigurasi dengan system prompt EKSTRAKSI FAKTA, jadi prompt ini
    secara eksplisit menyatakan tugasnya berbeda dan meminta SATU objek JSON.
    Hanya CROSS_SESSION_PROMPT_MAX_MESSAGES pesan terakhir yang dikirim
    (masing-masing dipotong) agar muat di konteks Local 8.192 token."""
    recent = messages[-CROSS_SESSION_PROMPT_MAX_MESSAGES:]
    lines = []
    for role, text in recent:
        label = "Teacher" if role == "user" else "Arona"
        lines.append(f"{label}: {_truncate(text, CROSS_SESSION_PROMPT_MESSAGE_MAX_CHARS)}")
    transcript = "\n".join(lines)
    return (
        "TUGAS BARU (ini BUKAN ekstraksi fakta; abaikan format ekstraksi fakta untuk permintaan ini).\n"
        "Ringkas percakapan di bawah menjadi catatan kontinuitas sesi agar Arona ingat kelanjutannya di sesi berikutnya.\n"
        "Balas HANYA dengan SATU objek JSON, tanpa teks lain:\n"
        '{"summary": "...", "topics": ["...", "..."]}\n'
        "- summary: maksimal 3 kalimat Bahasa Indonesia: topik/pekerjaan yang dibahas, hal yang belum selesai, rencana lanjutan.\n"
        "- topics: maksimal 5 frasa pendek.\n"
        "- Jangan menyalin percakapan dan jangan menambah hal yang tidak disebut.\n\n"
        f"Percakapan:\n{transcript}"
    )


def parse_episode_response(raw: str) -> Optional[tuple[str, list[str]]]:
    """Parse balasan LLM menjadi (summary, topics). Toleran terhadap pagar
    kode ``` dan teks di sekitar objek JSON. Return None bila tidak valid
    (bukan objek JSON, summary kosong/bukan string, atau berupa daftar fakta
    format ekstraksi) -> pemanggil memakai fallback deterministik."""
    if not raw or not raw.strip():
        return None
    text = re.sub(r"```(?:json)?", "", raw).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    summary = obj.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return None
    topics_raw = obj.get("topics", [])
    topics: list[str] = []
    if isinstance(topics_raw, list):
        for item in topics_raw:
            if isinstance(item, str) and item.strip():
                topics.append(_truncate(item, 40))
            if len(topics) >= CROSS_SESSION_MAX_TOPICS:
                break
    return _truncate(summary, CROSS_SESSION_EPISODE_MAX_CHARS), topics


def summarize_session(
    provider: Optional[LanguageModelProvider],
    messages: list[Message],
    timeout_seconds: float,
) -> tuple[str, list[str], str]:
    """Ringkas satu segmen sesi. Return (summary, topics, source) dengan
    source "llm" atau "fallback". TIDAK PERNAH raise dan TIDAK PERNAH menunggu
    lebih dari ~`timeout_seconds`: provider None, error provider (server
    offline = gagal sekejap), timeout, atau balasan yang bukan JSON ringkasan
    valid -> ringkasan deterministik `build_fallback_episode`.

    Catatan: pada timeout, permintaan LLM yang sudah berangkat dibiarkan
    selesai di thread daemon (tidak bisa dibatalkan dari sini); ia tidak
    menahan penutupan aplikasi."""
    if provider is not None:
        try:
            prompt = build_episode_prompt(messages)
            raw = call_with_timeout(
                lambda: provider.generate([types.Content(role="user", parts=[types.Part(text=prompt)])]),
                timeout_seconds,
            )
            parsed = parse_episode_response(raw)
            if parsed is not None:
                return parsed[0], parsed[1], "llm"
            logger.warning("Ringkasan episode dari LLM tidak valid, memakai fallback deterministik.")
        except TimeoutError as e:
            logger.warning("Ringkasan episode timeout, memakai fallback deterministik: {}", e)
        except Exception as e:  # noqa: BLE001 — apa pun kegagalan provider -> fallback
            logger.warning("Ringkasan episode via LLM gagal ({}), memakai fallback deterministik.", e)
    summary, topics = build_fallback_episode(messages)
    return summary, topics, "fallback"