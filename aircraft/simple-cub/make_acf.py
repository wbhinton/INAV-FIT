"""Fill a blank Plane Maker aircraft (X-Plane 12 format) with the Simple Cub's values.

    pixi run python aircraft/simple-cub/make_acf.py blank.acf simple_cub.acf

Open the result in Plane Maker, check it and save it: Plane Maker works out the rest (wing mesh,
mean chord, resting height). Lengths in the file are feet, weights pounds, power horsepower.
"""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import simple_cub as cub

FT = 304.8  # mm
LB = 453.592  # g
Value = str | int | float
Properties = dict[str, str]

WING_AIRFOIL = "Clark-Y (good propeller).afl"  # flat bottom, 12 %: the closest X-Plane ships
TAIL_AIRFOIL = "Flat Plate (very thin).afl"
WING_INCIDENCE_DEG = 1.0  # ESTIMATE: chord line of the folded section on a level flat bottom
# ESTIMATE from the first flight (23 Dec 2026): with 0 the elevator was neutral at about 18 m/s
# and needed 2-3 deg up at 13-15 m/s. Leading edge down trims for a slower speed.
TAIL_INCIDENCE_DEG = -1.5
KTS = 0.514444  # m/s
MAX_WEIGHT_RATIO = 1.05
STRUT_SQUAT = 0.050  # ESTIMATE: ft at maximum weight
ELEMENTS = 10  # per panel
# Pilot's eye: an FPV camera on the wing's leading edge, above the nose and propeller.
EYE_H, EYE_S = 60.0, cub.WING_LE_S

# Per-panel fields that hold one number for each element, and single fields at zero.
SWITCHES = [
    "ailn1",
    "ailn2",
    "elev1",
    "elev2",
    "rudd1",
    "rudd2",
    "flap1",
    "flap2",
    "slat1",
    "slat2",
    "sbrk1",
    "sbrk2",
    "spoi1",
    "spoi2",
    "yawbr",
    "inc_ailn1",
    "inc_ailn2",
    "inc_elev1",
    "inc_elev2",
    "inc_rudd1",
    "inc_rudd2",
    "inc_trim",
    "inc_vect",
]
HYDRAULICS = [
    "ailn1",
    "ailn2",
    "elev1",
    "elev2",
    "rudd1",
    "rudd2",
    "sbrk1",
    "sbrk2",
    "spoi1",
    "spoi2",
    "yawbr",
]
ZERO_FLOATS = [
    "bot_s1",
    "bot_s2",
    "bot_t1",
    "bot_t2",
    "top_s1",
    "top_s2",
    "top_t1",
    "top_t2",
    "dihed_full_up",
    "incid_chrd_inc",
    "incid_full_up",
    "part_phi",
    "part_psi",
    "part_the",
    "plan_ellipse_frac",
    "retract_max",
    "sweep_full_aft",
    "sweep_rotation_span_os",
]
ZERO_INTS = ["part_tex", "var_dihed", "var_incid", "var_retract", "var_sweep"]


def text(value: Value) -> str:
    return f"{value:.9f}" if isinstance(value, float) else str(value)


def read(path: Path) -> tuple[list[str], Properties, list[str]]:
    """Lines before the properties, the properties, and the lines after them."""
    lines = path.read_text(encoding="utf-8").splitlines()
    first = lines.index("PROPERTIES_BEGIN") + 1
    last = lines.index("PROPERTIES_END")
    props = {}
    for line in lines[first:last]:
        _, key, value = (line + " ").split(" ", 2)
        props[key] = value.strip()
    return lines[:first], props, lines[last:]


def put(props: Properties, prefix: str, values: dict[str, Value]) -> None:
    props.update({f"{prefix}{key}": text(value) for key, value in values.items()})


