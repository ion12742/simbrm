"""Tests that the window fits on the target screens: nothing is cut off or overlaps.

Target screens: laptop with 1536 × 912 usable (1920 × 1200 at 125 %), external screen with
1920 × 1032 usable; plus a small screen, 1280 × 720.
"""

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QScrollArea, QWidget

SIZES = [(1536, 912), (1920, 1032), (1280, 720)]


def _shown(app, size):
    from simbrm.__main__ import build_window

    window = build_window(None)
    window.resize(*size)
    window.show()
    app.processEvents()
    return window


def _in_scroll_area(widget: QWidget) -> bool:
    """True if the widget is inside a scroll area (it may then leave the view)."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            return True
        parent = parent.parentWidget()
    return False


def _rect_in_window(widget: QWidget, window: QWidget) -> QRect:
    return QRect(widget.mapTo(window, widget.rect().topLeft()), widget.size())


@pytest.mark.parametrize("size", SIZES)
def test_window_keeps_the_screen_size(app, size):
    """The observed defect: the window did not shrink below 2170 × 1004, so the bottom was
    hidden."""
    window = _shown(app, size)
    assert window.size().toTuple() == size
    assert window.minimumSizeHint().width() <= size[0]
    assert window.minimumSizeHint().height() <= size[1]
    window.close()


@pytest.mark.parametrize("size", SIZES)
def test_every_visible_widget_fits_in_the_window(app, size):
    window = _shown(app, size)
    area = window.rect()
    outside = [
        (type(w).__name__, w.objectName(), _rect_in_window(w, window).getRect())
        for w in window.findChildren(QWidget)
        if w.isVisible() and not w.isWindow() and not _in_scroll_area(w)
        and not area.contains(_rect_in_window(w, window))
    ]  # fmt: skip
    window.close()
    assert outside == []


@pytest.mark.parametrize("size", SIZES)
def test_no_visible_widget_covers_a_sibling(app, size):
    """Two sibling widgets (same parent) never overlap (geometries compared)."""
    window = _shown(app, size)
    overlaps = []
    for parent in [window, *window.findChildren(QWidget)]:
        children = [
            c for c in parent.findChildren(QWidget, options=_direct())
            if c.isVisible() and not c.isWindow()
        ]  # fmt: skip
        for i, a in enumerate(children):
            for b in children[i + 1:]:
                common = a.geometry().intersected(b.geometry())
                if common.width() > 1 and common.height() > 1:
                    overlaps.append((type(parent).__name__, type(a).__name__,
                                     type(b).__name__))  # fmt: skip
    window.close()
    assert overlaps == []


def _direct():
    from PySide6.QtCore import Qt

    return Qt.FindChildOption.FindDirectChildrenOnly


@pytest.mark.parametrize("size", SIZES)
def test_machine_panel_is_shown_whole(app, size):
    """The panel (screen and keys) keeps its size and is fully visible, without scrolling."""
    window = _shown(app, size)
    area = window.right.widget(0)
    assert not area.horizontalScrollBar().isVisible()
    assert not area.verticalScrollBar().isVisible()
    viewport = QRect(area.viewport().mapTo(window, area.viewport().rect().topLeft()),
                     area.viewport().size())  # fmt: skip
    assert viewport.contains(_rect_in_window(window.panel, window))
    window.close()


def test_lower_right_column_scrolls_instead_of_being_cut(app):
    """Small screen: side panel, peripherals and checks scroll below the panel."""
    window = _shown(app, (1280, 720))
    area = window.right.widget(1)
    assert isinstance(area, QScrollArea)
    assert area.widget().height() > area.viewport().height()  # too tall: it scrolls
    assert area.verticalScrollBar().isVisible()
    window.close()


def test_long_texts_wrap(app):
    window = _shown(app, (1536, 912))
    assert window.panel.side.ammeters.wordWrap()
    assert window.missions.instructions.wordWrap()
    assert window.missions.minimumSizeHint().width() < 300  # mission list included
    window.close()


def test_fit_to_screen_uses_the_usable_area(app, monkeypatch):
    """At launch, the window takes the usable area of its screen, frame included."""
    window = _shown(app, (1200, 800))

    class FakeScreen:
        @staticmethod
        def availableGeometry():
            return QRect(0, 0, 1536, 912)

    monkeypatch.setattr(window, "screen", lambda: FakeScreen())
    window.fit_to_screen()
    app.processEvents()
    assert QRect(0, 0, 1536, 912).contains(window.frameGeometry())
    assert window.width() >= 1536 - 20 and window.height() >= 912 - 60
    window.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_three_left_tabs_stay_visible(app, size):
    window = _shown(app, size)
    bar = window.left_tabs.tabBar()
    for index in range(bar.count()):
        assert bar.rect().contains(bar.tabRect(index)), bar.tabText(index)
    window.close()


def test_highlighted_control_is_scrolled_into_view(app):
    """Guided training: the highlighted control, inside a scroll area, is scrolled into view."""
    window = _shown(app, (1536, 912))
    box = window.results.material_box
    area = window.right.widget(1)
    window.highlight(("material",))
    app.processEvents()
    top_left = box.mapTo(area.viewport(), box.rect().topLeft())
    assert area.viewport().rect().contains(QRect(top_left, box.size()))
    window.close()


@pytest.mark.parametrize("size", SIZES)
def test_no_child_spills_out_of_its_parent(app, size):
    """A widget does not spill out of its parent (except the content of a scroll area)."""
    window = _shown(app, size)
    spills = []
    for widget in window.findChildren(QWidget):
        parent = widget.parentWidget()
        if not widget.isVisible() or widget.isWindow() or parent is None:
            continue
        if isinstance(parent.parentWidget(), QScrollArea):
            continue  # content of a scroll area: it may go beyond its view
        geometry = widget.geometry()
        if not parent.rect().adjusted(-1, -1, 1, 1).contains(geometry):
            spills.append((type(parent).__name__, type(widget).__name__, geometry.getRect()))
    window.close()
    assert spills == []
