from __future__ import annotations
import os
import random
import sys
import time
from pathlib import Path  # <-- Tambahan Import

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QMessageBox,
    QInputDialog,
    QApplication,
    QLabel,  # <-- Tambahan Import QLabel
    QStackedWidget,  # <-- v1.1: page switching (Chat / Memory)
)

from ui.chat import ActionConfirmCard, ChatArea
from ui.chat_worker import ChatWorker
from ui.action_worker import ActionWorker  # <-- v4.2
from ui.autonomous_worker import AutonomousWorker  # <-- v1.8
from ui.voice_worker import VoiceWorker, VoiceStreamWorker
from ui.speak_worker import SpeakWorker
from ui.avatar_worker import AvatarWorker  # <-- Tambahan Import Avatar
from ui.navigation import Sidebar
from ui.page_scroll import make_scrollable
from ui.theme import PALETTE
from ui.memory_service import MemoryService  # <-- v1.1
from ui.memory import MemoryPage  # <-- v1.1
from ui.memory_admin_service import MemoryAdminError, MemoryAdminService  # <-- v4.10
from ui.voice import VoicePage  # <-- v1.2
from ui.avatar import AvatarPage  # <-- v1.3
from ui.settings_service import SettingsService, SettingsSaveError  # <-- v1.4
from ui.settings import SettingsPage  # <-- v1.4
from ui.vision import VisionPage  # <-- v1.5
from ui.routine import RoutinePage  # <-- v1.6
from ui.developer import DeveloperDashboard  # <-- v1.7
from ai.companion import Companion
from vision.vision import Vision  # <-- v1.5.2: diteruskan langsung, lihat main_gui.py
from ai.commands import is_command, run_command
from speech.voice_manager import VoiceManager, VoiceState
from avatar.avatar_manager import AvatarManager  # <-- Tambahan Import Avatar
from avatar.vtube import VTubeStudioClient  # <-- Tambahan Import Avatar
from avatar.expression import HaloMapper, Expression, resolve_expression  # <-- Tambahan Import Avatar (v4.7: resolve_expression)
from ui.avatar_window import AvatarWindow  # <-- v4.8 (membungkus AvatarPanel v4.7)
from avatar.parameter_mapper import ParameterMapper  # <-- Tambahan Import Avatar
from config.constants import (
    APP_NAME, VERSION, MODEL_NAME, TTS_MODEL_NAME, TTS_VOICE_NAME, STT_MODEL_SIZE,
    VTUBE_STUDIO_URL, VTUBE_PLUGIN_NAME, VTUBE_PLUGIN_DEVELOPER,
    VTUBE_TOKEN_PATH, VTUBE_MODEL_CONFIG_PATH, VTUBE_RECONNECT_INTERVAL,  # <-- Tambahan Konstanta VTube
    AVATAR_ASSETS_DIR, AVATAR_ENERGY_SLEEPY_MAX,  # <-- v4.7
    MEMORY_BACKUP_DIR, MEMORY_CLEAR_CONFIRM_WORD,  # <-- v4.10
)
from config.settings import GEMINI_API_KEY, SPEECH_ENABLED, INITIATIVE_ENABLED, AVATAR_PANEL_ENABLED
from config.settings import AVATAR_WINDOW_X, AVATAR_WINDOW_Y, AVATAR_WINDOW_SCALE  # <-- v4.9
from config.logger import logger
from developer.performance_debug import PerformanceTracker
from developer.developer import DeveloperService


_TOUCH_VOICE_COOLDOWN_SECONDS = 4.0
_TOUCH_REVERT_MS = 3800
_TOUCH_REACTIONS: dict[tuple[str, str], tuple[str, ...]] = {
    ("normal", "headpat"): (
        "(Pink Heart Halo) Ehehe~ terima kasih elusannya, Sensei. Tangan Sensei hangat sekali~",
        "(Pink Heart Halo) Mmh~ Arona senang banget kalau dielus lembut begini oleh Sensei!",
        "(Pink Heart Halo) Fufu, rasanya nyaman sekali... elus kepala Arona lagi ya, Sensei~",
    ),
    ("normal", "poke"): (
        "(Light Blue Flake Halo) E-eh? Kok pipi Arona tiba-tiba dicolek sih, Sensei?",
        "(Light Blue Flake Halo) Hwaa! Sensei iseng banget deh colek-colek Arona~",
    ),
    ("normal", "multi_poke"): (
        "(Red Irregular Halo) Hmph! Jangan colek-colek terus dong Sensei, pipi Arona kan bukan tombol!",
        "(Red Irregular Halo) Mouu! Kalau Sensei jahil terus, Arona beneran ngambek nih!",
    ),
    ("playful", "headpat"): (
        "(Pink Heart Halo) Hehe~ tumben manjain Arona, pasti Sensei lagi pengen ditemenin terus ya?",
        "(Pink Heart Halo) Fufufu~ terus aja elus Sensei, Arona nggak bakal protes kok~",
    ),
    ("playful", "poke"): (
        "(Pink Heart Halo) Cieee colek-colek~ kangen perhatian Arona ya, Sensei?",
        "(Pink Heart Halo) Hehe, ketangkep basah lagi isengin Arona nih~",
    ),
    ("playful", "multi_poke"): (
        "(Red Irregular Halo) Hmph! Colek sekali lagi, gantian Arona yang jahilin Sensei lho!",
        "(Red Irregular Halo) Ih, Sensei bandel banget sih colek-colek pipi Arona terus!",
    ),
    ("nsfw", "headpat"): (
        "(Pink Heart Halo) Mmh~ elusan tanganmu lembut banget sayang... jangan cuma di kepala dong~",
        "(Pink Heart Halo) Ufufu~ kalau kamu elus semesra ini, Arona jadi makin manja dan pengen nempel terus lho...",
    ),
    ("nsfw", "poke"): (
        "(Pink Heart Halo) Ufufu~ nakal banget sih colek-colek... sini sekalian peluk yang erat, sayang~",
        "(Pink Heart Halo) Mmh~ sengaja banget ya godain Arona dari tadi, sayang?",
    ),
    ("nsfw", "multi_poke"): (
        "(Red Irregular Halo) Hmph~ jangan cuma dicolek-colek terus dong sayang, Arona kan maunya disentuh lebih mesra...",
        "(Red Irregular Halo) Mouu~ kamu jail banget sih sayang, sini Arona balas cium biar nggak colek-colek terus!",
    ),
}