def panel(
    props: Properties,
    where: str,
    size: tuple[float, float, float],  # length, root chord, tip chord: ft
    at: tuple[float, float, float],  # root quarter chord, ft: right, up, aft
    airfoil: str,
    sweep: float = 0.0,
    dihedral: float = 0.0,
    incidence: list[float] | None = None,
    controls: dict[str, range] | None = None,
) -> None:
    """One lifting panel (or propeller blade), left when its root or name says so."""
    prefix = f"{where}/_"
    length, root, tip = size
    angles = incidence or [0.0] * ELEMENTS
    put(props, prefix, dict.fromkeys(ZERO_FLOATS, 0.0))
    put(props, prefix, dict.fromkeys(ZERO_INTS, 0))
    put(props, prefix, {f"{name}_hyd0123": 0 for name in HYDRAULICS})
    for name in SWITCHES:
        on = (controls or {}).get(name, range(0))
        put(props, f"{prefix}{name}/", {str(k): int(k in on) for k in range(ELEMENTS)})
        put(props, f"{prefix}{name}/", {"count": ELEMENTS})
    ribs = range(ELEMENTS + 1)
    for name, values in (
        ("incidence", angles),
        ("c_off_for_RIB", [0.0 for _ in ribs]),
        ("c_rat_for_RIB", [1.0 for _ in ribs]),
        ("chord_for_RIB", [root + (tip - root) * k / ELEMENTS for k in ribs]),
    ):
        put(props, f"{prefix}{name}/", {str(k): v for k, v in enumerate(values)})
        put(props, f"{prefix}{name}/", {"count": len(values)})
    for i in range(20):
        put(props, f"{prefix}locked/", {f"{i},{j}": 0 for j in range(18)})
        for j in range(18):
            put(props, f"{prefix}geo_xyz/", {f"{i},{j},{k}": 0.0 for k in range(3)})
    put(props, f"{prefix}locked/", {"i_count": 20, "j_count": 18})
    put(props, f"{prefix}geo_xyz/", {"i_count": 20, "j_count": 18, "k_count": 3})
    put(
        props,
        prefix,
        {
            "Croot": root,
            "Ctip": tip,
            "semilen_SEG": length,
            "sweep_design": sweep,
            "dihed_design": dihedral,
            "is_right_mult": 1.0,
            "part_x": at[0],
            "part_y": at[1],
            "part_z": at[2],
            "els": ELEMENTS,
            "r_dim": 14,
            "s_dim": 2 * ELEMENTS,
            "part_specs_eq": 1,
            "part_specs_invis": 1,
            "part_specs_rmod": 1,
            "engn_for_body": -2,
            "gear_for_body": -2,
            "afl_file_1": airfoil,
            "afl_file_2": airfoil,
            "afl_file_3": airfoil,
            "foil_rat_mid_inner": 0.2,
            "foil_rat_mid_outer": 0.8,
            "foil_rat_rot": 0.1,
            "foil_rat_tip": 0.9,
        },
    )


def pair(props: Properties, left_index: int, **kwargs: object) -> None:
    """A left and a right panel: X-Plane numbers them left first."""
    at = kwargs.pop("at")
    assert isinstance(at, tuple)
    panel(props, f"_wing/{left_index + 1}", at=at, **kwargs)  # type: ignore[arg-type]
    panel(props, f"_wing/{left_index}", at=(-at[0], at[1], at[2]), **kwargs)  # type: ignore[arg-type]
    props[f"_wing/{left_index}/_is_right_mult"] = text(-1.0)


def elements_between(start: float, end: float, a: float, b: float) -> range:
    """Elements of a panel from start to end whose centres lie between a and b."""
    step = (end - start) / ELEMENTS
    inside = [k for k in range(ELEMENTS) if a <= start + (k + 0.5) * step <= b]
    return range(inside[0], inside[-1] + 1)


def up(h: float) -> float:
    return (h - cub.ORIGIN_H) / FT


def aft(s: float) -> float:
    return (s - cub.CG_S) / FT


