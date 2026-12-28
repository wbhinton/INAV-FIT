"""FPV31 model: generated geometry, section and flight-model values against the owner's data."""

import importlib
import math
import sys
from itertools import pairwise
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[1] / "aircraft" / "fpv31"
sys.path.insert(0, str(FOLDER))
fpv31 = importlib.import_module("fpv31")
acf = importlib.import_module("fpv31_acf")
PARTS = {p.name: p for p in fpv31.build()}


def points(*names):
    return [q for n in names for t in PARTS[n].tris for q in t]


def filled():
    props = {}
    acf.fill(props)
    return props


def test_wing_matches_the_avl_reference_values():
    assert fpv31.wing_area_mm2() / 1e6 == pytest.approx(0.236732, rel=0.001)
    xs = [p[0] for p in points("wing left", "wing right", "center")]
    assert max(xs) - min(xs) == pytest.approx(784)


def test_flight_model_panels_keep_the_wing_and_winglet_area():
    s = fpv31.surfaces()
    panels = s["center"].area + s["notch"].area + s["elevon panel"].area
    assert 2 * panels == pytest.approx(fpv31.wing_area_mm2(), rel=0.001)
    assert 2 * s["winglet half"].area / 100 == pytest.approx(107, rel=0.03)  # notched, cm2


@pytest.mark.parametrize("name", sorted(PARTS))
def test_parts_are_closed_and_face_outward(name):
    edges = {}
    for a, b, c in PARTS[name].tris:
        for p, q in pairwise([a, b, c, a]):
            key = tuple(round(v, 3) for v in p), tuple(round(v, 3) for v in q)
            edges[key] = edges.get(key, 0) + 1
    assert fpv31.kit.volume(PARTS[name].tris) > 0
    assert all(edges.get((q, p)) == n for (p, q), n in edges.items())


@pytest.mark.parametrize("name", ["elevon left", "elevon right"])
def test_positive_deflection_moves_the_trailing_edge_down(name):
    part = PARTS[name]
    rear = max(points(name), key=lambda p: p[2])
    r = [rear[k] - part.pivot[k] for k in range(3)]
    assert part.axis[2] * r[0] - part.axis[0] * r[2] < 0


def test_each_elevon_follows_roll_and_pitch():
    turns = [ln for ln in fpv31.obj_text().splitlines() if ln.startswith("ANIM_rotate")]
    for side in "lr":
        for control in ("ail1", "elv1"):
            assert sum(f"wing3{side}_{control}def" in ln for ln in turns) == 1


def test_beveled_section_returns_the_cfd_values_and_is_symmetrical(monkeypatch):
    monkeypatch.setattr(fpv31, "BEVELED", True)
    for alpha, cl, cd, cm in fpv31.SECTION:
        assert fpv31.section(alpha) == pytest.approx((cl, cd + fpv31.EXTRA_CD, cm))
        assert fpv31.section(-alpha) == pytest.approx((-cl, cd + fpv31.EXTRA_CD, -cm))


def test_square_leading_edge_matches_the_xfoil_table():
    # CAD/aero/xflr5, blunt nose at Re 350k: cd 0.0435 at cl 0.2, 0.0573 at 0.4, without EXTRA_CD.
    for cl, cd in ((0.2, 0.0435), (0.4, 0.0573)):
        alpha = cl / 0.1123
        assert fpv31.section(alpha)[1] - fpv31.EXTRA_CD == pytest.approx(cd, rel=0.15)
    assert fpv31.section(5.5)[0] == pytest.approx(0.60)


def test_airfoil_file_has_x_planes_layout():
    lines = fpv31.afl_text().splitlines()
    assert len(lines) == 743
    assert all(len(ln.split()) == 2 for ln in lines[5:19])
    assert lines[19] == "1"
    assert len(lines[20].split()) == 25
    rows = [[float(v) for v in ln.split()] for ln in lines[22:]]
    assert [r[0] for r in rows] == fpv31.alphas()
    assert all(b > a for a, b in pairwise(fpv31.alphas()))
    assert all(r[2] > 0 for r in rows)
    assert all(abs(b[1] - a[1]) < 0.1 for a, b in pairwise(rows))  # no jumps


def test_spin_corrections_leave_normal_flight_alone():
    for alpha in (-8.0, -4.0, 0.0, 2.0, 5.0, 8.0):
        assert fpv31.xplane_section(alpha) == pytest.approx(
            fpv31.section(alpha, fpv31.XPLANE_LIFT, fpv31.XPLANE_DRAG)
        )


def test_beveled_level_drag_matches_the_performance_study(monkeypatch):
    monkeypatch.setattr(fpv31, "BEVELED", True)
    # CAD/aero/perf: 43 W at 16 m/s and 72 W at 20 m/s, at 50 % propulsive efficiency.
    assert fpv31.level_drag_n(16, 0.0) * 16 / 0.5 == pytest.approx(43, abs=1)
    assert fpv31.level_drag_n(20, 0.0) * 20 / 0.5 == pytest.approx(72, abs=1.5)


def test_top_speed_is_the_one_the_owner_measured():
    assert fpv31.top_speed_ms() == pytest.approx(fpv31.TOP_SPEED_MS, abs=0.4)


def test_no_propeller_beats_momentum_theory():
    p = fpv31.power()
    disc = math.pi * (fpv31.PROP_RADIUS / 1000) ** 2
    assert p.thrust_n**1.5 / math.sqrt(2 * fpv31.RHO * disc) < p.shaft_w


def test_acf_panels_mirror_and_only_the_outer_ones_carry_elevons():
    p = filled()
    for left in (8, 10, 12, 24, 26):
        assert float(p[f"_part/{left}/_part_x"]) == -float(p[f"_part/{left + 1}/_part_x"])
        assert float(p[f"_wing/{left}/_is_right_mult"]) == -1
    for control in ("ailn1", "elev1"):
        on = [i for i in (0, *range(8, 14), *range(24, 28)) if p[f"_wing/{i}/_{control}/5"] == "1"]
        assert on == [12, 13]
        assert float(p[f"acf/_{control}_up"]) == 15


def test_acf_weight_balance_and_propeller_clearance():
    p = filled()
    assert float(p["acf/_m_empty"]) * 453.592 == pytest.approx(749)
    loads = [float(p[f"_gear/{i}/_gear_load_fraction"]) for i in range(3)]
    arms = [float(p[f"_gear/{i}/_gear_z"]) for i in range(3)]
    assert sum(loads) == pytest.approx(1)
    assert sum(a * b for a, b in zip(loads, arms, strict=True)) == pytest.approx(0, abs=1e-6)
    assert fpv31.GROUND_DROP > fpv31.PROP_RADIUS + 25
    # Rotating about the main wheels must not put the propeller on the runway below 10 deg.
    behind = fpv31.PROP_S - fpv31.MAIN_WHEEL_S
    assert math.degrees(math.atan2(fpv31.GROUND_DROP - fpv31.PROP_RADIUS, behind)) > 10


def test_committed_files_are_up_to_date():
    assert (FOLDER / "fpv31.obj").read_text(encoding="ascii") == fpv31.obj_text()
    assert (FOLDER / "FPV31 KFm-4.afl").read_text(encoding="ascii") == fpv31.afl_text()