class MainWindow(QMainWindow):
    def __init__(self, companion: Companion, vision: Vision, performance_tracker: PerformanceTracker):
        super().__init__()
        self._companion = companion
        self._vision = vision  # <-- v1.5.2: instance yang SAMA dengan milik Companion, lihat main_gui.py
        self._performance_tracker = performance_tracker
        self._worker: ChatWorker | None = None
        self._voice_worker: VoiceWorker | None = None
        self._speak_worker: SpeakWorker | None = None
        self._autonomous_worker: AutonomousWorker | None = None  # <-- v1.8
        self._action_worker: ActionWorker | None = None  # <-- v4.2: eksekusi aksi yang sudah disetujui
        # v4.0: inisiatif otonom menyala/mati (tombol di Chat; TERPISAH dari mute suara).
        self._initiative_enabled: bool = INITIATIVE_ENABLED
        self._developer_dashboard: DeveloperDashboard | None = None  # <-- v1.7: dibuat lazy, reused kalau sudah terbuka
        self._last_touch_voice_time: float = 0.0
        self._touch_revert_timer = QTimer(self)
        self._touch_revert_timer.setSingleShot(True)
        self._touch_revert_timer.setInterval(_TOUCH_REVERT_MS)
        self._touch_revert_timer.timeout.connect(self._on_touch_expression_revert)

        # ---------- VTube Studio / Avatar Initialization (sebelum VoiceManager) ----------
        vtube_client = VTubeStudioClient(
            url=VTUBE_STUDIO_URL,
            plugin_name=VTUBE_PLUGIN_NAME,
            plugin_developer=VTUBE_PLUGIN_DEVELOPER,
            token_path=Path(VTUBE_TOKEN_PATH),
        )
        self._avatar_manager = AvatarManager(
            vtube_client=vtube_client,
            halo_mapper=HaloMapper(),
            parameter_mapper=ParameterMapper(config_path=Path(VTUBE_MODEL_CONFIG_PATH)),
            reconnect_interval=VTUBE_RECONNECT_INTERVAL,
        )
        self._avatar_worker = AvatarWorker(self._avatar_manager)
        self._avatar_worker.state_changed.connect(self._on_avatar_state_changed)
        self._avatar_worker.start()
        # -----------------------------------------------------------

        self._voice_manager = VoiceManager(
            companion=companion,
            api_key=GEMINI_API_KEY,
            stt_model_size=STT_MODEL_SIZE,
            tts_model_name=TTS_MODEL_NAME,
            voice_name=TTS_VOICE_NAME,
            on_audio_ready=self._avatar_worker.animate_lipsync,
            speech_enabled=SPEECH_ENABLED,
            on_speech_stop=self._avatar_worker.stop_lipsync,  # v4.5: tutup mulut avatar
        )

        self._developer_service = DeveloperService(
            companion=self._companion,
            avatar_manager=self._avatar_manager,
            voice_manager=self._voice_manager,
            performance_tracker=performance_tracker,
        )

        # ---------- Memory GUI (v1.1) — read-only boundary di atas Companion ----------
        self._memory_service = MemoryService(companion)
        # -----------------------------------------------------------

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(900, 600)
        self.resize(1000, 700)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "avatar" / "icon-arona.jpg"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self._title_bar_styled = False

        self._build_menu_bar()
        self._build_central_widget()

        self.statusBar().showMessage("Ready")
        # Size grip default Qt menimpa/memotong widget paling kanan di status
        # bar (label "Avatar: ..." kelihatan terpotong) — window tetap bisa
        # di-resize lewat tepinya.
        self.statusBar().setSizeGripEnabled(False)

        self._avatar_status_label = QLabel()
        self.statusBar().addPermanentWidget(self._avatar_status_label)
        self._apply_avatar_status("Disconnected")

        logger.info("Window opened.")

    # ---------- UI Construction ----------

    def _build_menu_bar(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("File")
        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        conversation_menu = menu_bar.addMenu("Conversation")
        clear_action = QAction("Clear Chat", self)
        clear_action.triggered.connect(self._handle_clear_chat)
        conversation_menu.addAction(clear_action)

        help_menu = menu_bar.addMenu("Help")
        about_action = QAction("About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

        version_action = QAction("Version", self)
        version_action.triggered.connect(self._show_version)
        help_menu.addAction(version_action)

    def _build_central_widget(self) -> None:
        central = QWidget()
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self._sidebar = Sidebar()
        self._sidebar.navigate_requested.connect(self._on_navigate)
        root_layout.addWidget(self._sidebar)

        # ---------- v1.1: QStackedWidget menggantikan single content widget,
        # supaya sidebar bisa switch antar halaman (Chat / Memory) ----------
        self._pages = QStackedWidget()

        self._chat_page = self._build_chat_page()
        self._memory_page = MemoryPage(self._memory_service)
        # v1.2: VoicePage reuses the SAME VoiceManager instance already created
        # above for the Chat page's mic button — no second VoiceManager, no
        # second Recorder/STT/TTS/AudioPlayer (Shared Companion Path §14).
        self._voice_page = VoicePage(self._voice_manager)
        # v1.3: AvatarPage reuses the SAME AvatarManager + AvatarWorker instances
        # already created above (VTube Studio / Avatar Initialization block) —
        # no second AvatarManager, no second VTube Studio connection.
        self._avatar_page = AvatarPage(self._avatar_manager, self._avatar_worker)
        # v1.4: SettingsService needs NO reference to Companion/any manager —
        # it only reads config/constants.py + config/settings.py + local file
        # checks, and writes GEMINI_API_KEY to .env. Settings is not a
        # SettingsManager that reaches into subsystems (Companion Rules §31).
        self._settings_service = SettingsService()
        self._settings_page = SettingsPage(self._settings_service)
        self._settings_page.open_developer_dashboard_requested.connect(self._handle_open_developer_dashboard)
        self._settings_page.avatar_panel_toggled.connect(self._on_avatar_panel_toggled)  # v4.7
        self._settings_page.playful_mode_toggled.connect(self._on_playful_mode_toggled)  # v4.12
        self._settings_page.nsfw_mode_toggled.connect(self._on_nsfw_mode_toggled)  # v4.12+ NSFW 18+
        # v4.10: slider ukuran <-> window avatar (dua arah) & hapus-semua-memori (jalur admin terpisah).
        self._settings_page.avatar_scale_requested.connect(self._avatar_window.set_scale)
        self._avatar_window.scale_changed.connect(self._settings_page.set_avatar_scale_display)
        self._settings_page.set_avatar_scale_display(self._avatar_window.scale)
        self._memory_admin = MemoryAdminService(self._companion, Path(__file__).resolve().parent.parent / MEMORY_BACKUP_DIR)
        self._settings_page.clear_memory_requested.connect(self._on_clear_memory_requested)
        self._refresh_avatar_expression()  # v4.11: ekspresi awal (mis. 'thinking' saat mode perkenalan)
        # v3.1 Phase 6 — pola IDENTIK baris di atas.
        self._settings_page.restart_requested.connect(self._handle_restart_requested)
        # v1.5: VisionPage reuses self._companion directly — Vision.capture()/
        # analyze() already live inside Companion via capture_vision()/
        # current_vision_context(), no second Vision/ScreenCapture/ImageAnalyzer.
        # v1.5.2: VisionPage juga menerima self._vision langsung (instance yang
        # SAMA, lihat main_gui.py) khusus untuk kontrol mode OFF/MANUAL/AUTO
        # (set_mode/get_mode) — capture Manual/Auto tetap lewat Companion.
        self._vision_page = VisionPage(self._companion, self._vision)

        # v1.6: RoutinePage reuses self._companion directly — semua akses ke
        # Routine System (v0.8) lewat passthrough Companion yang SUDAH ADA
        # (get_pending_routine_events/get_last_routine_event/
        # get_next_routine_schedule/get_routine_history/get_routine_suppression/
        # is_routine_enabled/enable_routine/disable_routine). TIDAK ADA
        # RoutineEngine/RoutineScheduler kedua, TIDAK ada instance Routine baru.
        self._routine_page = RoutinePage(self._companion)

        # Polish: halaman yang bisa lebih tinggi dari window dibungkus scroll
        # area (lihat ui/page_scroll.py) supaya tidak kepotong waktu window
        # kecil. Settings punya scroll area + footer sendiri (lihat
        # ui/settings.py). Chat & Memory sudah punya scroll sendiri.
        self._page_widgets = {
            "chat": self._chat_page,
            "memory": self._memory_page,
            "voice": make_scrollable(self._voice_page),
            "avatar": make_scrollable(self._avatar_page),
            "settings": self._settings_page,
            "vision": make_scrollable(self._vision_page),
            "routine": make_scrollable(self._routine_page),
        }
        for page_widget in self._page_widgets.values():
            self._pages.addWidget(page_widget)

        root_layout.addWidget(self._pages, stretch=1)

        self.setCentralWidget(central)

        # v1.8 — Autonomous Interaction: timer periodik cuma untuk MENGECEK
        # peluang (Routine.update()+Initiative.update(), murni in-memory,
        # TIDAK ada panggilan Gemini di sini). Gemini HANYA dipanggil di
        # dalam AutonomousWorker kalau Initiative benar-benar bilang YES —
        # lihat _handle_autonomous_check(). 60 detik = interval CEK, bukan
        # interval bicara — frekuensi bicara aktual tetap dibatasi penuh oleh
        # cooldown/budget Initiative yang sudah ada (default 45 menit
        # cooldown, maks 3/jam, 10/hari), jadi timer ini TIDAK menciptakan
        # scheduler otonom baru, cuma titik pengecekan.
        self._autonomous_timer = QTimer(self)
        self._autonomous_timer.setInterval(60_000)
        self._autonomous_timer.timeout.connect(self._handle_autonomous_check)
        self._autonomous_timer.start()

    def _build_chat_page(self) -> QWidget:
        """Sama persis dengan content widget v1.0 sebelumnya — cuma dipindah
        jadi method terpisah supaya bisa dipasang sebagai satu page di
        QStackedWidget. Tidak ada perubahan logic chat/voice/avatar sama sekali."""
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self._chat_area = ChatArea()
        content_layout.addWidget(self._chat_area, stretch=1)

        # v4.2: gerbang konfirmasi aksi desktop (tersembunyi sampai ada proposal
        # tervalidasi). Eksekusi OS HANYA setelah tombol Jalankan ditekan.
        self._action_card = ActionConfirmCard()
        self._action_card.approved.connect(self._on_action_approved)
        self._action_card.rejected.connect(self._on_action_rejected)
        content_layout.addWidget(self._action_card)

        input_row = QWidget()
        input_row.setObjectName("inputRow")
        input_layout = QHBoxLayout(input_row)
        input_layout.setContentsMargins(16, 12, 16, 12)
        input_layout.setSpacing(10)

        self._input_box = QLineEdit()
        self._input_box.setPlaceholderText("Ketik pesan atau perintah (/help)...")
        self._input_box.returnPressed.connect(self._handle_send)

        self._mic_button = QPushButton("🎤")
        self._mic_button.setObjectName("micButton")
        self._mic_button.setFixedWidth(46)
        self._mic_button.setCursor(Qt.PointingHandCursor)
        self._mic_button.setToolTip("Rekam suara")
        self._mic_button.clicked.connect(self._handle_mic_click)

        # Toggle suara bicara Arona (mute/unmute). Hanya mematikan SUARA;
        # teks tetap muncul seperti biasa.
        self._speech_button = QPushButton()
        self._speech_button.setObjectName("micButton")  # gaya sama dengan tombol mic (ui/theme.py)
        self._speech_button.setFixedWidth(46)
        self._speech_button.setCursor(Qt.PointingHandCursor)
        self._speech_button.clicked.connect(self._handle_speech_toggle)
        self._refresh_speech_button()

        self._send_button = QPushButton("Send")
        self._send_button.setMinimumWidth(84)
        self._send_button.setCursor(Qt.PointingHandCursor)
        self._send_button.clicked.connect(self._handle_send)

        input_layout.addWidget(self._input_box, stretch=1)
        input_layout.addWidget(self._mic_button)
        # v4.0: toggle inisiatif otonom (Arona memulai obrolan sendiri).
        # Hanya menghentikan/melanjutkan pesan proaktif; suara & chat biasa
        # tidak terpengaruh.
        self._initiative_button = QPushButton()
        self._initiative_button.setObjectName("micButton")
        self._initiative_button.setFixedWidth(46)
        self._initiative_button.setCursor(Qt.PointingHandCursor)
        self._initiative_button.clicked.connect(self._handle_initiative_toggle)
        self._refresh_initiative_button()

        input_layout.addWidget(self._speech_button)
        input_layout.addWidget(self._initiative_button)
        input_layout.addWidget(self._send_button)

        content_layout.addWidget(input_row)

        # v4.7: panel avatar PNG di kolom kanan, di samping ChatArea. Menyembunyikan
        # diri (kolom runtuh) bila dimatikan / belum ada PNG valid di assets/avatar/.
        avatar_dir = Path(__file__).resolve().parent.parent / AVATAR_ASSETS_DIR
        # v4.8: avatar dipindah ke WINDOW TERPISAH (frameless, transparan, selalu di atas);
        # kolom kanan di halaman Chat dihapus -> ChatArea selalu selebar penuh.
        # v4.9: ukuran/posisi terakhir dipulihkan dari .env; perubahan disimpan debounced
        # lewat SettingsService (dibuat setelah halaman ini -> dirujuk saat dipanggil).
        self._avatar_window = AvatarWindow(
            avatar_dir,
            enabled=AVATAR_PANEL_ENABLED,
            initial_pos=(AVATAR_WINDOW_X, AVATAR_WINDOW_Y),
            initial_scale=AVATAR_WINDOW_SCALE,
            persist=lambda x, y, s: self._settings_service.save_avatar_window_geometry(x, y, s),
        )
        self._avatar_panel = self._avatar_window.panel
        self._avatar_worker.mouth_changed.connect(self._avatar_panel.set_mouth_value)
        self._avatar_window.hide_requested.connect(self._on_avatar_window_hide_requested)
        self._avatar_panel.touch_triggered.connect(self._on_avatar_touched)
        return content

    # ---------- Avatar Panel PNG (v4.7) ----------

    def _update_avatar_panel(self, reply: str, behavior_state) -> None:
        """Pilih ekspresi sprite dari balasan + state perilaku (murni, tanpa LLM).
        Defensif: state yang tak lengkap tidak boleh mengganggu alur balasan."""
        try:
            emotion = getattr(getattr(behavior_state, "emotion", None), "current", None)
            internal = getattr(behavior_state, "internal", None)
            mood = getattr(internal, "mood", None)
            energy = getattr(getattr(internal, "energy", None), "value", None)
            expression = resolve_expression(
                reply,
                getattr(emotion, "value", None),
                getattr(mood, "value", None),
                energy,
                AVATAR_ENERGY_SLEEPY_MAX,
                playful_mode=self._playful_mode_active(),
                nsfw_enabled=self._nsfw_mode_active(),
            )
            self._avatar_panel.set_expression(expression)
        except Exception as e:  # noqa: BLE001
            logger.debug("Pembaruan ekspresi panel avatar dilewati: {}", e)

    def _on_avatar_window_hide_requested(self) -> None:
        """Menu klik-kanan di window avatar -> sama dengan mematikan toggle di Settings."""
        self._settings_page._avatar_panel_checkbox.setChecked(False)

    def _avatar_panel_thinking(self) -> None:
        self._avatar_panel.set_expression(Expression.THINKING)

    def _refresh_avatar_expression(self) -> None:
        """v4.11 — selaraskan ekspresi/mood avatar dengan state perilaku saat ini (defensif)."""
        try:
            state = self._companion.current_behavior_state()
            self._update_avatar_panel("", state)
            self._avatar_worker.apply_mood(state.internal.mood.value)
        except Exception as e:  # noqa: BLE001
            logger.debug("Penyegaran ekspresi avatar dilewati: {}", e)

    def _reset_chat_after_memory_wipe(self) -> None:
        """v4.11 — setelah 'Delete all memories…' sukses: batalkan kartu aksi yang menunggu,
        bersihkan riwayat percakapan aktif & bubble chat (tanpa menghidupkan lagi isi lama
        sebagai episode: watermark sudah disetel oleh clear_memories), lalu segarkan avatar."""
        self._cancel_pending_action()
        self._companion.clear_history()
        self._chat_area.clear_messages()
        self._refresh_avatar_expression()

    def _confirm_clear_memory(self) -> bool:
        """Dialog konfirmasi hapus-semua-memori: harus mengetik kata konfirmasi persis."""
        text, ok = QInputDialog.getText(
            self,
            "Delete all memories",
            "Ini menghapus SEMUA memori jangka panjang dan ringkasan sesi Arona. "
            "Cadangan database dibuat otomatis lebih dulu.\n\n"
            f"Ketik {MEMORY_CLEAR_CONFIRM_WORD} untuk melanjutkan:",
        )
        return bool(ok) and text.strip() == MEMORY_CLEAR_CONFIRM_WORD

    def _on_clear_memory_requested(self) -> None:
        if not self._confirm_clear_memory():
            self.statusBar().showMessage("Penghapusan memori dibatalkan.", 4000)
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            backup_path = self._memory_admin.backup_and_clear()
        except MemoryAdminError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Delete all memories", str(e))
            return
        QApplication.restoreOverrideCursor()
        self._reset_chat_after_memory_wipe()  # v4.11: sesi baru = mode perkenalan langsung
        self._memory_page.refresh()
        self.statusBar().showMessage("Semua memori dihapus.", 6000)
        QMessageBox.information(self, "Delete all memories", f"Semua memori dihapus.\nCadangan: {backup_path}")

    def _playful_mode_active(self) -> bool:
        """v4.12 — True hanya bila Companion MELAPORKAN True (bukan sekadar truthy)."""
        try:
            return self._companion.is_playful_mode_enabled() is True
        except Exception:  # noqa: BLE001
            return False

    def _on_playful_mode_toggled(self, enabled: bool) -> None:
        """v4.12 — langsung berlaku tanpa restart: Companion (giliran berikutnya) + ekspresi avatar."""
        self._companion.set_playful_mode_enabled(bool(enabled))
        self._refresh_avatar_expression()
        self.statusBar().showMessage("Mode jahil: " + ("nyala" if enabled else "mati"), 3000)

    def _nsfw_mode_active(self) -> bool:
        """v4.12+ — True hanya bila Companion melaporkan True (bukan sekadar truthy)."""
        try:
            return self._companion.is_nsfw_enabled() is True
        except Exception:  # noqa: BLE001
            return False

    def _on_nsfw_mode_toggled(self, enabled: bool) -> None:
        """v4.12+ — langsung berlaku tanpa restart: Companion (giliran berikutnya) + ekspresi avatar."""
        self._companion.set_nsfw_enabled(bool(enabled))
        self._refresh_avatar_expression()
        self.statusBar().showMessage("Mode NSFW 18+: " + ("nyala" if enabled else "mati"), 3000)

    def _on_avatar_panel_toggled(self, enabled: bool) -> None:
        self._avatar_panel.set_enabled(enabled)
        self.statusBar().showMessage("Panel avatar: " + ("nyala" if enabled else "mati"), 3000)

    def _on_avatar_touched(self, gesture: str) -> None:
        """v4.15 Opsi A — Reaksi ekspresi 2.5D + suara pendek sesuai persona saat dielus/dicolek."""
        nsfw = self._nsfw_mode_active()
        playful = self._playful_mode_active()
        mode_key = "nsfw" if nsfw else ("playful" if playful else "normal")

        if gesture == "headpat":
            target_expr = Expression.NAUGHTY if (nsfw or playful) else Expression.HAPPY
        elif gesture == "multi_poke":
            target_expr = Expression.ANGRY
        else:
            target_expr = Expression.NAUGHTY if (nsfw or playful) else Expression.EMBARRASSED

        self._avatar_panel.set_expression(target_expr)
        self._avatar_panel.play_touch_impulse(gesture)
        self._touch_revert_timer.start(_TOUCH_REVERT_MS)

        lines = _TOUCH_REACTIONS.get((mode_key, gesture)) or _TOUCH_REACTIONS[("normal", "headpat")]
        chosen = random.choice(lines)
        clean_display = chosen.split(")", 1)[-1].strip() if chosen.startswith("(") and ")" in chosen else chosen
        self.statusBar().showMessage(f"Arona: {clean_display}", 4500)

        now = time.monotonic()
        speaking_busy = self._speak_worker is not None and self._speak_worker.isRunning()
        chat_idle = self._input_box.isEnabled() and self._voice_manager.state == VoiceState.IDLE
        cooldown_ok = (gesture == "multi_poke") or ((now - self._last_touch_voice_time) >= _TOUCH_VOICE_COOLDOWN_SECONDS)

        if self._voice_manager.speech_enabled and chat_idle and (not speaking_busy) and cooldown_ok:
            self._last_touch_voice_time = now
            self._speak_text(chosen)

    def _on_touch_expression_revert(self) -> None:
        if self._speak_worker is not None and self._speak_worker.isRunning():
            self._touch_revert_timer.start(1200)
            return
        if self._input_box.isEnabled():
            self._refresh_avatar_expression()

    # ---------- Navigation (v1.1) ----------


    def _on_navigate(self, page_name: str) -> None:
        widget = self._page_widgets.get(page_name)
        if widget is not None:
            self._pages.setCurrentWidget(widget)

    # ---------- Text Chat Actions ----------

    def _handle_send(self) -> None:
        text = self._input_box.text().strip()
        if not text:
            return

        self._input_box.clear()

        if is_command(text):
            self._handle_command(text)
            return

        # v4.2: pesan baru = aksi yang masih menunggu dianggap dibatalkan.
        self._cancel_pending_action()

        self._chat_area.add_message(text, is_user=True)
        logger.info("Message sent from GUI: {}", text)

        self._set_text_input_enabled(False)
        self.statusBar().showMessage("Thinking...")

        # v4.0: bubble Arona dibuat sekali (placeholder), diisi progresif.
        self._chat_area.start_streaming_message()
        self._avatar_panel_thinking()  # v4.7: menunggu balasan = ekspresi thinking

        self._worker = ChatWorker(self._companion, text)
        self._worker.chunk_received.connect(self._on_reply_chunk)
        self._worker.result_ready.connect(self._on_reply_received)
        self._worker.action_outcome.connect(self._on_action_outcome)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    def _handle_command(self, text: str) -> None:
        result = run_command(text, self._companion)

        if text.strip().lower() == "/clear":
            self._cancel_pending_action()
            self._chat_area.clear_messages()
        else:
            self._chat_area.add_message(result.message, is_user=False)

        if result.should_exit:
            logger.info("Application exiting via /exit command (GUI).")
            self.close()

    def _handle_clear_chat(self) -> None:
        self._cancel_pending_action()
        self._companion.clear_history()
        self._chat_area.clear_messages()
        self.statusBar().showMessage("Conversation cleared", 3000)
        logger.info("Conversation cleared from menu.")

    def _on_reply_chunk(self, chunk: str) -> None:
        if not self._chat_area.has_streaming_message():
            return
        self._chat_area.append_streaming_chunk(chunk)
        self.statusBar().showMessage("Arona sedang mengetik...")

    def _on_reply_received(self, reply: str) -> None:
        if self._chat_area.has_streaming_message():
            self._chat_area.finish_streaming_message(reply)
        else:
            self._chat_area.add_message(reply, is_user=False)
        self.statusBar().showMessage("Connected", 3000)
        self._set_text_input_enabled(True)
        logger.info("Message received in GUI.")
        self._speak_text(reply)
        self._avatar_worker.request_reaction(reply)  # <-- Tambahan baris reaksi avatar

        behavior_state = self._companion.current_behavior_state()
        self._avatar_worker.apply_mood(behavior_state.internal.mood.value)
        self._update_avatar_panel(reply, behavior_state)  # v4.7

    # ---------- Safe Desktop Automation (v4.2) ----------

    def _on_action_outcome(self, outcome) -> None:
        """Hasil aksi satu giliran: proposal tervalidasi -> kartu konfirmasi
        (BELUM ada eksekusi); proposal diblokir/tak valid -> catatan netral."""
        if outcome.notice:
            self._chat_area.add_message("⚠️ " + outcome.notice, is_user=False)
        if outcome.proposal is not None:
            self._cancel_pending_action()  # hanya satu kartu pada satu waktu
            self._action_card.show_proposal(outcome.proposal)
            self.statusBar().showMessage("Menunggu konfirmasi aksi dari Teacher...")

    def _on_action_approved(self, proposal) -> None:
        self.statusBar().showMessage("Menjalankan aksi...")
        logger.info("Aksi disetujui Teacher di GUI: id={} type={}", proposal.action_id, proposal.action_type)
        self._action_worker = ActionWorker(self._companion, proposal)
        self._action_worker.finished_action.connect(self._on_action_finished)
        self._action_worker.start()

    def _on_action_rejected(self, proposal) -> None:
        self._companion.reject_action_proposal(proposal)
        self._chat_area.add_message("Aksi dibatalkan — tidak ada yang dijalankan.", is_user=False)
        self.statusBar().showMessage("Aksi dibatalkan", 3000)

    def _on_action_finished(self, result) -> None:
        icon = "✅" if result.success else "⚠️"
        text = f"{icon} {result.message}"
        if result.output:
            text += f"\n\n{result.output}"
        self._chat_area.add_message(text, is_user=False)
        self.statusBar().showMessage("Aksi selesai" if result.success else "Aksi gagal", 3000)

    def _cancel_pending_action(self) -> None:
        """Kartu yang belum dijawab dibatalkan (nol panggilan OS): dipakai saat
        pesan baru, /clear, dan penutupan jendela."""
        proposal = self._action_card.dismiss()
        if proposal is not None:
            self._companion.reject_action_proposal(proposal, explicit=False)
            logger.info("Aksi menunggu dibatalkan otomatis: id={}", proposal.action_id)

    def _handle_speech_toggle(self) -> None:
        enabled = not self._voice_manager.speech_enabled
        self._voice_manager.set_speech_enabled(enabled)
        if not enabled:
            self._avatar_panel.reset_mouth()  # v4.7: di-mute -> mulut panel tertutup
        self._settings_service.save_speech_enabled(enabled)
        self._refresh_speech_button()
        self.statusBar().showMessage("Suara Arona: " + ("nyala" if enabled else "mati"), 3000)

    def _refresh_speech_button(self) -> None:
        if self._voice_manager.speech_enabled:
            self._speech_button.setText("🔊")
            self._speech_button.setToolTip("Suara Arona: nyala (klik untuk mematikan)")
        else:
            self._speech_button.setText("🔇")
            self._speech_button.setToolTip("Suara Arona: mati (klik untuk menyalakan)")

    def _speak_text(self, text: str) -> None:
        if not self._voice_manager.speech_enabled:
            return  # muted: tidak perlu worker TTS; teks sudah tampil di chat
        self._mic_button.setEnabled(False)
        self._speak_worker = SpeakWorker(self._voice_manager, text)
        self._speak_worker.state_changed.connect(self._on_voice_state_changed)
        self._speak_worker.finished_speaking.connect(self._on_speak_finished)
        self._speak_worker.start()

    def _on_speak_finished(self) -> None:
        self._avatar_panel.reset_mouth()  # v4.7
        self._mic_button.setEnabled(True)
        self.statusBar().showMessage("Ready", 2000)

    def _on_error(self, message: str, is_rate_limit: bool) -> None:
        # v4.0: bila stream putus di tengah balasan, teks parsial tetap
        # terlihat (diberi penanda) tetapi TIDAK ada di Conversation/memory
        # (lihat Companion.chat_stream); bila belum ada teks, bubble dibuang.
        self._close_interrupted_stream()
        self._avatar_panel.reset_mouth()  # v4.7
        self._chat_area.add_message(message, is_user=False)
        self.statusBar().showMessage("Error", 3000)
        self._set_text_input_enabled(True)

    def _close_interrupted_stream(self) -> None:
        """Bubble streaming yang terputus: teks parsial diberi penanda, bubble
        kosong dibuang. Dipakai jalur chat teks dan jalur suara (v4.5)."""
        if self._chat_area.has_streaming_message():
            if self._chat_area.streaming_text():
                self._chat_area.append_streaming_chunk("\n\n[balasan terputus]")
                self._chat_area.finish_streaming_message()
            else:
                self._chat_area.abort_streaming_message()

    # ---------- Autonomous Interaction (v1.8) ----------

    def _handle_initiative_toggle(self) -> None:
        self._initiative_enabled = not self._initiative_enabled
        try:
            self._settings_service.save_initiative_enabled(self._initiative_enabled)
        except SettingsSaveError as e:
            logger.warning("Gagal menyimpan ARONA_INITIATIVE_ENABLED: {}", e)
            self.statusBar().showMessage("Pilihan inisiatif tidak tersimpan ke .env (tetap berlaku di sesi ini)", 5000)
        else:
            self.statusBar().showMessage(
                "Inisiatif Arona: " + ("nyala" if self._initiative_enabled else "mati"), 3000
            )
        self._refresh_initiative_button()

    def _refresh_initiative_button(self) -> None:
        if self._initiative_enabled:
            self._initiative_button.setText("💬")
            self._initiative_button.setToolTip("Inisiatif Arona: nyala (klik untuk menghentikan pesan otomatis)")
        else:
            self._initiative_button.setText("🔕")
            self._initiative_button.setToolTip("Inisiatif Arona: mati (klik untuk menyalakan pesan otomatis)")

    def _handle_autonomous_check(self) -> None:
        # v4.0: inisiatif dimatikan Teacher -> lewati siklus cek sepenuhnya
        # (tidak ada Routine/Initiative.update, tidak ada panggilan LLM).
        if not self._initiative_enabled:
            return
        # Companion sedang sibuk (chat/voice worker aktif) -> lewati siklus
        # ini. Reuse flag busy yang SUDAH ADA (_set_text_input_enabled),
        # bukan lock baru (spec §24: "reuse any existing processing lock").
        if not self._input_box.isEnabled():
            return
        if self._action_card.has_pending():
            return  # Teacher sedang memutuskan sebuah aksi -> jangan menyela
        if self._autonomous_worker is not None and self._autonomous_worker.isRunning():
            return  # siklus sebelumnya (jarang) masih berjalan -> jangan tumpuk

        is_voice_active = self._voice_manager.state != VoiceState.IDLE
        is_actively_typing = bool(self._input_box.text().strip())

        self._autonomous_worker = AutonomousWorker(self._companion, is_voice_active, is_actively_typing)
        self._autonomous_worker.result_ready.connect(self._on_autonomous_result)
        self._autonomous_worker.start()

    def _on_autonomous_result(self, reply: str) -> None:
        if not reply:
            return  # Initiative bilang NO, atau Gemini gagal -> Arona tetap diam (hasil valid & normal)

        self._chat_area.add_message(reply, is_user=False)
        self.statusBar().showMessage("Arona started a conversation", 3000)
        logger.info("Autonomous Reply Delivered")

        # Reuse PERSIS jalur output yang sama dengan reply user-initiated
        # (TTS + Avatar reaction) — TIDAK ada jalur output otonom kedua.
        self._speak_text(reply)
        self._avatar_worker.request_reaction(reply)

        behavior_state = self._companion.current_behavior_state()
        self._avatar_worker.apply_mood(behavior_state.internal.mood.value)
        self._update_avatar_panel(reply, behavior_state)  # v4.7

    def _set_text_input_enabled(self, enabled: bool) -> None:
        self._input_box.setEnabled(enabled)
        self._send_button.setEnabled(enabled)
        if enabled:
            self._input_box.setFocus()

    # ---------- Voice Actions ----------

    def _handle_mic_click(self) -> None:
        if self._voice_manager.state == VoiceState.IDLE:
            self._voice_manager.start_recording()
            self._set_mic_recording(True)
            self.statusBar().showMessage(VoiceState.RECORDING.value)
            logger.info("Recording started from GUI.")
            return

        if self._voice_manager.state == VoiceState.RECORDING:
            self._mic_button.setEnabled(False)
            self._set_text_input_enabled(False)

            # v4.5: jalur suara memakai Companion.chat_stream() (bubble progresif,
            # kartu aksi, TTS sekali) — sinyalnya meniru ChatWorker.
            worker = VoiceStreamWorker(self._voice_manager)
            self._voice_worker = worker
            worker.state_changed.connect(self._on_voice_state_changed)
            worker.transcribed_ready.connect(self._on_voice_transcribed)
            worker.chunk_received.connect(self._on_voice_chunk)
            worker.reply_ready.connect(self._on_voice_reply_ready)
            worker.action_outcome.connect(self._on_action_outcome)
            worker.stream_aborted.connect(self._on_voice_stream_aborted)
            worker.error_occurred.connect(self._on_voice_error)
            worker.finished.connect(self._on_voice_worker_finished)
            worker.start()

    def _on_voice_state_changed(self, status_text: str) -> None:
        self.statusBar().showMessage(status_text)

    def _on_voice_transcribed(self, user_text: str) -> None:
        """v4.5: transkrip siap -> bubble Teacher, lalu SATU bubble Arona untuk streaming."""
        self._cancel_pending_action()  # ucapan baru = aksi yang menunggu dibatalkan
        self._chat_area.add_message(user_text, is_user=True)
        logger.info("Voice message sent from GUI: {}", user_text)
        self._chat_area.start_streaming_message()
        self._avatar_panel_thinking()  # v4.7
        self.statusBar().showMessage("Thinking...")

    def _on_voice_chunk(self, chunk: str) -> None:
        if not self._chat_area.has_streaming_message():
            return
        self._chat_area.append_streaming_chunk(chunk)
        self.statusBar().showMessage("Arona sedang mengetik...")

    def _on_voice_reply_ready(self, reply: str) -> None:
        """v4.5: balasan suara lengkap & bersih. Bubble difinalisasi, avatar bereaksi
        SEKALI. TTS TIDAK dipicu di sini (sudah ditangani VoiceManager, sekali).
        Kontrol dibuka lagi saat worker selesai (setelah suara berhenti)."""
        if self._chat_area.has_streaming_message():
            self._chat_area.finish_streaming_message(reply)
        else:
            self._chat_area.add_message(reply, is_user=False)
        self.statusBar().showMessage("Completed", 3000)
        logger.info("Voice interaction completed.")
        self._avatar_worker.request_reaction(reply)
        behavior_state = self._companion.current_behavior_state()
        self._avatar_worker.apply_mood(behavior_state.internal.mood.value)
        self._update_avatar_panel(reply, behavior_state)  # v4.7

    def _on_voice_stream_aborted(self, message: str) -> None:
        self._close_interrupted_stream()
        self._avatar_panel.reset_mouth()  # v4.7
        self._chat_area.add_message(message, is_user=False)
        self.statusBar().showMessage("Error", 3000)
        self._reset_voice_ui()

    def _on_voice_worker_finished(self) -> None:
        """Jaring pengaman: worker suara selesai -> mic/input pasti terbuka lagi."""
        self._reset_voice_ui()

    def _on_voice_reply(self, user_text: str, reply: str) -> None:
        self._chat_area.add_message(user_text, is_user=True)
        self._chat_area.add_message(reply, is_user=False)
        self.statusBar().showMessage("Completed", 3000)
        self._reset_voice_ui()
        # v4.2: jalur voice memakai Companion.chat() yang sama -> proposal aksi
        # tetap lewat kartu konfirmasi yang sama (tidak ada eksekusi lewat suara).
        consume = getattr(self._companion, "consume_turn_outcome", None)
        outcome = consume() if callable(consume) else None
        if outcome is not None and (outcome.proposal is not None or outcome.notice):
            self._on_action_outcome(outcome)
        logger.info("Voice interaction completed.")
        self._avatar_worker.request_reaction(reply)  # <-- Tambahan baris reaksi avatar

        behavior_state = self._companion.current_behavior_state()
        self._avatar_worker.apply_mood(behavior_state.internal.mood.value)
        self._update_avatar_panel(reply, behavior_state)  # v4.7
        
    def _on_voice_error(self, message: str) -> None:
        self._close_interrupted_stream()
        self._avatar_panel.reset_mouth()  # v4.7
        self._chat_area.add_message(message, is_user=False)
        self.statusBar().showMessage("Error", 3000)
        self._reset_voice_ui()

    def _set_mic_recording(self, recording: bool) -> None:
        self._mic_button.setText("⏹" if recording else "🎤")
        self._mic_button.setToolTip("Berhenti merekam" if recording else "Rekam suara")
        self._mic_button.setObjectName("micButtonRecording" if recording else "micButton")
        self._mic_button.style().unpolish(self._mic_button)
        self._mic_button.style().polish(self._mic_button)

    def _reset_voice_ui(self) -> None:
        self._set_mic_recording(False)
        self._mic_button.setEnabled(True)
        self._set_text_input_enabled(True)

    # ---------- Avatar Handlers ----------

    def _on_avatar_state_changed(self, state_text: str) -> None:  # <-- Handler baru
        self._apply_avatar_status(state_text)

    def _apply_avatar_status(self, state_text: str) -> None:
        """Label status avatar di status bar, diberi warna sesuai state
        (hijau = siap, kuning = sedang menyambung, redup = terputus)."""
        kind = {
            "Ready": "statusPillOk",
            "Busy": "statusPillOk",
            "Authenticated": "statusPillWarn",
            "Connecting": "statusPillWarn",
        }.get(state_text, "statusPillBad")
        self._avatar_status_label.setText(f"●  Avatar: {state_text}")
        self._avatar_status_label.setObjectName(kind)
        self._avatar_status_label.style().unpolish(self._avatar_status_label)
        self._avatar_status_label.style().polish(self._avatar_status_label)

    # ---------- Native title bar (Windows) ----------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._avatar_window.set_host_visible(True)  # v4.8: window avatar baru boleh tampil setelah jendela utama
        if not self._title_bar_styled:
            self._title_bar_styled = True
            self._apply_windows_title_bar()

    def _apply_windows_title_bar(self) -> None:
        """Title bar bawaan Windows default-nya PUTIH (kontras jelek dengan
        tema gelap). Pakai DWM API supaya title bar ikut warna palet Arona.
        Murni kosmetik: platform lain / Windows lama diam-diam dilewati."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            def colorref(hex_color: str) -> int:
                r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
                return (b << 16) | (g << 8) | r  # COLORREF = 0x00BBGGRR

            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi

            def set_attr(attr: int, value: int) -> None:
                data = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(
                    wintypes.HWND(hwnd), ctypes.c_uint(attr), ctypes.byref(data), ctypes.sizeof(data)
                )

            set_attr(20, 1)  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 2004+ / Win11)
            set_attr(19, 1)  # versi lama atribut yang sama (Win10 1809-1903)
            set_attr(35, colorref(PALETTE["BG_DEEP"]))  # DWMWA_CAPTION_COLOR (Win11)
            set_attr(36, colorref(PALETTE["WHITE"]))  # DWMWA_TEXT_COLOR (Win11)
            set_attr(34, colorref(PALETTE["BORDER"]))  # DWMWA_BORDER_COLOR (Win11)
        except Exception as e:  # noqa: BLE001 — kosmetik, jangan sampai bikin app gagal start
            logger.debug("Title bar styling dilewati: {}", e)

    # ---------- Dialogs ----------

    def _handle_open_developer_dashboard(self) -> None:
        # v1.7: dialog non-modal, reused kalau sudah terbuka (bukan
        # menumpuk instance baru tiap klik). DeveloperDashboard SUDAH
        # menerima self._developer_service yang sudah ada sejak awal
        # (dibuat di __init__ MainWindow) — TIDAK ada instance
        # DeveloperService kedua.
        if self._developer_dashboard is None:
            self._developer_dashboard = DeveloperDashboard(self._developer_service, parent=self)
        self._developer_dashboard.show()
        self._developer_dashboard.raise_()
        self._developer_dashboard.activateWindow()

    def _show_about(self) -> None:
        QMessageBox.information(
            self, "About", f"{APP_NAME} — AI Desktop Companion\nDitenagai oleh Gemini API."
        )

    def _show_version(self) -> None:
        QMessageBox.information(self, "Version", f"{APP_NAME} v{VERSION}")

    # ---------- Shutdown ----------

    def _perform_cleanup(self) -> None:
        """v3.1 Phase 6 — Diekstrak dari `closeEvent()` (SEBELUM v3.1, urutan
        ini HANYA ada di `closeEvent()`) supaya bisa DI-REUSE TOTAL oleh
        restart handler (`_handle_restart_requested`) di bawah — SATU urutan
        cleanup, DUA pemanggil (tutup normal & restart), TIDAK diduplikasi
        sama sekali (instruksi eksplisit Teacher: "Urutan cleanup existing
        harus direuse, bukan diduplikasi"). Isi method ini SAMA PERSIS
        dengan urutan `closeEvent()` sebelum v3.1 — nol perubahan urutan/
        logic, murni dipindah ke method sendiri."""
        self._autonomous_timer.stop()  # <-- v1.8: hentikan timer pengecekan otonom
        self._touch_revert_timer.stop()
        try:
            self._cancel_pending_action()  # v4.2: kartu yang belum dijawab = dibatalkan
        except Exception as e:  # noqa: BLE001 — penutupan tidak boleh gagal karena ini
            logger.warning("Pembatalan aksi menunggu saat menutup gagal: {}", e)
        # v4.1: batas sesi — catat episode (dibatasi CROSS_SESSION_SUMMARY_
        # TIMEOUT_SECONDS; LLM offline -> ringkasan deterministik seketika).
        # Dipakai bersama oleh tutup normal & restart karena lewat method ini.
        try:
            self._companion.finalize_session()
        except Exception as e:  # noqa: BLE001 — penutupan tidak boleh gagal karena ini
            logger.warning("Finalisasi sesi saat menutup gagal: {}", e)
        self._avatar_window.shutdown()  # v4.8: hentikan timer idle panel & tutup window avatar
        self._avatar_worker.stop_avatar()  # <-- Menghentikan worker avatar sebelum keluar
        # v1.5.2 spec §34/§48: scheduler Auto Vision (kalau sedang jalan)
        # TIDAK BOLEH bertahan setelah aplikasi ditutup — shutdown() men-stop
        # thread-nya secara bersih (join dengan timeout).
        self._vision.shutdown()
        # v2.1: worker Memory Extraction (background, ai/memory_worker.py)
        # TIDAK BOLEH bertahan setelah aplikasi ditutup — pola yang SAMA
        # persis dengan self._vision.shutdown() di atas (join/wait dengan
        # batas waktu, tidak menggantung tanpa batas).
        self._companion.shutdown()
        # v1.7: pastikan QTimer polling Developer Dashboard (kalau sedang
        # terbuka) ikut berhenti — closeEvent dialog TIDAK otomatis
        # terpanggil hanya karena parent window ditutup.
        if self._developer_dashboard is not None:
            self._developer_dashboard.close()

    def closeEvent(self, event) -> None:
        self._perform_cleanup()
        logger.info("Application closed.")

    def _handle_restart_requested(self) -> None:
        """v3.1 Phase 6 (Language Model Change Auto-Restart).

        Dipanggil HANYA saat `SettingsPage.restart_requested` di-emit —
        yaitu HANYA ketika Apply benar-benar menyimpan perubahan provider/
        model (AI/Memory/Vision Provider), BUKAN untuk setiap perubahan
        Settings (mis. ganti API key saja TIDAK memicu ini — dipertahankan
        sesuai kode lama yang juga tidak pernah menganggap API key butuh
        restart). Lihat `ui/settings.py::_handle_apply` untuk titik emit.

        Urutan (persis kontrak spec v3.1 Phase 6):
        1. Beri tahu Teacher secara eksplisit (BUKAN silent, BUKAN terasa
           seperti crash) — modal, supaya Teacher sadar ini disengaja
           sebelum window tiba-tiba hilang.
        2. Reuse `_perform_cleanup()` — SAMA PERSIS urutan yang dipakai
           `closeEvent()`, TIDAK ditulis ulang. Konfigurasi (.env) SUDAH
           disimpan oleh `SettingsService` SEBELUM Signal ini di-emit
           (lihat `ui/settings.py`), jadi urutan "simpan dulu baru cleanup"
           dari spec sudah otomatis terpenuhi lewat urutan pemanggilan.
        3. `os.execv(sys.executable, [sys.executable] + sys.argv)` — pola
           restart-diri standar Python: MENGGANTI process image saat ini
           (bukan spawn child process), dijamin level-OS TIDAK ADA proses
           ganda/menggantung, TIDAK PERNAH butuh hardcoded path (selalu
           pakai interpreter & argumen yang SEDANG menjalankan aplikasi
           ini, di mesin manapun). Restart HANYA terpicu oleh aksi Teacher
           yang eksplisit (Apply) — tidak ada logic otomatis berulang,
           jadi tidak ada risiko restart loop.

        Kalau langkah 2/3 gagal (exception apa pun), Teacher diberi tahu
        jelas lewat QMessageBox kedua — TIDAK PERNAH silent fail sesuai
        larangan eksplisit spec v3.1 Phase 6."""
        try:
            QMessageBox.information(
                self,
                "Restarting Arona",
                "Language model updated.\nArona will restart to apply the new model.",
            )
            logger.info("Restart otomatis dipicu oleh perubahan provider/model di Settings.")
            self._perform_cleanup()
            logger.info("Cleanup selesai, menjalankan ulang aplikasi via os.execv().")
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as e:
            logger.error("Restart otomatis GAGAL: {}", e)
            QMessageBox.critical(
                self,
                "Restart Failed",
                f"Arona gagal restart otomatis setelah perubahan model.\n\n"
                f"Error: {e}\n\n"
                f"Silakan tutup dan jalankan ulang Arona secara manual "
                f"supaya model baru aktif.",
            )
        event.accept()