def add_surfaces(props: Properties) -> None:
    s = cub.surfaces()
    a = math.radians(cub.DIHEDRAL_DEG)
    out = cub.WING_SPLIT_X - cub.DIHEDRAL_BREAK_X
    split, tip = cub.WING_SPLIT_X, cub.WING_HALF
    roots = {
        "wing inner": (0.0, 12.0),
        "wing tip": (cub.DIHEDRAL_BREAK_X + out * math.cos(a), 12.0 + out * math.sin(a)),
        "horizontal tail": (0.0, cub.STAB_H),
        "fin and rudder": (0.0, 0.0),
    }

    def shape(name: str) -> dict[str, object]:
        t = s[name]
        return {
            "size": (t.span / FT, t.root / FT, t.tip / FT),
            "at": (roots[name][0] / FT, up(roots[name][1]), aft(t.quarter_s)),
            "sweep": t.sweep_deg,
        }

    wing: dict[str, object] = {
        "airfoil": WING_AIRFOIL,
        "dihedral": cub.DIHEDRAL_DEG,
        "incidence": [WING_INCIDENCE_DEG] * ELEMENTS,
    }
    aileron = [elements_between(*ends, *cub.AILERON_X) for ends in ((0.0, split), (split, tip))]
    pair(props, 0, **shape("wing inner"), **wing, controls={"ailn1": aileron[0]})
    pair(props, 2, **shape("wing tip"), **wing, controls={"ailn1": aileron[1]})
    whole = range(ELEMENTS)
    tail: dict[str, object] = {
        "airfoil": TAIL_AIRFOIL,
        "incidence": [TAIL_INCIDENCE_DEG] * ELEMENTS,
    }
    pair(props, 8, **shape("horizontal tail"), **tail, controls={"elev1": whole})
    panel(
        props,
        "_wing/10",
        **shape("fin and rudder"),  # type: ignore[arg-type]
        airfoil=TAIL_AIRFOIL,
        dihedral=90.0,
        controls={"rudd1": whole},
    )


def add_power(props: Properties) -> None:
    p = cub.power()
    hp = p.shaft_w / 745.7
    radius = cub.PROP_RADIUS
    at = (0.0, up(-80.0), aft(cub.PROP_S))
    pitch = [
        math.degrees(math.atan(cub.PROP_PITCH / (2 * math.pi * radius * (k + 0.5) / ELEMENTS)))
        for k in range(ELEMENTS)
    ]
    panel(
        props, "_blad/0", (radius / FT, 0.060, 0.040), at, "Clark-Y (good propeller).afl",
        incidence=pitch,
    )  # fmt: skip
    put(
        props,
        "_engn/0/_",
        {
            "RSC_max_pwr_ENGN": p.rpm,
            "RSC_redline_ENGN": p.rpm,
            "burner_inc": 0.0,
            "engn_clutch_EQ": 0,
            "engn_freewheels": 0,
            "engn_vector_EQ": 0,
            "exhaust_os_xyz/0": 0.0,
            "exhaust_os_xyz/1": 0.0,
            "exhaust_os_xyz/2": 0.0,
            "exhaust_os_xyz/count": 3,
            "part_psi": 0.0,
            "part_the": 0.0,
            "part_x": at[0],
            "part_y": at[1],
            "part_z": at[2],
            "power_max_limit": hp,
            "thrust_max_limit": 0.0,
            "type": "ELE",
        },
    )
    put(
        props,
        "_prop/0/_",
        {
            "des_AOA_pwr": 1.0,
            "des_AOA_root": 0.0,
            "des_AOA_tip": 0.0,
            "des_Mach_limit": 1.0,
            # Plane Maker twists the blades to meet the air squarely at this speed and rpm, so
            # the pitch speed gives a blade of the wanted pitch.
            "des_kts_acf": p.pitch_speed_ms / KTS,
            "des_rpm_prp": p.rpm,
            "max_AOA_deg": 90.0,
            "max_pitch": 0.0,
            "min_pitch": 0.0,
            "num_blades": 2.0,
            "prop_clutch_EQ": 0,
            "prop_dir": 1.0,
            "prop_ducted": 0,
            "prop_gear_rat": 1.0,
            "prop_hotel_EQ": 0,
            "prop_type": 0,
            "rad_mod": 1.0,
            "vectarmY_engn": 0.0,
            "vectarmZ_engn": 0.0,
        },
    )
    put(
        props,
        "acf/_",
        {
            "num_engn": 1,
            "num_prop": 1,
            "num_xmsn": 1,
            "max_xmsn_P": 1.0,
            "max_xmsn_T": 1.0,
            "power_max_limit": hp,
            "RSC_redline_ENGN": p.rpm,
            "RSC_maxgreen_ENGN": p.rpm,
        },
    )


