"""Fill a blank Plane Maker 11 aircraft with the FPV31's values. X-Plane 11 and 12 both open it.

    pixi run python aircraft/fpv31/fpv31_acf.py blank.acf fpv31.acf

Unlike the Simple Cub's file (X-Plane 12 format), version 11 numbers the first wing's left panel 8,
keeps the propeller's blades in panel 0 and every position under ``_part/``. Lengths in the file
are feet, weights pounds, power horsepower.
"""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fpv31 as wing

sys.path.insert(0, str(Path(__file__).parents[1] / "simple-cub"))
from make_acf import FT, KTS, LB, SWITCHES, Properties, put, read, text

FORMAT = "1100 Version"
AIRFOIL = "FPV31 KFm-4.afl"  # in the aircraft's airfoils folder
PLATE_AIRFOIL = "Flat Plate (very thin).afl"
PROP_AIRFOIL = "Clark-Y (good propeller).afl"
ELEMENTS = 10
WING, BLADE, BODY = 8, 0, 56  # first panel of wing 1, propeller 1, fuselage
MISC_WING = 24  # first of the free panels, used for the winglets
MAX_WEIGHT_RATIO = 1.05
EYE = (0.0, 0.3, 0.0)  # ft right, up, aft of the CG: the Surfwing's view
BAY = (80.0, 30.0, -8.0, 195.0)  # width, height, front, rear: mm
STRUT_SQUAT = 0.020  # ESTIMATE: ft at rest


def aft(s: float) -> float:
    return (s - wing.CG_S) / FT


def panel(
    props: Properties,
    index: int,
    size: tuple[float, float, float],  # length, root chord, tip chord: mm
    at: tuple[float, float, float],  # root quarter chord, ft: right, up, aft
    airfoil: str,
    sweep: float = 0.0,
    dihedral: float = 0.0,
    incidence: list[float] | None = None,
    elevon: bool = False,
    right: bool = True,
) -> None:
    """One lifting panel, or the blades of a propeller."""
    where = f"_wing/{index}/_"
    length, root, tip = (v / FT for v in size)
    for name in SWITCHES:
        on = int(elevon and name in ("ailn1", "elev1"))
        put(props, f"{where}{name}/", {str(k): on for k in range(ELEMENTS)})
        put(props, f"{where}{name}/", {"count": ELEMENTS})
    ribs = range(ELEMENTS + 1)
    for name, values in (
        ("incidence", incidence or [0.0] * ELEMENTS),
        ("c_off_for_RIB", [0.0 for _ in ribs]),
        ("c_rat_for_RIB", [1.0 for _ in ribs]),
        ("chord_for_RIB", [root + (tip - root) * k / ELEMENTS for k in ribs]),
    ):
        put(props, f"{where}{name}/", {str(k): v for k, v in enumerate(values)})
        put(props, f"{where}{name}/", {"count": len(values)})
    put(props, where, {f"afl_file_{end}{k}": airfoil for end in "RT" for k in (0, 1)})
    put(
        props,
        where,
        {
            "Croot": root,
            "Ctip": tip,
            "semilen_SEG": length,
            "semilen_JND": 0.0,  # X-Plane joins the panels itself; a length here shortens the wing
            "foil_interp_power": 1.0,
            "sweep_design": sweep,
            "dihed_design": dihedral,
            "is_right_mult": 1.0 if right else -1.0,
            "els": ELEMENTS,
        },
    )
    put(
        props,
        f"_part/{index}/_",
        {
            "part_x": at[0],
            "part_y": at[1],
            "part_z": at[2],
            "part_phi": 0.0,
            "part_psi": 0.0,
            "part_the": 0.0,
            "part_specs_eq": 1,
            "part_specs_invis": 1,
        },
    )


