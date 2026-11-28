"""Calibration windows: test grid, kerf comb, focus ramp."""

from dataclasses import replace

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)

from simbrm.calibration.focus_ramp import RampError, RampReading, RampSpec
from simbrm.calibration.focus_ramp import check as check_ramp
from simbrm.calibration.kerf import KerfError, KerfSpec, Measurement
from simbrm.calibration.kerf import check as check_kerf
from simbrm.calibration.material_grid import MAX_CELLS_PER_SIDE, GridError, GridSpec, check
from simbrm.core.sheet import MIN_SIZE_MM, Sheet
from simbrm.texts import tr
from simbrm.ui.theme import ERROR_TEXT


def _number(low: float, high: float, value: float, suffix: str, decimals: int = 1):
    box = QDoubleSpinBox()
    box.setRange(low, high)
    box.setDecimals(decimals)
    box.setValue(value)
    box.setSuffix(suffix)
    return box


def _count(value: int) -> QSpinBox:
    box = QSpinBox()
    box.setRange(1, MAX_CELLS_PER_SIDE)
    box.setValue(value)
    return box


class GridDialog(QDialog):
    """Grid settings: speeds (columns), powers (rows), squares, position."""

    def __init__(
        self,
        area: tuple[float, float],
        parent: QWidget | None = None,
        recommended_speed: float | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Grille de test matériau"))
        default = GridSpec()
        if recommended_speed is not None:  # recommended cutting speed of the profile
            default = replace(default, speed_max=recommended_speed)
        form = QFormLayout(self)
        form.addRow(
            QLabel(tr("Vitesse : une colonne par valeur ; puissance : une ligne par valeur."))
        )
        self.speed_min = _number(1, 1000, default.speed_min, " mm/s")
        self.speed_max = _number(1, 1000, default.speed_max, " mm/s")
        self.speed_count = _count(default.speed_count)
        self.power_min = _number(1, 100, default.power_min, " %")
        self.power_max = _number(1, 100, default.power_max, " %")
        self.power_count = _count(default.power_count)
        self.cell = _number(1, 100, default.cell_mm, " mm")
        self.gap = _number(0, 50, default.gap_mm, " mm")
        self.x = _number(0, area[0], default.origin[0], " mm")
        self.y = _number(0, area[1], default.origin[1], " mm")
        for label, widget in (
            (tr("Vitesse minimale"), self.speed_min), (tr("Vitesse maximale"), self.speed_max),
            (tr("Nombre de vitesses"), self.speed_count),
            (tr("Puissance minimale"), self.power_min),
            (tr("Puissance maximale"), self.power_max),
            (tr("Nombre de puissances"), self.power_count),
            (tr("Côté d'un carré"), self.cell), (tr("Espace entre carrés"), self.gap),
            # Corner at the smallest x and y (top right on screen for the BRM).
            (tr("Coin de la grille, X"), self.x), (tr("Coin de la grille, Y"), self.y),
        ):  # fmt: skip
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {ERROR_TEXT}")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        form.addRow(buttons)
        self._area = area

    def accept(self) -> None:
        """Ok: closes only if the grid is possible; otherwise, the error is shown in red and
        the entered settings stay."""
        try:
            check(self.spec(), self._area)
        except GridError as error:
            self.error.setText(tr("Grille impossible : {error}", error=error))
            return
        super().accept()

    def spec(self) -> GridSpec:
        """The entered settings."""
        return GridSpec(
            speed_min=self.speed_min.value(),
            speed_max=self.speed_max.value(),
            speed_count=self.speed_count.value(),
            power_min=self.power_min.value(),
            power_max=self.power_max.value(),
            power_count=self.power_count.value(),
            cell_mm=self.cell.value(),
            gap_mm=self.gap.value(),
            origin=(self.x.value(), self.y.value()),
        )


class KerfDialog(QDialog):
    """Kerf comb settings: strips, cutting setting, position."""

    def __init__(self, area: tuple[float, float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Peigne de kerf"))
        default = KerfSpec()
        form = QFormLayout(self)
        form.addRow(
            QLabel(tr("Un rectangle découpé en bandes ; le pied à coulisse donne le kerf."))
        )
        self.pieces = QSpinBox()
        self.pieces.setRange(2, 50)
        self.pieces.setValue(default.pieces)
        self.piece = _number(1, 100, default.piece_mm, " mm")
        self.height = _number(1, 300, default.height_mm, " mm")
        self.speed = _number(1, 1000, default.speed, " mm/s")
        self.power = _number(1, 100, default.power, " %")
        self.x = _number(0, area[0], default.origin[0], " mm")
        self.y = _number(0, area[1], default.origin[1], " mm")
        for label, widget in (
            (tr("Nombre de bandes"), self.pieces), (tr("Largeur d'une bande"), self.piece),
            (tr("Longueur des bandes"), self.height), (tr("Vitesse"), self.speed),
            (tr("Puissance"), self.power), (tr("Coin du peigne, X"), self.x),
            (tr("Coin du peigne, Y"), self.y),
        ):  # fmt: skip
            form.addRow(label, widget)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {ERROR_TEXT}")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._area = area

    def spec(self) -> KerfSpec:
        """The entered settings."""
        return KerfSpec(
            pieces=self.pieces.value(),
            piece_mm=self.piece.value(),
            height_mm=self.height.value(),
            speed=self.speed.value(),
            power=self.power.value(),
            origin=(self.x.value(), self.y.value()),
        )

    def accept(self) -> None:
        """Ok: closes only if the comb is possible; otherwise, the error in red."""
        try:
            check_kerf(self.spec(), self._area)
        except KerfError as error:
            self.error.setText(tr("Peigne impossible : {error}", error=error))
            return
        super().accept()


class CaliperDialog(QDialog):
    """Virtual caliper: the reading, then the student computes the kerf and checks it. A
    single window, reused for each measurement."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Pied à coulisse"))
        self.spec: KerfSpec | None = None
        self.measurement: Measurement | None = None
        form = QFormLayout(self)
        self.reading = QLabel("")
        self.reading.setWordWrap(True)
        form.addRow(self.reading)
        self.answer = _number(0, 5, 0.0, " mm", decimals=3)
        form.addRow(tr("Votre kerf"), self.answer)
        self.verify_button = QPushButton(tr("Vérifier"))
        self.verify_button.clicked.connect(self.verify)
        form.addRow(self.verify_button)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        form.addRow(self.result_label)
        close = QPushButton(tr("Fermer"))
        close.clicked.connect(self.close)
        form.addRow(close)
        self.resize(560, 220)

    def show_reading(
        self, text: str, spec: KerfSpec | None = None, measurement: Measurement | None = None
    ) -> None:
        """Shows the reading (or why there is none) and prepares the check."""
        self.spec, self.measurement = spec, measurement
        self.reading.setText(text)
        self.result_label.setText("")
        can_verify = measurement is not None and measurement.kerf_mm is not None
        self.answer.setEnabled(can_verify)
        self.verify_button.setEnabled(can_verify)

    def verify(self) -> str:
        """Compares the entered kerf with the right result; shows the formula."""
        if self.measurement is None or self.spec is None:
            return ""
        text = self.measurement.check_answer(self.spec, self.answer.value())
        self.result_label.setText(text)
        return text


class RampDialog(QDialog):
    """Focus ramp settings: line, shim, engraving setting, position."""

    def __init__(self, area: tuple[float, float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Rampe de focale"))
        default = RampSpec()
        form = QFormLayout(self)
        intro = QLabel(
            tr(
                "Plaque inclinée : cale sous la FIN de la ligne (côté X+). Faites l'autofocus "
                "tête au MILIEU de la ligne, puis gravez la ligne le long de la pente."
            )
        )
        intro.setWordWrap(True)
        form.addRow(intro)
        self.length = _number(20, 500, default.length_mm, " mm")
        self.rise = _number(1, 30, default.rise_mm, " mm")
        self.speed = _number(1, 1000, default.speed, " mm/s")
        self.power = _number(1, 100, default.power, " %")
        self.x = _number(0, area[0], default.origin[0], " mm")
        self.y = _number(0, area[1], default.origin[1], " mm")
        for label, widget in (
            (tr("Longueur de la ligne"), self.length), (tr("Hauteur de la cale"), self.rise),
            (tr("Vitesse"), self.speed), (tr("Puissance"), self.power),
            (tr("Début de la ligne, X"), self.x), (tr("Début de la ligne, Y"), self.y),
        ):  # fmt: skip
            form.addRow(label, widget)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {ERROR_TEXT}")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._area = area

    def spec(self) -> RampSpec:
        """The entered settings."""
        return RampSpec(
            length_mm=self.length.value(),
            rise_mm=self.rise.value(),
            speed=self.speed.value(),
            power=self.power.value(),
            origin=(self.x.value(), self.y.value()),
        )

    def accept(self) -> None:
        """Ok: closes only if the ramp is possible; otherwise, the error in red."""
        try:
            check_ramp(self.spec(), self._area)
        except RampError as error:
            self.error.setText(tr("Rampe impossible : {error}", error=error))
            return
        super().accept()


class LoupeDialog(QDialog):
    """Virtual loupe on the engraved ramp: table of widths, then the student gives the focus
    offset and checks it. A single window, reused."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Loupe"))
        self.reading_data: RampReading | None = None
        form = QFormLayout(self)
        self.text = QPlainTextEdit()
        mono = QFont("Consolas")  # monospace: aligned columns (Windows)
        mono.setStyleHint(QFont.StyleHint.TypeWriter)  # otherwise, another monospace font
        self.text.setFont(mono)
        self.text.setReadOnly(True)
        form.addRow(self.text)
        self.answer = _number(-15, 15, 0.0, " mm", decimals=1)
        form.addRow(tr("Écart de mise au point"), self.answer)
        self.verify_button = QPushButton(tr("Vérifier"))
        self.verify_button.clicked.connect(self.verify)
        form.addRow(self.verify_button)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        form.addRow(self.result_label)
        close = QPushButton(tr("Fermer"))
        close.clicked.connect(self.close)
        form.addRow(close)
        self.resize(560, 460)

    def show_reading(self, text: str, reading: RampReading | None = None) -> None:
        """Shows the table (or why there is none)."""
        self.reading_data = reading
        self.text.setPlainText(text)
        self.result_label.setText("")
        self.answer.setValue(0.0)  # not the previous answer
        self.answer.setEnabled(reading is not None)
        self.verify_button.setEnabled(reading is not None)

    def verify(self) -> str:
        """Compares the entered offset with the right result."""
        if self.reading_data is None:
            return ""
        text = self.reading_data.check_answer(self.answer.value())
        self.result_label.setText(text)
        return text


class SheetDialog(QDialog):
    """Size and corner of the sheet placed on the bed."""

    def __init__(self, sheet: Sheet, area: tuple[float, float], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Plaque"))
        form = QFormLayout(self)
        name = sheet.label or sheet.material_id
        form.addRow(
            QLabel(
                tr(
                    "Matériau : {name}, {thickness:g} mm d'épaisseur.",
                    name=name, thickness=sheet.thickness,
                )
            )
        )
        self.width_box = _number(MIN_SIZE_MM, area[0], sheet.width, " mm")
        self.height_box = _number(MIN_SIZE_MM, area[1], sheet.height, " mm")
        self.x_box = _number(0, area[0], sheet.x, " mm")
        self.y_box = _number(0, area[1], sheet.y, " mm")
        for label, widget in (
            (tr("Largeur"), self.width_box), (tr("Hauteur"), self.height_box),
            (tr("Coin, X"), self.x_box), (tr("Coin, Y"), self.y_box),
        ):  # fmt: skip
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> tuple[float, float, float, float]:
        """(x, y, width, height) entered."""
        return (
            self.x_box.value(), self.y_box.value(), self.width_box.value(),
            self.height_box.value(),
        )  # fmt: skip
