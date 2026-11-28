"""The "Avant d'envoyer" (before sending) panel: the Fab Lab checklist, checked on the job
received (``checks/before_sending.py``). Double-click on an item: its sheet."""

from collections.abc import Callable

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from simbrm.checks.before_sending import Item, Status, before_sending
from simbrm.core.machine import Machine
from simbrm.texts import tr
from simbrm.ui.theme import WARNING_TEXT

STATUS_COLORS = {Status.OK: QColor("#2e7d32"), Status.TODO: QColor("#c62828"),
                 Status.CHECK: QColor(WARNING_TEXT)}  # fmt: skip


class ChecklistPanel(QWidget):
    """The five "before sending" items, updated with the machine."""

    def __init__(
        self,
        machine: Machine,
        show_card: Callable[[str], object] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.machine = machine
        self._show_card = show_card
        self.items: list[Item] = []
        layout = QVBoxLayout(self)
        intro = QLabel(
            tr(
                "Avant d'envoyer un travail (guide du Fab Lab). ✓ fait, ✗ à faire, ? à vérifier "
                "dans LightBurn. Double-clic : la fiche du point."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.item_list = QListWidget()
        self.item_list.setWordWrap(True)
        self.item_list.itemDoubleClicked.connect(self._open_card)
        layout.addWidget(self.item_list, 1)
        self.refresh()

    def lines(self) -> list[str]:
        """Texts of the list (tests)."""
        return [self.item_list.item(i).text() for i in range(self.item_list.count())]

    def refresh(self) -> None:
        """Recomputes the items; redraws the list only if it has changed."""
        items = before_sending(self.machine)
        if items == self.items:
            return
        self.items = items
        self.item_list.clear()
        for item in items:
            row = QListWidgetItem(item.text())
            row.setForeground(STATUS_COLORS[item.status])
            self.item_list.addItem(row)

    def _open_card(self, row: QListWidgetItem) -> None:
        index = self.item_list.row(row)
        if self._show_card is not None and 0 <= index < len(self.items):
            self._show_card(self.items[index].card)
