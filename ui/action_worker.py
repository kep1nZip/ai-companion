from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ai.companion import Companion
from automation import ActionExecutionResult, ActionProposal
from config.logger import logger


class ActionWorker(QThread):
    """v4.2 — Menjalankan aksi desktop yang SUDAH disetujui Teacher di
    background thread (perintah baca-saja bisa memakan hingga timeout). GUI
    tidak menyentuh OS: worker hanya memanggil `Companion.execute_approved_action`
    dan meneruskan hasilnya sebagai Signal."""

    finished_action = Signal(object)  # ActionExecutionResult

    def __init__(self, companion: Companion, proposal: ActionProposal):
        super().__init__()
        self._companion = companion
        self._proposal = proposal

    def run(self) -> None:
        try:
            result = self._companion.execute_approved_action(self._proposal)
        except Exception as e:  # noqa: BLE001 — jaring pengaman: GUI tidak boleh macet
            logger.exception("ActionWorker: error tak terduga: {}", e)
            result = ActionExecutionResult(False, self._proposal.action_type, f"Gagal menjalankan aksi: {e}")
        self.finished_action.emit(result)