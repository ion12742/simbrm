"""Tests of the coloured table of the test grid and of grouped arrow presses."""

from simbrm.calibration.material_grid import GridSpec
from simbrm.core.machine import Action, MachineState
from simbrm.missions.mission import Score, machine_missions
from simbrm.storage.journal import Journal, group_repeats
from simbrm.ui.results import OUTCOME_COLORS
from simbrm.ui.theme import contrast_ratio


def _jog(dx="10", ok=True) -> Action:
    return Action("jog", (dx, "0"), ok, "" if ok else "refus", "READY")


def test_repeated_arrow_presses_are_grouped():
    press = Action("press_reset", (), True, "", "AWAIT_ENTER")
    actions = [press, _jog(), _jog(), _jog(), _jog("-10"), _jog(), _jog(ok=False), _jog()]
    grouped = group_repeats(actions)
    assert [(a.name, a.args) for a in grouped] == [
        ("press_reset", ()),
        ("jog", ("10", "0", "×3")),
        ("jog", ("-10", "0")),  # a single one: no count
        ("jog", ("10", "0")),
        ("jog", ("10", "0")),  # refused: never grouped
        ("jog", ("10", "0")),
    ]
    assert grouped[1].matches("jog 10 0") and grouped[5].ok is not False
    assert group_repeats([]) == []


def test_journal_keeps_the_grouped_presses(tmp_path):
    journal = Journal(tmp_path / "j.sqlite")
    mission = machine_missions("brm_pro_1300")[0]
    run = journal.record_mission(mission, Score(0, 15, ()), [_jog()] * 12, mission_start())
    assert [(a.name, a.args) for a in journal.actions(run)] == [("jog", ("10", "0", "×12"))]
    journal.close()


def mission_start():
    from datetime import datetime

    return datetime.now()


def test_grid_results_are_a_colored_table(app):
    from simbrm.__main__ import build_window

    window = build_window(None)
    results = window.results
    box = results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    for key in ("reset", "enter"):
        window.panel.press(key)
    spec = GridSpec(speed_min=10, speed_max=60, speed_count=3, power_min=20, power_max=100,
                    power_count=2)  # fmt: skip
    assert window.make_material_grid(spec) == ""
    assert results.grid_table.isVisibleTo(results) and not results.result_list.isVisibleTo(results)
    table = results.grid_table
    assert (table.rowCount(), table.columnCount()) == (2, 3)
    assert table.horizontalHeaderItem(0).text() == "10 mm/s"
    assert table.verticalHeaderItem(1).text() == "100 %"
    assert all(table.item(r, c).text() == "" for r in range(2) for c in range(3))  # nothing cut
    window.machine.jog(40, 40)
    window.panel.press("focus")
    window.panel.press("enter")
    window.panel.press("start_pause")
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()
    cells = {(r, c): table.item(r, c) for r in range(2) for c in range(3)}
    assert all(item.text() for item in cells.values())  # every square has its result
    slow_strong = cells[(1, 0)]  # 10 mm/s, 100 %: the most energy
    assert slow_strong.text() == "brûlé"
    burnt = next(o for o in OUTCOME_COLORS if o.name == "BURNT")
    assert slow_strong.background().color() == OUTCOME_COLORS[burnt]
    window.show_job(window.machine.job.shifted(0, 0))  # another job: the list comes back
    assert results.result_list.isVisibleTo(results) and not results.grid_table.isVisibleTo(results)
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


# --- Edge cases -------------------------------------------------------------------------------


def test_only_identical_presses_are_grouped_and_the_last_state_is_kept():
    first = Action("jog", ("10", "0", "100"), True, "", "READY")
    second = Action("jog", ("10", "0"), True, "", "READY")
    assert len(group_repeats([first, second, second])) == 2  # different parameters
    down = Action("jog_z", ("down",), True, "", "READY")
    blocked = Action("jog_z", ("blocked",), True, "", "READY")
    later = Action("jog_z", ("down",), True, "", "JOGGING")
    grouped = group_repeats([down, later, blocked])
    assert [(a.args, a.state) for a in grouped] == [
        (("down", "×2"), "JOGGING"),  # "after" state: the one of the last press
        (("blocked",), "READY"),
    ]


def _grid_window():
    from simbrm.__main__ import build_window

    window = build_window(None)
    for key in ("reset", "enter"):
        window.panel.press(key)
    spec = GridSpec(speed_min=10, speed_max=60, speed_count=3, power_min=20, power_max=100,
                    power_count=2)  # fmt: skip
    assert window.make_material_grid(spec) == ""
    return window


def _cut(window) -> None:
    window.panel.press("start_pause")  # without autofocus
    while window.machine.state is MachineState.RUNNING:
        window.clock.advance(1.0)
    window.refresh()


def test_without_material_the_list_says_what_to_do(app):
    window = _grid_window()
    results = window.results
    assert results.result_list.isVisibleTo(results) and not results.grid_table.isVisibleTo(results)
    assert results.result_list.item(0).text() == "Choisir un matériau avant de couper."
    box = results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    assert results.grid_table.isVisibleTo(results)
    box.setCurrentIndex(0)  # "no material": no stale table any more
    assert not results.grid_table.isVisibleTo(results)
    window.close()


def test_autofocus_note_stays_visible_and_orange_cells_are_readable(app):
    window = _grid_window()
    results = window.results
    box = results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    _cut(window)
    assert results.grid_note.isVisibleTo(results)
    assert "Autofocus non fait" in results.grid_note.text()
    cell = results.grid_table.item(0, 0)
    assert cell.text() == "pas"  # without autofocus, nothing cuts through
    # Text readable on the cell colour (contrast of at least 4.5 to 1).
    assert contrast_ratio(cell.foreground().color(), cell.background().color()) >= 4.5
    window.clock.advance(window.machine.extraction_left + 1)
    window.close()


def test_a_changed_square_brings_the_list_back(app):
    window = _grid_window()
    results = window.results
    box = results.material_box
    box.setCurrentIndex(box.findData("plywood_3_5"))
    window.machine.job.layer(0).speed = 55  # set on the panel: the header would be wrong
    results.refresh()
    assert results.result_list.isVisibleTo(results)
    assert not results.grid_table.isVisibleTo(results)
    window.close()
