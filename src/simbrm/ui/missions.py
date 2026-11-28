"""The "Missions" panel: choose a mission, start it, grade it.

- « Commencer » (start): the machine is reset as new, then put in the starting state of the
  mission (``missions.mission.prepare``); the instructions are shown.
- « Terminer et corriger » (finish and grade): the mission is graded on the machine state
  and on its log (``missions.mission.evaluate``); the score and the corrections are shown.

**Exam**: all the missions in a row, without help (the window removes the guided training,
the sheets, the log, the "before sending" checklist and the alerts of the error checker);
after each « Terminer et corriger », the « Mission suivante » (next mission) button starts
the next one (nothing chains by itself: a double click does not grade the following
mission); the scores are shown only at the end, with the overall score, written to the log.
A mission that cannot start counts 0.

Assumed: the student says when they have finished; no time limit; exam = all the missions
of the machine, in order.
"""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from simbrm.core.machine import Machine
from simbrm.missions.mission import (
    NO_RUN,
    Mission,
    MissionError,
    Score,
    evaluate,
    exam_score,
    prepare,
)
from simbrm.texts import tr


def assumed_note(mission: Mission, exam: bool = False) -> str:
    """The "assumed actions" line of a mission, or "" if there are none. In an exam, without
    the detail: it would give away the incident and the expected action."""
    if not mission.assumed:
        return ""
    if exam:
        return tr("Mission avec des gestes supposés, pas encore confirmés sur la BRM.\n\n")
    return tr("Gestes supposés (à confirmer sur la BRM) : {assumed}\n\n", assumed=mission.assumed)


