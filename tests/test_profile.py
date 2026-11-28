"""Tests of the machine profile."""

import pytest
import yaml

from simbrm.core.profile import (
    MACHINES_DIR,
    ProfileError,
    load_machine,
    load_profile,
    profile_from_dict,
)

BRM_FILE = MACHINES_DIR / "brm_pro_1300" / "profile.yaml"


def _brm_data():
    return yaml.safe_load(BRM_FILE.read_text(encoding="utf-8"))


def test_brm_profile_values():
    """Planned values: 1300 × 900 × 200 mm, 1500 / 800 mm/s, cutting ≤ 60 mm/s, 150 W."""
    brm = load_machine("brm_pro_1300")
    assert brm.name == "BRM Pro 1300"
    assert brm.controller == "ruida"
    assert (brm.area_x, brm.area_y, brm.area_z) == (1300, 900, 200)
    assert (brm.max_speed_x, brm.max_speed_y) == (1500, 800)
    assert brm.recommended_cut_speed == 60
    assert brm.laser_type == "CO2"
    assert brm.laser_power_w == 150
    # Assumed values (manual p. 78).
    assert (brm.cut_acceleration, brm.travel_acceleration) == (2000, 2000)
    assert (brm.start_speed, brm.idle_speed) == (15, 300)


def test_brm_profile_names_its_sources():
    """Each block of the file carries its source or "assumed"."""
    text = BRM_FILE.read_text(encoding="utf-8")
    for tag in ("[FL]", "[OBS]", "[ARCH]", "[SPEC]", "[M p.78]", "assumed"):
        assert tag in text


def test_contains():
    brm = load_machine("brm_pro_1300")
    assert brm.contains(0, 0)
    assert brm.contains(1300, 900)
    assert not brm.contains(1300.1, 10)
    assert not brm.contains(10, -0.1)


def _without(data, *path):
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]
    return data


@pytest.mark.parametrize(
    ("path", "message"),
    [
        (("work_area_mm", "x"), "« work_area_mm.x » manquant"),
        (("laser", "power_w"), "« laser.power_w » manquant"),
        (("name",), "« name » manquant"),
        (("idle_speed_mm_s",), "« idle_speed_mm_s » manquant"),
    ],
)
def test_missing_field_gives_clear_message(path, message):
    with pytest.raises(ProfileError, match=message):
        profile_from_dict(_without(_brm_data(), *path), "brm")


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (0, "supérieur à 0"),
        (-5, "supérieur à 0"),
        ("fast", "doit être un nombre"),
        ("1e3", "1.0e3"),
        (None, "doit être un nombre"),
        (True, "doit être un nombre"),
        (float("inf"), "nombre fini"),
        (float("nan"), "nombre fini"),
    ],
)
def test_bad_speed_value_gives_clear_message(bad, message):
    data = _brm_data()
    data["max_speed_mm_s"]["x"] = bad
    with pytest.raises(ProfileError, match=message) as error:
        profile_from_dict(data, "brm")
    assert "max_speed_mm_s.x" in str(error.value)


def test_bad_text_value_shows_what_was_read():
    data = _brm_data()
    data["controller"] = 42
    expected = r"« controller » doit être un texte non vide \(lu : 42\)"
    with pytest.raises(ProfileError, match=expected):
        profile_from_dict(data, "brm")


def test_block_expected():
    data = _brm_data()
    data["work_area_mm"] = 1300
    with pytest.raises(ProfileError, match="« work_area_mm » doit être un bloc de champs"):
        profile_from_dict(data, "brm")


def test_unknown_fields_are_named():
    data = _brm_data()
    data["max_sped_mm_s"] = 3
    data["laser"]["colour"] = "red"
    with pytest.raises(ProfileError, match="max_sped_mm_s, laser.colour"):
        profile_from_dict(data, "brm")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("recommended_cut_speed_max_mm_s", 2000),
        ("idle_speed_mm_s", 2000),
        ("start_speed_mm_s", 2000),
    ],
)
def test_speeds_above_axis_limits_are_refused(key, value):
    data = _brm_data()
    data[key] = value
    with pytest.raises(ProfileError, match="dépasse la vitesse maximale des axes"):
        profile_from_dict(data, "brm")


def test_invalid_files(tmp_path):
    with pytest.raises(ProfileError, match="introuvable"):
        load_profile(tmp_path / "absent.yaml")
    with pytest.raises(ProfileError, match="introuvable"):
        load_profile(tmp_path)
    broken = tmp_path / "broken.yaml"
    broken.write_text("name: [not closed", encoding="utf-8")
    with pytest.raises(ProfileError, match="YAML invalide"):
        load_profile(broken)
    listing = tmp_path / "list.yaml"
    listing.write_text("- one\n- two\n", encoding="utf-8")
    with pytest.raises(ProfileError, match="bloc de champs"):
        load_profile(listing)
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ProfileError, match="profil vide"):
        load_profile(empty)


def test_non_utf8_file_gives_clear_message(tmp_path):
    latin = tmp_path / "cp1252.yaml"
    latin.write_bytes("name: Café cutter\n".encode("cp1252"))
    with pytest.raises(ProfileError, match="UTF-8"):
        load_profile(latin)


def test_utf8_with_bom_is_accepted(tmp_path):
    copy = tmp_path / "bom.yaml"
    copy.write_bytes(b"\xef\xbb\xbf" + BRM_FILE.read_bytes())
    assert load_profile(copy).name == "BRM Pro 1300"


def test_duplicate_key_is_refused(tmp_path):
    doubled = tmp_path / "doubled.yaml"
    doubled.write_text(BRM_FILE.read_text(encoding="utf-8") + "name: Other\n", encoding="utf-8")
    with pytest.raises(ProfileError, match="« name » écrite deux fois"):
        load_profile(doubled)


def test_contains_tolerates_rounding_errors():
    """A rounding error (1e-9 mm) does not leave the area; 1 µm does."""
    brm = load_machine("brm_pro_1300")
    assert brm.contains(-1e-9, 0)
    assert brm.contains(1300 + 1e-9, 900)
    assert not brm.contains(-0.001, 0)


def test_power_switches_are_optional():
    """A profile without power switches: none (a machine other than the BRM)."""
    data = _brm_data()
    del data["power_switches"]
    assert profile_from_dict(data, "brm").power_switches == ()


@pytest.mark.parametrize("block", [[], {}, {"key_1": ""}, {"key_1": 3}, "key"])
def test_invalid_power_switches(block):
    data = _brm_data()
    data["power_switches"] = block
    with pytest.raises(ProfileError, match="power_switches"):
        profile_from_dict(data, "brm")


def test_fab_lab_power_min_is_optional_and_checked():
    data = _brm_data()
    assert profile_from_dict(data, "brm").fab_lab_power_min is None
    data["fab_lab_power_min_percent"] = 10
    assert profile_from_dict(data, "brm").fab_lab_power_min == 10.0
    data["fab_lab_power_min_percent"] = 0
    assert profile_from_dict(data, "brm").fab_lab_power_min == 0.0
    for wrong in (-1, 150, "ten"):
        data["fab_lab_power_min_percent"] = wrong
        with pytest.raises(ProfileError, match="de 0 à 100"):
            profile_from_dict(data, "brm")
