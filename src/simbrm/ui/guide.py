"""The "Formation guidée" (guided training) panel: the steps of the Fab Lab procedure, the
current one emphasised, and the controls to use highlighted in the window.

The panel does not know the window: it asks it to prepare the machine (``on_started``)
and to highlight controls (``highlight``, a list of names from ``missions/guide.py``).
"""

from collections.abc import Callable

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from simbrm.core.machine import Machine
from simbrm.missions.guide import Guide, GuideProgress
from simbrm.missions.mission import Mission, MissionError, prepare
from simbrm.texts import tr

# Bright blue: visible on the green, red, orange and yellow keys of the panel (the former
# orange was confused with the orange arrows).
HIGHLIGHT_COLOR = QColor("#1e88e5")
DONE_MARK, CURRENT_MARK, TODO_MARK = "✓", "▶", "·"


def set_highlight(widget: QWidget, on: bool) -> None:
    """Glow around an element of the window (key, button, list); a graphics effect rather
    than a style sheet, so as not to override the element's own style."""
    if on:
        glow = QGraphicsDropShadowEffect(widget)
        glow.setColor(HIGHLIGHT_COLOR)
        glow.setBlurRadius(28)
        glow.setOffset(0, 0)
        widget.setGraphicsEffect(glow)
    elif isinstance(widget.graphicsEffect(), QGraphicsDropShadowEffect):
        widget.setGraphicsEffect(None)


class GuidePanel(QWidget):
    """Steps of the guided training, with "Commencer" (start) and the current step."""

    def __init__(
        self,
        machine: Machine,
        guide: Guide,
        on_started: Callable[[Mission], None],
        highlight: Callable[[tuple[str, ...]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.guide = guide
        self.mission = guide.as_mission()  # training start, recognised by the window
        self.machine = machine
        self.progress = GuideProgress(guide, machine)
        self.active = False
        self._on_started = on_started
        self._highlight = highlight
        layout = QVBoxLayout(self)
        title = QLabel(tr("{title}\nSource : {source}", title=guide.title, source=guide.source))
        title.setWordWrap(True)
        layout.addWidget(title)
        self.start_button = QPushButton(tr("Commencer la formation"))
        self.start_button.setToolTip(
            tr("Remet la machine hors tension, puis guide chaque geste de la procédure du Fab Lab")
        )
        self.start_button.clicked.connect(self.start)
        layout.addWidget(self.start_button)
        self.current_label = QLabel(tr("Cliquer sur « Commencer la formation »."))
        self.current_label.setWordWrap(True)
        bold = QFont(self.current_label.font())
        bold.setBold(True)
        self.current_label.setFont(bold)
        layout.addWidget(self.current_label)
        self.step_list = QListWidget()
        self.step_list.setWordWrap(True)
        for step in guide.steps:
            item = QListWidgetItem(f"{TODO_MARK} {step.text}")
            item.setToolTip(tr("Source : {source}", source=step.source))
            self.step_list.addItem(item)
        layout.addWidget(self.step_list, 1)

    def start(self) -> None:
        """Prepares the machine as at the start of the training and goes back to step one."""
        mission = self.mission
        try:
            prepare(mission, self.machine)
        except MissionError as error:
            self.current_label.setText(
                tr("Formation impossible à commencer : {error}", error=error)
            )
            return
        self.active = True
        self.progress.restart()
        self._on_started(mission)
        self.refresh(force=True)

    def lines(self) -> list[str]:
        """Texts of the step list (tests)."""
        return [self.step_list.item(i).text() for i in range(self.step_list.count())]

    def refresh(self, force: bool = False) -> None:
        """Moves past the steps that are done; updates the list and the highlighting."""
        if not self.active:
            return
        if not self.progress.update() and not force:
            return
        for index, step in enumerate(self.guide.steps):
            mark = (
                DONE_MARK if index < self.progress.done
                else CURRENT_MARK if index == self.progress.done else TODO_MARK
            )  # fmt: skip
            item = self.step_list.item(index)
            item.setText(f"{mark} {step.text}")
            font = item.font()
            font.setBold(index == self.progress.done)
            item.setFont(font)
        step = self.progress.current
        if step is None:
            self.current_label.setText(tr("Formation terminée : toutes les étapes sont faites."))
            self._highlight(())
            return
        number = self.progress.done + 1
        self.current_label.setText(
            tr(
                "Étape {number} / {count} : {text}",
                number=number, count=len(self.guide.steps), text=step.text,
            )
        )
        self.step_list.scrollToItem(self.step_list.item(self.progress.done))
        self.step_list.setCurrentRow(self.progress.done)
        self._highlight(step.targets)

    def stop(self) -> None:
        """Stops guiding (a mission starts, for example): nothing is highlighted any more."""
        self.active = False
        self._highlight(())
        self.current_label.setText(tr("Cliquer sur « Commencer la formation »."))
        self.step_list.clearSelection()
        for index, step in enumerate(self.guide.steps):
            self.step_list.item(index).setText(f"{TODO_MARK} {step.text}")
            font = self.step_list.item(index).font()
            font.setBold(False)
            self.step_list.item(index).setFont(font)
