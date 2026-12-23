"""Simple Cub aircraft model: the generated geometry against the published specifications."""

import importlib.util
import math
import sys
from itertools import pairwise
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[1] / "aircraft" / "simple-cub"
spec = importlib.util.spec_from_file_location("simple_cub", FOLDER / "simple_cub.py")
assert spec and spec.loader
cub = importlib.util.module_from_spec(spec)
sys.modules["simple_cub"] = cub
sys.path.insert(0, str(FOLDER))
spec.loader.exec_module(cub)

PARTS = {p.name: p for p in cub.build()}


def points(*names):
    return [q for n in names for t in PARTS[n].tris for q in t]


def test_span_matches_the_published_965_mm():
    xs = [p[0] for p in points("wing left", "wing right")]
    assert max(xs) - min(xs) == pytest.approx(965, abs=5)


def test_wing_area_matches_the_published_19_5_dm2():
    s = cub.surfaces()
    assert 2 * (s["wing inner"].area + s["wing tip"].area) / 1e4 == pytest.approx(19.5, rel=0.03)


def test_trapezoid_of_a_straight_taper_is_exact():
    t = cub.trapezoid(lambda x: 0.0, lambda x: 200 - x, 0.0, 100.0)
    assert (t.root, t.tip) == pytest.approx((200, 100), abs=0.1)
    assert t.sweep_deg == pytest.approx(-math.degrees(math.atan(0.25)), abs=0.01)


def test_masses_balance_at_the_plan_cg():
    m = cub.mass_properties()
    items = [*cub.MASSES, m.battery]
    assert sum(i.g for i in items) == pytest.approx(750)
    assert sum(i.g * i.s for i in items) / 750 == pytest.approx(152.2 + 45)
    assert 50 < m.battery.s < 250  # inside the cabin


def test_power_estimate_is_plausible_for_an_8x6_on_3s():
    p = cub.power()
    assert p.rpm < 1200 * 11.1
    assert 0.3 < p.thrust_n / (0.750 * 9.81) < 1.0
    ideal_w = p.thrust_n**1.5 / math.sqrt(2 * 1.225 * math.pi * (cub.PROP_RADIUS / 1000) ** 2)
    assert ideal_w < p.shaft_w  # no propeller beats momentum theory


def test_main_wheels_are_ahead_of_the_cg():
    assert cub.GEAR_S < cub.CG_S


@pytest.mark.parametrize("name", sorted(PARTS))
def test_solid_parts_are_closed_and_face_outward(name):
    if name == "windshield":
        pytest.skip("flat panes, not a solid")
    edges = {}
    for a, b, c in PARTS[name].tris:
        for p, q in pairwise([a, b, c, a]):
            key = tuple(round(v, 3) for v in p), tuple(round(v, 3) for v in q)
            edges[key] = edges.get(key, 0) + 1
    assert cub.volume(PARTS[name].tris) > 0
    assert all(edges.get((q, p)) == n for (p, q), n in edges.items())


def test_side_windows_face_outward():
    panes = [t for t in PARTS["windshield"].tris if len({round(p[0], 3) for p in t}) == 1]
    assert len(panes) == 4
    assert all(cub.normal(*t)[0] * t[0][0] > 0 for t in panes)


def turned_down(part, rear):
    """Height change of a point when the part turns by a small positive angle."""
    r = [rear[k] - part.pivot[k] for k in range(3)]
    ax = part.axis
    return ax[2] * r[0] - ax[0] * r[2], ax[1] * r[2] - ax[2] * r[1]  # d(up), d(right)


@pytest.mark.parametrize(
    "name", ["aileron left", "aileron right", "elevator left", "elevator right"]
)
def test_positive_deflection_moves_the_trailing_edge_down(name):
    rear = max(points(name), key=lambda p: p[2])
    assert turned_down(PARTS[name], rear)[0] < 0


def test_positive_rudder_moves_the_trailing_edge_right():
    rear = max(points("rudder"), key=lambda p: p[2])
    assert turned_down(PARTS["rudder"], rear)[1] > 0


def test_obj_counts_and_indices_agree():
    lines = cub.obj_text(list(PARTS.values())).splitlines()
    count = sum(line.startswith("VT ") for line in lines)
    indices = [int(i) for ln in lines if ln.startswith("IDX") for i in ln.split()[1:]]
    assert f"POINT_COUNTS {count} 0 0 {count}" in lines
    assert indices == list(range(count))
    assert sum(int(ln.split()[2]) for ln in lines if ln.startswith("TRIS")) == count


def test_committed_files_are_up_to_date():
    text = (FOLDER / "simple_cub.obj").read_text(encoding="ascii")
    assert text == cub.obj_text(cub.build())
    assert cub.plane_maker_table() in (FOLDER / "plane-maker.md").read_text(encoding="utf-8")


def filled():
    props = {}
    acf = importlib.import_module("make_acf")
    acf.fill(props)
    return props


def test_acf_panels_mirror_and_carry_the_right_controls():
    p = filled()
    for left in (0, 2, 8):
        a, b = (float(p[f"_wing/{i}/_part_x"]) for i in (left, left + 1))
        assert a == -b
        assert float(p[f"_wing/{left}/_is_right_mult"]) == -1
    on = {
        name: [i for i in (0, 1, 2, 3, 8, 9, 10) if p[f"_wing/{i}/_{name}/5"] == "1"]
        for name in ("ailn1", "elev1", "rudd1")
    }
    assert on == {"ailn1": [0, 1, 2, 3], "elev1": [8, 9], "rudd1": [10]}


def test_acf_weight_gear_and_control_smoothing():
    p = filled()
    assert float(p["acf/_m_empty"]) == pytest.approx(1.6535, abs=0.001)
    loads = [float(p[f"_gear/{i}/_strut_max_wgt_frc"]) for i in range(3)]
    assert sum(loads) == pytest.approx(float(p["acf/_m_max"]), abs=0.001)
    assert 0 < loads[2] < loads[0]
    assert {p[f"acf/_con_smooth_{c}"] for c in ("ailn", "elev", "rudd")} == {"0"}
    # The wheel ends up where the 3D object draws it.
    lean = math.radians(float(p["_gear/1/_latE"]))
    leg = float(p["_gear/1/_leg_len"]) * 304.8
    assert leg * math.sin(lean) == pytest.approx(cub.WHEEL_X, abs=0.01)
    assert leg * math.cos(lean) == pytest.approx(cub.GEAR_DROP, abs=0.01)


def test_acf_design_speed_gives_the_blade_pitch():
    """Plane Maker sets each blade element to atan(speed / (rad/s * r)): keep it at 6 inch."""
    p = filled()
    speed = float(p["_prop/0/_des_kts_acf"]) * 0.514444
    omega = float(p["_prop/0/_des_rpm_prp"]) * 2 * math.pi / 60
    for k in range(10):
        r = (k + 0.5) / 10 * cub.PROP_RADIUS / 1000
        angle = math.degrees(math.atan(speed / (omega * r)))
        assert angle == pytest.approx(float(p[f"_blad/0/_incidence/{k}"]), abs=0.01)


def test_acf_pilot_sees_over_the_nose_and_propeller():
    p = filled()
    eye, prop = float(p["acf/_pe_xyz/1"]), float(p["_engn/0/_part_y"])
    assert eye * 304.8 > prop * 304.8 + cub.PROP_RADIUS + 20
    assert eye * 304.8 > 12 - cub.ORIGIN_H + 25  # wing top
