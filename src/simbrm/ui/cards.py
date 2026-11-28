"""The "Fiches des paramètres" (parameter sheets) window: the list of sheets on the left, the
chosen sheet on the right (English and French name, place in LightBurn, effect, source)."""

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from simbrm.help.cards import Card
from simbrm.texts import tr


class CardsDialog(QDialog):
    """The sheets, read one at a time; ``select`` shows a given sheet (context help)."""

    def __init__(self, cards: list[Card], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cards = cards
        self.setWindowTitle(tr("Fiches des paramètres"))
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.card_list = QListWidget()
        for card in cards:
            self.card_list.addItem(f"{card.english} — {card.french}")
        self.card_list.setMaximumWidth(280)
        self.card_list.currentRowChanged.connect(self._show)
        row.addWidget(self.card_list)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        row.addWidget(self.text, 1)
        layout.addLayout(row)
        close = QPushButton(tr("Fermer"))
        close.clicked.connect(self.close)
        layout.addWidget(close)
        self.resize(820, 420)
        if cards:
            self.card_list.setCurrentRow(0)

    def _show(self, row: int) -> None:
        self.text.setPlainText(self.cards[row].text() if 0 <= row < len(self.cards) else "")

    def select(self, card_id: str) -> bool:
        """Shows the sheet ``card_id``; False if it does not exist."""
        for row, card in enumerate(self.cards):
            if card.id == card_id:
                self.card_list.setCurrentRow(row)
                return True
        return False

    def current_text(self) -> str:
        """Text of the displayed sheet (tests)."""
        return self.text.toPlainText()
