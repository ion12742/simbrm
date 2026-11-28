"""Tests of the error checker: one rule = at least one test."""

from dataclasses import replace

import pytest

from helpers import BRM
from helpers import square_job as _square_job
from simbrm.checks.rules import RULES, Severity, run_checks
from simbrm.core.job import Job, Segment
from simbrm.core.machine import Machine


def _ready(job=None, profile=BRM, focus=True):
    """Machine ready, homing and autofocus done, job loaded: no finding expected."""
    machine = Machine(profile)
    machine.power_on()
    machine.press_reset()
    machine.press_enter()
    if focus:
        machine.jog_z(-10)
        machine.press_focus()
        machine.press_enter()
    machine.load_job(job or _square_job())
    return machine


def _ids(machine):
    return [finding.rule_id for finding in run_checks(machine)]


def test_every_rule_is_complete():
    """Unique id, severity, why, how to fix and source for each rule."""
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))
    for rule in RULES:
        assert isinstance(rule.severity, Severity)
        assert rule.why.strip() and rule.fix.strip() and rule.source.strip()


def test_good_set_up_gives_no_finding():
    assert _ids(_ready()) == []


def test_machine_off_gives_no_finding():
    assert _ids(Machine(BRM)) == []


def test_homing_not_done():
    machine = Machine(BRM)
    machine.power_on()
    (finding,) = run_checks(machine)
    assert finding.rule_id == "homing"
    assert finding.severity is Severity.BLOCKING
    assert "Reset, puis sur Enter" in finding.fix


def test_autofocus_not_done():
    findings = run_checks(_ready(focus=False))
    assert [f.rule_id for f in findings] == ["autofocus"]
    assert "Focus et Enter" in findings[0].fix


def test_extractor_off():
    machine = _ready()
    machine.set_peripheral("extractor", False)
    assert _ids(machine) == ["extractor"]


def test_job_out_of_area():
    job = Job()
    job.add_segment(0, Segment(1200, 100, 1400, 100, laser_on=True))
    job.layer(0).speed = 20
    findings = run_checks(_ready(job))
    assert [f.rule_id for f in findings] == ["out_of_area"]
    assert "1400" in findings[0].message


def test_cut_speed_above_the_advice():
    job = _square_job()
    job.layer(0).speed = 80
    findings = run_checks(_ready(job))
    assert [f.rule_id for f in findings] == ["cut_speed"]
    assert findings[0].severity is Severity.WARNING
    assert "80 mm/s > 60 mm/s" in findings[0].message
    job.layer(0).speed = 60  # exactly the limit: nothing
    assert "cut_speed" not in _ids(_ready(job))


def test_power_min_rule_is_inactive_without_the_fab_lab_value():
    """Provisional: the Fab Lab value is not known, the rule says nothing."""
    assert BRM.fab_lab_power_min is None
    job = _square_job()
    job.layer(0).power_min = 37
    assert "power_min" not in _ids(_ready(job))


def test_power_min_differs_from_the_fab_lab_value():
    profile = replace(BRM, fab_lab_power_min=60.0)
    assert "power_min" not in _ids(_ready(_square_job(), profile=profile))  # 60.001 ≈ 60
    profile = replace(BRM, fab_lab_power_min=10.0)
    job = _square_job()  # Power Min 60 % in the sample
    findings = run_checks(_ready(job, profile=profile))
    assert [f.rule_id for f in findings] == ["power_min"]
    assert "60.0 % au lieu de 10.0 %" in findings[0].message


def test_layer_without_output():
    job = _square_job()
    job.layer(5)  # layer declared, without a path
    findings = run_checks(_ready(job))
    assert [f.rule_id for f in findings] == ["layer_without_cut"]
    assert findings[0].severity is Severity.INFO


def test_findings_are_sorted_most_serious_first():
    job = _square_job()
    job.layer(0).speed = 80
    job.layer(5)
    machine = _ready(job, focus=False)
    severities = [f.severity for f in run_checks(machine)]
    assert severities == [Severity.BLOCKING, Severity.WARNING, Severity.INFO]


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_each_rule_cites_a_source(rule):
    assert rule.source.startswith(("[FL]", "[SIM]", "[M", "Manuel"))


def test_homing_in_alarm_and_after_emergency_stop():
    machine = _ready()
    machine.jog(-5, 0)  # out-of-area alarm
    assert "homing" in _ids(machine)
    machine = _ready()
    machine.press_emergency_stop()
    finding = next(f for f in run_checks(machine) if f.rule_id == "homing")
    assert "déverrouiller" in finding.message


def test_autofocus_message_after_home_only():
    machine = _ready()
    machine.press_emergency_stop()
    machine.release_emergency_stop()
    machine.press_power_button()
    machine.press_enter()
    machine.press_home()
    machine.press_enter()
    finding = next(f for f in run_checks(machine) if f.rule_id == "autofocus")
    assert "position du lit inconnue" in finding.message


def test_travel_out_of_area_gives_one_finding():
    job = _square_job()
    job.add_segment(0, Segment(150, 100, 1400, 100, laser_on=False))
    findings = [f for f in run_checks(_ready(job)) if f.rule_id == "out_of_area"]
    assert len(findings) == 1
    assert "1400" in findings[0].message


def test_fill_layer_is_not_checked_for_cut_speed():
    from simbrm.core.job import CutMode

    job = _square_job()
    job.layer(0).speed = 300
    job.layer(0).mode = CutMode.FILL
    assert "cut_speed" not in _ids(_ready(job))


def test_power_min_ignores_travel_only_layers():
    profile = replace(BRM, fab_lab_power_min=60.0)
    job = _square_job()
    job.add_segment(3, Segment(10, 10, 20, 10, laser_on=False))
    assert "power_min" not in _ids(_ready(job, profile=profile))


def test_power_min_only_for_ruida_jobs():
    """G-code has no Power Min, so the rule does not apply to it (assumed)."""
    from simbrm.inputs.gcode import job_from_gcode

    profile = replace(BRM, fab_lab_power_min=10.0)
    gcode = job_from_gcode("G0 X100 Y100\nM3 S600 F1200\nG1 X150\nM5\n")
    assert gcode.source == "gcode"
    assert "power_min" not in _ids(_ready(gcode, profile=profile))
    ruida = _square_job()
    assert ruida.source == "ruida"
    assert "power_min" in _ids(_ready(ruida, profile=profile))