def add_gear(props: Properties) -> None:
    """Springs and dampers are ESTIMATES, scaled to the load on each wheel."""
    bottom = cub.interp(cub.FUSELAGE_BOTTOM, cub.GEAR_S)
    leg = math.hypot(cub.WHEEL_X, cub.GEAR_DROP)
    lean = math.degrees(math.atan2(cub.WHEEL_X, cub.GEAR_DROP))
    s, h, tail_radius = cub.TAIL_WHEEL
    tail_top = cub.interp(cub.FUSELAGE_BOTTOM, s)
    load = cub.ALL_UP_G / LB * MAX_WEIGHT_RATIO
    # Standing on three wheels, the nose-up angle moves the CG back over the tail wheel.
    angle = math.radians(cub.ground_angle_deg())
    cg_up = cub.mass_properties().cg_h - (bottom - cub.GEAR_DROP - cub.WHEEL_RADIUS)
    cg_aft = cub.CG_S - cub.GEAR_S
    behind = cg_aft * math.cos(angle) + cg_up * math.sin(angle)
    share = behind * math.cos(angle) / (s - cub.GEAR_S)
    height = cg_up * math.cos(angle) - cg_aft * math.sin(angle)
    put(
        props,
        "acf/_",
        {"h_eqlbm": height / FT - STRUT_SQUAT, "the_eqlbm": math.degrees(angle)},
    )
    main, tail = load * (1 - share) / 2, load * share
    for index, side in ((0, -1), (1, 1), (2, 0)):
        wheel_load = main if side else tail
        put(
            props,
            f"_gear/{index}/_",
            {
                "gear_type": 2,
                "gear_x": 0.0,
                "gear_y": up(bottom if side else tail_top),
                "gear_z": aft(cub.GEAR_S if side else s),
                "latE": side * lean,
                "leg_len": (leg if side else tail_top - h) / FT,
                "gear_renders_geo": 0,
                "steerdeg_lospeed": 0.0 if side else 30.0,
                "steerdeg_hispeed": 0.0 if side else 30.0,
                "strut_preload_def": 0.020,
                "strut_preload_frc": 0.5 * wheel_load,
                "strut_max_wgt_def": STRUT_SQUAT,
                "strut_max_wgt_frc": wheel_load,
                "damp": 0.7 * wheel_load,
                "tire_psi": 4.0,
                "tire_radius": (cub.WHEEL_RADIUS if side else tail_radius) / FT,
                "tire_swidth": (10.0 if side else 4.0) / FT,
            },
        )


def add_fuselage(props: Properties) -> None:
    stations = [0, 3, 9.9, 20.4, 53.1, 105.1, 130, 152.2, 211.4, 300, 380, 480, 580, 660.5]
    centre_h, centre_s = -75.0, cub.CG_S
    for i, s in enumerate(stations):
        top, bottom = cub.interp(cub.FUSELAGE_TOP, s), cub.interp(cub.FUSELAGE_BOTTOM, s)
        w = cub.interp(
            [(cub.TAPER_START_S, cub.FUSELAGE_HALF_WIDTH), (cub.HINGE_S, cub.TAIL_HALF_WIDTH)], s
        )
        half = [(0.0, top), (w, top), (w, (top + bottom) / 2), (w, bottom), (0.0, bottom)]
        ring = [*half, *[(-x, h) for x, h in reversed(half)]]
        for j, (x, h) in enumerate(ring):
            for k, value in enumerate((x, h - centre_h, s - centre_s)):
                props[f"_body/0/_geo_xyz/{i},{j},{k}"] = text(value / FT)
    put(
        props,
        "_body/0/_",
        {
            "descrip": "fuselage",
            "part_x": 0.0,
            "part_y": up(centre_h),
            "part_z": aft(centre_s),
            "part_rad": 0.3,
            "part_cd": 0.1,  # ESTIMATE: square foam box
            "part_specs_eq": 1,
            "part_specs_invis": 1,
            "part_specs_rmod": 1,
            "s_dim": len(stations),
            "r_dim": 10,
        },
    )