class MissionPanel(QWidget):
    """Mission choice, instructions, score and corrections."""

    def __init__(
        self,
        machine: Machine,
        missions: list[Mission],
        on_started: Callable[[Mission], None],
        parent: QWidget | None = None,
        on_finished: Callable[[Mission, Score], None] | None = None,
        on_exam: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.machine = machine
        self.missions = missions
        self._on_started = on_started
        self._on_finished = on_finished
        self._on_exam = on_exam  # exam started (True) or ended (False): help removed
        self.exam: list[Mission] | None = None  # missions still to take, during an exam
        self.exam_results: list[tuple[Mission, Score]] = []
        self._exam_size = 0  # number of missions in the current exam
        self.current: Mission | None = None
        self.score: Score | None = None
        layout = QVBoxLayout(self)
        self.mission_box = QComboBox()
        # Width independent of the longest title (otherwise the column grows wider).
        self.mission_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.mission_box.setMinimumContentsLength(12)
        self.mission_box.setMinimumWidth(120)  # fixed minimum width, not that of the text
        for mission in missions:
            self.mission_box.addItem(mission.title, mission.id)
        layout.addWidget(self.mission_box)
        buttons = QHBoxLayout()
        self.start_button = QPushButton(tr("Commencer"))
        self.start_button.clicked.connect(self._start_clicked)
        self.finish_button = QPushButton(tr("Terminer et corriger"))
        self.finish_button.clicked.connect(self.finish)
        self.finish_button.setEnabled(False)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.finish_button)
        layout.addLayout(buttons)
        self.exam_button = QPushButton(tr("Examen (sans aide)"))
        self.exam_button.setToolTip(tr("Examen : les missions de l'examen à la suite, sans aide"))
        self.exam_button.clicked.connect(self.start_exam)
        layout.addWidget(self.exam_button)
        self.instructions = QLabel(tr("Choisir une mission, puis « Commencer »."))
        self.instructions.setWordWrap(True)
        self.instructions.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.instructions, 1)
        self.result_list = QListWidget()
        self.result_list.setWordWrap(True)
        layout.addWidget(self.result_list, 1)

    def selected(self) -> Mission:
        return self.missions[self.mission_box.currentIndex()]

    def _start_clicked(self) -> None:
        """« Commencer » (start), or « Mission suivante » (next mission) during an exam."""
        if self.exam is not None:
            self._next_exam_mission()
        else:
            self.start()

    def start(self) -> None:
        """Starts the chosen mission: machine prepared, instructions shown."""
        mission = self.selected()
        self.result_list.clear()
        try:
            prepare(mission, self.machine)
        except MissionError as error:
            self.current = None
            self.finish_button.setEnabled(False)
            self.instructions.setText(tr("Mission impossible à commencer : {error}", error=error))
            return
        self.current, self.score = mission, None
        self.instructions.setText(
            f"{mission.title}\n\n{assumed_note(mission)}{mission.instructions}"
        )
        self.finish_button.setEnabled(True)
        self.exam_button.setEnabled(False)  # no exam on top of a running mission
        self.mission_box.setEnabled(False)  # no change of mission halfway through
        self._on_started(mission)

    def shown_title(self, mission: Mission) -> str:
        """Title to show: neutral during an exam, otherwise the title."""
        if self.exam is not None:
            return mission.exam_title or mission.title
        return mission.title

    def start_exam(self) -> None:
        """Starts the exam: the exam missions (in_exam), in order, without help. The titles of
        the list become neutral: a title must not give the answer away."""
        # Exam missions only (in_exam: a short exam).
        self.exam, self.exam_results = [m for m in self.missions if m.in_exam], []
        self._exam_size = len(self.exam)
        for index, mission in enumerate(self.missions):
            self.mission_box.setItemText(index, mission.exam_title or mission.title)
        self.exam_button.setEnabled(False)
        self.start_button.setEnabled(False)
        if self._on_exam is not None:
            self._on_exam(True)
        self._next_exam_mission()

    def _next_exam_mission(self) -> None:
        """Starts the next exam mission; a mission that cannot start counts 0 and the exam
        goes on (or ends)."""
        assert self.exam is not None
        self.start_button.setEnabled(False)
        self.start_button.setText(tr("Commencer"))
        while self.exam:
            mission = self.exam.pop(0)
            self.mission_box.setCurrentIndex(self.missions.index(mission))
            self.start()
            if self.current is not None:
                number = len(self.exam_results) + 1
                # In an exam, the goal only (the step-by-step method would be the answer).
                goal = mission.exam_instructions or mission.instructions
                heading = tr(
                    "Examen, mission {number} / {count}", number=number, count=self._exam_size
                )
                self.instructions.setText(
                    f"{heading}\n\n"
                    f"{self.shown_title(mission)}\n\n{assumed_note(mission, True)}{goal}"
                )
                return
            self.exam_results.append((mission, Score(0, mission.total, ())))
        exam, total = self._end_exam()
        if self._on_finished is not None:
            self._on_finished(exam, total)

    def _end_exam(self) -> tuple[Mission, Score]:
        """End of the exam: overall score shown, help given back."""
        exam, score = exam_score(self.exam_results)
        self.exam = None
        for index, mission in enumerate(self.missions):  # titles restored after the exam
            self.mission_box.setItemText(index, mission.title)
        self.result_list.clear()
        self.result_list.addItem(
            tr("Examen : {points} / {total}", points=score.points, total=score.total)
        )
        for mission, result in self.exam_results:
            self.result_list.addItem(
                tr(
                    "• {title} : {points} / {total}",
                    title=mission.title, points=result.points, total=result.total,
                )
            )
        self.instructions.setText(tr("Examen terminé."))
        self.exam_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.start_button.setText(tr("Commencer"))
        if self._on_exam is not None:
            self._on_exam(False)
        return exam, score

    def abandon(self) -> None:
        """Abandons the current mission without grading it (the guided training starts):
        nothing is written to the log."""
        if self.current is None:
            return
        self.machine.chiller_fault_at = None  # scheduled fault: only during the mission
        self.current, self.score = None, None
        self.finish_button.setEnabled(False)
        self.mission_box.setEnabled(True)
        self.exam_button.setEnabled(self.exam is None)
        self.result_list.clear()
        self.instructions.setText(tr("Mission abandonnée : la formation guidée a commencé."))

    def finish(self) -> Score | None:
        """Grades the current mission; shows the score and the corrections."""
        if self.current is None:
            return None
        self.score = evaluate(self.current, self.machine)
        self.result_list.clear()
        self.result_list.addItem(
            tr("Score : {points} / {total}", points=self.score.points, total=self.score.total)
        )
        missed = [check for check in self.score.checks if not check.ok]
        for check in missed:
            # The student reads the correction; the technical detail is in the tooltip. For a
            # layer, the result obtained is worth reading (more or less energy?); without a
            # finished cut, the correction would mislead: we only say that one is missing.
            text = check.expected.correction
            if check.expected.kind in ("layer_outcome", "layer_setting"):
                text = (
                    tr(NO_RUN).capitalize() + "."
                    if check.detail in (NO_RUN, tr(NO_RUN))
                    else (f"{text} ({check.detail})")
                )
            item = QListWidgetItem(f"• {text}")
            if check.detail:
                item.setToolTip(check.detail)
            self.result_list.addItem(item)
        if not missed:
            self.result_list.addItem(tr("Tout est juste."))
        self.finish_button.setEnabled(False)
        self.mission_box.setEnabled(True)
        self.machine.chiller_fault_at = None  # scheduled fault: only during the mission
        if self._on_finished is not None:
            self._on_finished(self.current, self.score)
        score, mission = self.score, self.current
        self.current = None  # graded: a second "finish" does not grade it again
        if self.exam is None:
            self.exam_button.setEnabled(True)
            return score
        self.exam_results.append((mission, score))
        self.result_list.clear()  # exam: the scores are shown only at the end
        self.mission_box.setEnabled(False)
        if self.exam:
            self.result_list.addItem(tr("Mission corrigée (score à la fin de l'examen)."))
            self.start_button.setText(tr("Mission suivante"))
            self.start_button.setEnabled(True)
        else:
            exam, total = self._end_exam()
            if self._on_finished is not None:
                self._on_finished(exam, total)  # the overall score, in the log too
        return score

    def interrupted_exam(self) -> tuple[Mission, Score] | None:
        """Exam stopped before the end (window closed): its score with the missions done,
        the others at 0; None if no exam is running."""
        if self.exam is None:
            return None
        results = list(self.exam_results)
        if self.current is not None:
            results.append((self.current, Score(0, self.current.total, ())))
        results += [(m, Score(0, m.total, ())) for m in self.exam]
        return exam_score(results, interrupted=True)
