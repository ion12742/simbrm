"""Error checker, "before sending" checklist, cards, materials and session report in
English. The catalogue is ``locale/en.yaml``; the machine files have ``{fr, en}`` fields;
conftest switches back to French after each test."""

from datetime import datetime, timedelta

import yaml

from helpers import BRM
from simbrm.checks.before_sending import before_sending
from simbrm.checks.rules import Severity, run_checks
from simbrm.core.job import Layer
from simbrm.core.machine import Machine
from simbrm.core.profile import MACHINES_DIR
from simbrm.help.cards import machine_cards
from simbrm.sim.material_model import MATERIALS_FILE, Outcome, load_materials
from simbrm.storage.journal import Journal
from simbrm.storage.report import session_report
from simbrm.texts import set_language, tr


def test_rule_finding_in_english():
    set_language("en")
    machine = Machine(BRM)
    machine.power_on()
    (finding,) = run_checks(machine)
    assert finding.severity is Severity.BLOCKING and tr(finding.severity.value) == "blocking"
    assert finding.message == "homing is not done"
    assert finding.fix == "Press Reset, then Enter (Fab Lab procedure)."
    assert finding.source == "[FL] fab lab training guide §4; emergency stop: [M p.35-43]"


def test_checklist_item_in_english():
    set_language("en")
    machine = Machine(BRM)
    machine.power_on()
    items = before_sending(machine)
    assert items[0].text() == "✗ Start From = Absolute Coords: no job received"
    assert items[1].label == "Min Power not changed"  # LightBurn vocabulary


def test_card_in_english():
    set_language("en")
    speed = {card.id: card for card in machine_cards("brm_pro_1300")}["speed"]
    assert (speed.english, speed.french) == ("Speed", "speed of the head (mm/s)")
    assert speed.source == "[FL] §4; [M p.32-33]; formula: simulator model (assumed)"
    text = speed.text()
    assert text.startswith("Speed — speed of the head (mm/s)\n\nIn LightBurn: “Cuts / Layers”")
    assert "\n\nEffect: Speed of the head" in text and "\n\nSource: [FL] §4;" in text


def test_material_labels_in_english():
    set_language("en")
    labels = {m.id: m.label for m in load_materials().values()}
    assert labels["plywood_3_5"] == "plywood 3.5 mm"
    assert labels["abs_engraving"] == "ABS engraving sheet, assumed thickness 1.5 mm"


def test_session_report_in_english(tmp_path):
    set_language("en")
    start = datetime.now() - timedelta(minutes=1)
    journal = Journal(tmp_path / "j.sqlite")
    journal.record_cuts("a.rd", "plywood_3_5", [Layer(0, speed=40, power_max=95)], True,
                        [Outcome.THROUGH], air=False)  # fmt: skip
    page = session_report(journal, start)
    journal.close()
    assert "<html lang='en'>" in page and "<title>Session report</title>" in page
    assert "<h1>Session report — BRM simulator</h1>" in page
    assert "<h2>Errors (actions refused by the machine)</h2>" in page
    assert "<th>Material</th>" in page and "<td>plywood 3.5 mm</td>" in page
    assert "<td>yes</td>" in page and "<span class='ko'>no</span>" in page  # autofocus, air
    assert "cut through" in page and "(none)" in page


def test_every_two_language_field_has_both_texts():
    cards = yaml.safe_load((MACHINES_DIR / "brm_pro_1300" / "cards.yaml").read_text("utf-8"))
    materials = yaml.safe_load(MATERIALS_FILE.read_text(encoding="utf-8"))
    fields = [v for card in cards["cards"] for v in card.values() if isinstance(v, dict)]
    fields += [m["name"] for m in materials["materials"] if isinstance(m["name"], dict)]
    assert len(fields) >= 40
    for field in fields:
        assert set(field) == {"fr", "en"}, field
        assert all(isinstance(text, str) and text.strip() for text in field.values()), field
