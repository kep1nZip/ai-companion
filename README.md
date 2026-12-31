# 🌸 Arona AI Companion

> A modular desktop AI Companion powered by Google Gemini or a local LM Studio model, featuring streaming chat, memory, emotions, voice, vision, safe desktop automation, and Live2D avatar integration.
>
> **Current version: v4.12.0**

![Python](https://img.shields.io/badge/Python-3.13-blue)
![Gemini](https://img.shields.io/badge/Google-Gemini%202.5-orange)
![PySide6](https://img.shields.io/badge/GUI-PySide6-green)
![Status](https://img.shields.io/badge/Status-Active-success)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

---

## ✨ Overview

**Arona AI Companion** is a personal desktop AI assistant inspired by *Blue Archive's Arona*.

Unlike a traditional chatbot, Arona is designed as a long-term AI companion capable of:

- 💬 Natural conversation
- 🧠 Persistent memory
- ❤️ Dynamic emotions
- 🤝 Relationship growth
- 🎙️ Voice interaction
- 👀 Vision understanding
- 🎭 Live2D / VTube Studio integration
- 🖼️ Built-in 2D PNG avatar in its own floating window (v4.7 panel → v4.8 separate window: frameless, transparent, always on top, draggable; v4.9 resizable with a locked aspect ratio and remembers its position and size; hides itself when no sprites exist)
- ⚡ Real-time streaming replies (text and voice)
- 🧭 Safe, confirmation-gated desktop actions (open app/URL/folder, read-only file inspection)

The project focuses on **AI Software Engineering**, emphasizing modular architecture, maintainability, and extensibility rather than simply wrapping an LLM API.

---

# 🎯 Goals

This project aims to explore how to build a modern AI Companion using:

- Large Language Models
- Runtime Context Injection
- Behavioral AI
- Memory Systems
- Voice Interfaces
- Computer Vision
- Avatar Animation

while maintaining clean software architecture.

---

# 🏗 Architecture

```
Teacher (text / microphone)
        │
        ▼
 Companion  ── chat_stream() ──►  Provider (Gemini | Local LM Studio)
   │  │  │
   │  │  └── Automation (parser → policy → ActionConfirmCard → executor)
   │  └───── Behavior Engine · Vision · Memory · Session Episodes
   ▼
Context Builder
   │
   ├── ChatWorker / VoiceStreamWorker ──► progressive chat bubble
   ├── Voice Manager ──► single-pass TTS ──► Audio
   └── Avatar Manager ──► VTube Studio (expression once per reply, lip-sync)
```

The Companion acts as the single application orchestrator. Streaming voice turns and typed turns share the same `chat_stream()` pipeline.

Each subsystem is independent and follows the Single Responsibility Principle.

---

# 🚀 Features

## Core

- Google Gemini or local LM Studio (OpenAI-compatible) providers
- Real-time streaming via `Companion.chat_stream()` (idle-timeout for slow local models)
- Modular Prompt System
- Conversation Manager
- Context Builder
- Logging
- Error Handling

---

## Memory

- SQLite Memory
- Persistent Conversations
- Long-term User Information
- Cross-session continuity: short session summaries stored in the `session_episodes` table

---

## Behavior Engine

- Emotion System
- Relationship System
- Mood
- Energy
- Curiosity
- Initiative

Behavior dynamically affects responses through **Ephemeral Context Injection**.

---

## Voice

- Speech-to-Text (Whisper)
- Gemini Native TTS (spoken once on the finished, clean reply; speaker toggle 🔊/🔇)
- Voice Manager + `VoiceStreamWorker`: voice input streams into the chat bubble like typed chat
- Audio Playback

---

## Avatar

- VTube Studio Integration (works with default built-in models; no custom rig required)
- Lip Sync (mouth returns to 0.0 when speech ends or is muted)
- Halo System
- Facial Expressions (once per finished reply, de-duplicated, silent fallback when a hotkey is missing or VTube Studio is offline)
- Idle Animation
- **Built-in PNG avatar (v4.7, separate window since v4.8)** — a frameless, transparent, always-on-top window (drag with the left button, right-click to hide) that shows your own transparent PNG sprites from `assets/avatar/` (`<expression>_closed.png` / `<expression>_open.png`; expressions: neutral, happy, sad, angry, embarrassed, excited, thinking, sleepy, worried, naughty (v4.12, playful mode only)). Missing/corrupt sprites fall back to `neutral_*`; with no valid sprite the panel stays hidden. The mouth follows the lip-sync amplitude; the Settings toggle (`ARONA_AVATAR_PANEL_ENABLED`) applies immediately. Works alongside VTube Studio (unchanged).
  **Size slider (v4.10):** Settings → Avatar → *Avatar size* (50–200 %) resizes Arona and follows the wheel / corner / right-click changes. **Delete all memories… (v4.10):** Settings → Memory; you must type `HAPUS`; a timestamped copy of the database is saved to `database/backups/memory_backup_<time>.db` before everything (long-term memories and session summaries) is erased. To undo, close the app and copy that file back over `database/memory.db`.

  **Resize & remember (v4.9):** scroll the mouse wheel over Arona, drag the bottom-right corner (a subtle grip appears only while the mouse hovers over her), or right-click for `Kecil (75%)` / `Normal (100%)` / `Besar (135%)` / `Reset posisi & ukuran`. The `300:440` aspect ratio is always locked (scale 0.50–2.00, i.e. 150×220 up to 600×880). The last position and scale are saved to `.env` (`ARONA_AVATAR_WINDOW_X`, `ARONA_AVATAR_WINDOW_Y`, `ARONA_AVATAR_WINDOW_SCALE`) a moment after you stop dragging/resizing and when the app closes; on the next start the saved position is clamped onto the monitors that are currently connected, so Arona never ends up off-screen.

---

## Desktop Automation (safe, read-only inspection)

Arona may *propose* one action per reply; nothing runs until Teacher presses **Jalankan** on the `ActionConfirmCard`.

- Actions: `open_app` (allowlist), `open_url`, `open_folder`, `clipboard_read`, `clipboard_write`, `run_safe_command` (fixed read-only commands), `read_file`, `list_dir`
- `read_file` accepts an optional line range (`start_line` / `end_line`, 1-indexed, inclusive), e.g. *"Baca file ai/companion.py baris 1 sampai 40"*
- Hard limits: workspace containment, sensitive files (`.env`, databases, tokens, `.git`) and binary files are refused, output is capped at 2400 characters
- Implemented in the `automation/` package (no Qt, no LLM)

---

## Vision

(Currently in development)

- Screen Capture
- Gemini Vision
- Runtime Vision Context

---

# 📁 Project Structure

```
ai/           orchestrator (companion.py), context/prompt builders, providers/
automation/   safe desktop actions: parser, policy, intent, executor
avatar/       VTube Studio client, lip-sync, expressions, sprite_resolver (PNG), idle animation
behavior/     emotion, mood, relationship, internal state
config/       constants.py, settings.py (.env), logger
database/     SQLite memory
docs/         design specs and changelogs
prompts/      prompt files (incl. automation_rules.txt)
speech/       STT, TTS, recorder, player, voice manager
ui/           PySide6 GUI and worker threads
vision/       screen capture and analysis
```

Each module is isolated and independently testable.

---

# 🛠 Tech Stack

| Category | Technology |
|-----------|------------|
| Language | Python 3.13 |
| AI | Google Gemini or local LM Studio (e.g. Qwen3-VL-8B) |
| Vision | Gemini Vision |
| TTS | Gemini Native TTS |
| STT | Whisper |
| GUI | PySide6 |
| Database | SQLite |
| Avatar | VTube Studio |
| Logging | Loguru |

---

# 📌 Current Roadmap

## ✅ Phase 1 — Foundation

- Chat
- GUI
- Memory
- Voice
- Avatar

---

## ✅ Phase 2 — Behavior

- Emotion
- Relationship
- Internal State
- Behavior Integration

---

## ✅ Phase 3 — Intelligence

- Vision System
- Routine System
- Autonomous Behaviors
- Context quality series (v3.x)

---

## ✅ Phase 4 — Streaming & Safe Automation (v4.x)

- v4.0 streaming · v4.1 cross-session continuity · v4.2 safe desktop automation
- v4.3 action feedback · v4.4 read-only workspace inspection · v4.5 voice streaming & Live2D sync
- v4.6 `read_file` line ranges + documentation sync
- v4.7 built-in 2D PNG avatar panel (`assets/avatar/<expression>_closed.png` / `_open.png`) + expression alignment
- v4.8 the avatar moves to a separate always-on-top window (`ui/avatar_window.py`)
- v4.9 resizable (wheel / corner grip / right-click presets, aspect locked) and persistent (position + scale in `.env`, screen-safe) avatar window
- v4.12 optional **playful persona mode** (Settings → *Enable playful / mischievous persona mode*, default OFF, applies live, saved as `ARONA_PLAYFUL_MODE_ENABLED`): Arona becomes cheeky and teasing in a sweet, cheerful way (pretend sulking, "hehe/fufu"). It is strictly **non-sexual**: the instructions live in `prompts/playful_rules.txt` (editable, ≤ 1200 chars) and are injected only into normal chat, never into autonomous messages; the safety pipeline for actions is unchanged. A new `naughty` avatar expression (`naughty_closed.png` / `naughty_open.png`, optional; falls back to `neutral_*`) is shown only while the mode is on.
- v4.11 first-run / post-wipe **curiosity onboarding**: while Arona knows nothing about you yet (no stored facts; internal `__ARONA_*` state rows don't count) she greets warmly and asks at most 1-2 light get-to-know-you questions per turn (what to call you, age, interests), her baseline mood is `curious` (avatar `thinking`), and it stops by itself as soon as the first fact is saved. After *Delete all memories…* the chat history and bubbles are cleared too, so she starts fresh. No startup LLM call, no new tables; never used in autonomous messages.
- v4.10 avatar size slider in Settings (two-way with wheel / corner / presets) and a guarded **Delete all memories…** button (type `HAPUS` to confirm; an automatic backup is written to `database/backups/` first). The Memory page itself stays read-only.

---

## 🔮 Phase 5 — Release

- Plugin/API Support
- Performance Optimization
- v1.0 Stable

---

# 📚 Documentation

Project documentation is located in:

```
docs/
```

Including:

- Architecture
- Roadmap
- Changelog
- Technical Stack
- Design Specifications

For contributors and AI assistants, `ARONA_HANDOFF_CONTEXT.md` (project root) is the up-to-date architecture and workflow reference.

---

# 💡 Design Principles

This project follows:

- SOLID Principles
- Separation of Concerns
- Dependency Injection
- Composition over Inheritance
- Modular Architecture
- Ephemeral Context Injection
- Context Builder Separation
- Single Source of Truth

---

# 📸 Screenshots

> Coming soon.

---

# 🎥 Demo

> Coming soon.

---

# 🚀 Getting Started

Clone the repository

```bash
git clone https://github.com/yourusername/arona-ai-companion.git
```

Install dependencies

```bash
pip install -r requirements.txt
```

Create

```
.env
```

Example

```env
GEMINI_API_KEY=YOUR_API_KEY
AI_PROVIDER=gemini            # or: local (LM Studio)
ARONA_SPEECH_ENABLED=true
ARONA_AUTOMATION_ENABLED=true
ARONA_CROSS_SESSION_ENABLED=true
ARONA_PLAYFUL_MODE_ENABLED=false  # v4.12 playful/mischievous persona (non-sexual); toggle in Settings applies live
ARONA_AVATAR_PANEL_ENABLED=true   # built-in PNG avatar window (v4.7/v4.8); hidden automatically if assets/avatar/ has no valid sprites
# v4.9 (written automatically; delete these three lines to reset): ARONA_AVATAR_WINDOW_X, ARONA_AVATAR_WINDOW_Y, ARONA_AVATAR_WINDOW_SCALE
# Optional: ARONA_ALLOWED_APPS, ARONA_ALLOWED_WORKSPACES, ARONA_INITIATIVE_ENABLED
# Local provider: LOCAL_PROVIDER_BASE_URL, LOCAL_PROVIDER_MODEL_NAME, LOCAL_PROVIDER_TIMEOUT, LOCAL_PROVIDER_MAX_TOKENS
```

Run

```bash
python main_gui.py   # desktop GUI
python main.py       # command-line chat
```

Run an offline test (example)

```bash
python test_v4_9_avatar_window_resize_persist.py
python test_v4_10_settings_size_memory_clear.py
python test_v4_11_curiosity_onboarding.py
python test_v4_12_playful_persona_naughty_expression.py
```

See `ARONA_HANDOFF_CONTEXT.md` for the full list of test suites and `.env` settings.

---

# 📖 Inspiration

- Blue Archive
- Google Gemini
- VTube Studio
- Modern AI Companion Architecture

---

# 📄 License

MIT License

---

# ❤️ Author

Developed by **kep1nZip**

Made with ❤️ and lots of coffee.