def add_whole_aircraft(props: Properties) -> None:
    m = cub.mass_properties()
    weight = cub.ALL_UP_G / LB
    t = cub.THROW_DEG
    put(
        props,
        "acf/_",
        {
            "name": "Simple Cub",
            "ICAO": "SCUB",
            "descrip": "750 g foam-board taildragger for INAV-FIT",
            "author": "INAV-FIT",
            "studio": "INAV-FIT",
            "is_experimental": 1,
            "m_empty": weight,
            "m_max": weight * MAX_WEIGHT_RATIO,
            "pe_xyz/0": 0.0,
            "pe_xyz/1": up(EYE_H),
            "pe_xyz/2": aft(EYE_S),
            "cgY": up(m.cg_h),
            "cgZ": 0.0,
            "cgZ_fwd": -10 / FT,
            "cgZ_aft": 10 / FT,
            "manual_rad_gyr": 1,
            "Jxx_unitmass": m.pitch_mm / FT,  # about the right wing: pitch
            "Jyy_unitmass": m.yaw_mm / FT,
            "Jzz_unitmass": m.roll_mm / FT,
            "ailn1_cratR": cub.AILERON_CHORD / cub.WING_TE[0][1],
            "ailn1_cratT": cub.AILERON_CHORD / cub.WING_TE[0][1],
            "ailn1_up": t,
            "ailn1_dn": t,
            "elev1_cratR": 0.41,
            "elev1_cratT": 0.41,
            "elev1_up": t,
            "elev1_dn": t,
            "rudd1_cratR": 0.40,
            "rudd1_cratT": 0.40,
            "rudd1_lf": t,
            "rudd1_rt": t,
            # No smoothing: the surfaces must follow the flight controller at once.
            "con_smooth_ailn": 0,
            "con_smooth_elev": 0,
            "con_smooth_rudd": 0,
            "Vs_kts": 14.0,
            "Vso_kts": 14.0,
            "Vno_kts": 35.0,
            "Vne_kts": 50.0,
        },
    )
    put(
        props,
        "_obja/0/_",
        {
            "obj_flags": 24,
            "v10_att_body": -1,
            "v10_att_file_stl": "simple_cub.obj",
            "v10_att_gear": -1,
            "v10_att_phi_ref": 0.0,
            "v10_att_psi_ref": 0.0,
            "v10_att_the_ref": 0.0,
            "v10_att_wing": -1,
            "v10_att_x_acf_prt_ref": 0.0,
            "v10_att_y_acf_prt_ref": 0.0,
            "v10_att_z_acf_prt_ref": 0.0,
            "v10_is_internal": 0,
            "v10_steers_with_gear": 0,
        },
    )
    props["_obja/count"] = "1"


def fill(props: Properties) -> None:
    add_surfaces(props)
    add_power(props)
    add_gear(props)
    add_fuselage(props)
    add_whole_aircraft(props)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fill a blank Plane Maker aircraft.")
    parser.add_argument("blank", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    head, props, tail = read(args.blank)
    fill(props)
    body = [f"P {key} {props[key]}" for key in sorted(props)]
    args.out.write_text("\n".join([*head, *body, *tail, ""]), encoding="utf-8", newline="\n")
    print(f"{args.out}: {len(props)} properties")


if __name__ == "__main__":
    main()