def add_surfaces(props: Properties) -> None:
    shapes = wing.surfaces()
    starts = {"center": 0.0, "notch": wing.WING_LE[1][0], "elevon panel": wing.ELEVON_X}
    for k, (name, x) in enumerate(starts.items()):
        t = shapes[name]
        for side in (-1, 1):
            panel(
                props,
                WING + 2 * k + (side > 0),
                (t.span, t.root, t.tip),
                (side * x / FT, 0.0, aft(t.quarter_s)),
                AIRFOIL,
                sweep=t.sweep_deg,
                elevon=name == "elevon panel",
                right=side > 0,
            )
    t = shapes["winglet half"]
    for k, dihedral in enumerate((90.0, -90.0)):
        for side in (-1, 1):
            panel(
                props,
                MISC_WING + 2 * k + (side > 0),
                (t.span, t.root, t.tip),
                (side * wing.HALF_SPAN / FT, 0.0, aft(t.quarter_s)),
                PLATE_AIRFOIL,
                sweep=t.sweep_deg,
                dihedral=dihedral,
                right=side > 0,
            )


def add_power(props: Properties) -> None:
    p = wing.power()
    hp = p.shaft_w * wing.XPLANE_POWER / 745.7
    radius = wing.PROP_RADIUS
    pitch = [
        math.degrees(math.atan(wing.PROP_PITCH / (2 * math.pi * radius * (k + 0.5) / ELEMENTS)))
        for k in range(ELEMENTS)
    ]
    at = (0.0, 0.0, aft(wing.PROP_S))
    panel(props, BLADE, (radius, 16.0, 10.0), at, PROP_AIRFOIL, incidence=pitch)
    put(props, "_engn/0/_", {"type": "ELE", "engn_clutch_EQ": 0, "engn_freewheels": 0})
    put(
        props,
        "_prop/0/_",
        {
            "des_AOA_pwr": 1.0,
            "des_AOA_root": 0.0,
            "des_AOA_tip": 0.0,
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
            "prop_type": 0,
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
    """Three wheels the real aircraft does not have. Springs and dampers are ESTIMATES."""
    base = wing.MAIN_WHEEL_S - wing.NOSE_WHEEL_S
    nose = (wing.MAIN_WHEEL_S - wing.CG_S) / base
    load = wing.ALL_UP_G / LB
    leg = wing.GROUND_DROP - wing.WHEEL_RADIUS - wing.STACK
    for index, x, s, share in (
        (0, 0.0, wing.NOSE_WHEEL_S, nose),
        (1, -wing.MAIN_WHEEL_X, wing.MAIN_WHEEL_S, (1 - nose) / 2),
        (2, wing.MAIN_WHEEL_X, wing.MAIN_WHEEL_S, (1 - nose) / 2),
    ):
        spring = load * share / STRUT_SQUAT
        put(
            props,
            f"_gear/{index}/_",
            {
                "gear_type": 2,
                "gear_x": x / FT,
                "gear_y": -wing.STACK / FT,
                "gear_z": aft(s),
                "latE": 0.0,
                "lonE": 0.0,
                "axiE": 0.0,
                "leg_len": leg / FT,
                "gear_load_fraction": share,
                "scon": spring,
                "stat_def": STRUT_SQUAT,
                "damp": 0.1 * spring,
                "steerdeg_lospeed": 20.0 if index == 0 else 0.0,
                "steerdeg_hispeed": 20.0 if index == 0 else 0.0,
                "tire_radius": wing.WHEEL_RADIUS / FT,
                "tire_swidth": 6.0 / FT,
            },
        )
    height = wing.GROUND_DROP / FT - STRUT_SQUAT
    put(props, "acf/_", {"h_eqlbm": height, "the_eqlbm": 0.0})


def add_fuselage(props: Properties) -> None:
    """The bay with the cameras, as a body that carries the drag of all fittings."""
    width, height, front, rear = BAY
    stations = [(front, 0.3), (front + 15, 1.0), (rear - 40, 1.0), (rear, 0.3)]
    for i, (s, size) in enumerate(stations):
        w, h = width / 2 * size, height / 2 * size
        half = [(0.0, h), (w, h), (w, 0.0), (w, -h), (0.0, -h)]
        ring = [*half, *[(-x, y) for x, y in reversed(half)]]
        for j, (x, y) in enumerate(ring):
            for k, value in enumerate((x, y, s - wing.CG_S)):
                props[f"_part/{BODY}/_geo_xyz/{i},{j},{k}"] = text(value / FT)
    put(
        props,
        f"_part/{BODY}/_",
        {
            "part_x": 0.0,
            "part_y": 0.0,
            "part_z": 0.0,
            "part_rad": width / FT,
            "part_cd": wing.FITTINGS_DRAG_CM2 * 100 / (width * height),
            "part_specs_eq": 1,
            "part_specs_invis": 1,
            "s_dim": len(stations),
            "r_dim": 10,
        },
    )
    props[f"acf/_part_descrip/{BODY}"] = "bay"


def add_whole_aircraft(props: Properties) -> None:
    weight = wing.ALL_UP_G / LB
    t = wing.surfaces()["elevon panel"]
    throw = wing.AXIS_THROW_DEG
    values: dict[str, str | int | float] = {
        "name": "FPV31",
        "ICAO": "FP31",
        "descrip": "749 g depron flying wing, after FPVTrond's FPV31",
        "author": "INAV-FIT",
        "studio": "INAV-FIT",
        "is_experimental": 1,
        "m_empty": weight,
        "m_max": weight * MAX_WEIGHT_RATIO,
        "m_fuel_max_tot": 0.0,
        **{f"pe_xyz/{k}": v for k, v in enumerate(EYE)},
        "cgY": 0.0,
        "cgZ": 0.0,
        "cgZ_fwd": -10 / FT,
        "cgZ_aft": 10 / FT,
        "manual_rad_gyr": 1,
        "average_mac_acf": wing.MEAN_CHORD / FT,  # not a number in a blank aircraft
        "Jxx_unitmass": wing.gyration_mm(wing.I_PITCH) / FT,  # about the right wing: pitch
        "Jyy_unitmass": wing.gyration_mm(wing.I_YAW) / FT,
        "Jzz_unitmass": wing.gyration_mm(wing.I_ROLL) / FT,
        "Vs_kts": 9.5 / KTS,
        "Vso_kts": 9.5 / KTS,
        "Vno_kts": 27.0 / KTS,
        "Vne_kts": 45.0 / KTS,
    }
    for name in ("ailn1", "elev1"):
        values |= {
            f"{name}_cratR": wing.ELEVON_CHORD / t.root,
            f"{name}_cratT": wing.ELEVON_CHORD / t.tip,
            f"{name}_up": throw,
            f"{name}_dn": throw,
        }
    # No smoothing: the surfaces must follow the flight controller at once.
    values |= {f"con_smooth_{name}": 0 for name in ("ailn", "elev", "rudd")}
    put(props, "acf/_", values)
    put(
        props,
        "_obja/0/_",
        {
            "obj_flags": 24,
            "v10_att_file_stl": "fpv31.obj",
            "v10_att_part": -1,
            "v10_att_phi_ref": 0.0,
            "v10_att_psi_ref": 0.0,
            "v10_att_the_ref": 0.0,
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
    parser = argparse.ArgumentParser(description="Fill a blank Plane Maker 11 aircraft.")
    parser.add_argument("blank", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    head, props, tail = read(args.blank)
    if FORMAT not in (line.strip() for line in head):
        parser.error(f"{args.blank} is not a '{FORMAT}' file: save the blank in Plane Maker 11")
    fill(props)
    if bad := [key for key, value in props.items() if "nan" in value.split("(")[0].lower()]:
        parser.error(f"not a number: {bad}")
    body = [f"P {key} {props[key]}" for key in sorted(props)]
    args.out.write_text("\n".join([*head, *body, *tail, ""]), encoding="utf-8", newline="\n")
    print(f"{args.out}: {len(props)} properties")


if __name__ == "__main__":
    main()
