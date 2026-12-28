"""FPV31 flying wing for X-Plane: 3D object, paint, airfoil and flight-model numbers.

    pixi run python aircraft/fpv31/fpv31.py

The aircraft is the owner's build of FPVTrond's FPV31. Dimensions, mass and section data come from
the owner's FPV31 repository (commit 39984e2): CAD/aero/avl, CAD/aero/cfd and CAD/aero/perf.
Anything measured nowhere is marked ESTIMATE.

Coordinates, in mm: s runs aft from the nose, h up from the mid-plane of the center sheet, x to the
right wing tip.
"""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "simple-cub"))
import simple_cub as kit

Outline = kit.Outline
RHO = 1.225

# --- Planform -------------------------------------------------------------------------------
HALF_SPAN = 392.0
NOTCH_X, ELEVON_X = 99.58, 120.59
WING_LE: Outline = [(0, 0), (39.72, 0), (HALF_SPAN, 314.64)]
WING_TE: Outline = [(0, 315.17), (NOTCH_X, 315.17), (ELEVON_X, 426.73), (HALF_SPAN, 565.19)]
ELEVON_CHORD = 50.55
MEAN_CHORD = 303.559  # mean aerodynamic chord, AVL's reference
SHEET, STACK = 2.5, 7.5  # half thickness: center sheet, and with the KFM layers
BEVELED = False  # the owner's flights so far had the square, as-cut leading edge
BEVEL = 50.0
STEP = 0.5  # KFM step, of the chord
# Winglet: leading edge by height, the same above and below; a 50 mm V-notch in the rear edge.
WINGLET_LE: Outline = [
    (0, 314.64), (0.5, 315.35), (4, 321.09), (8, 330.05), (12, 342.17), (16, 358.49),
    (20, 380.93), (23, 403.93), (26, 436.83), (28, 470.94), (29.3, 508.04),
]  # fmt: skip
WINGLET_H = 29.3
WINGLET_TE: Outline = [(0, 523.72), (WINGLET_H, 573.72)]

# --- Mass -----------------------------------------------------------------------------------
ALL_UP_G = 749.0  # 564 g weighed without the battery, 185 g ESTIMATE for the owner's 3S 2200
CG_S = 187.0
# kg m2 from FPV31.mass, with its 155 g battery near the CG. ESTIMATE: only
# the total was weighed, not where the weight sits.
I_ROLL, I_PITCH, I_YAW = 0.0090, 0.0096, 0.0185

# --- Power: owner's 2306 2450 kV motor with a 7x6 -------------------------------------------
MOTOR_KV = 2450.0
BATTERY_V = 11.1  # 3S, as the owner flew it
PROP_RADIUS = 7 * 25.4 / 2
PROP_PITCH = 6 * 25.4
PROP_S = 345.0
RESISTANCE_OHM = 0.08  # ESTIMATE: battery, ESC and motor together
IDLE_A = 1.0  # ESTIMATE
PROP_CT, PROP_CP = 0.10, 0.05  # ESTIMATE: static thrust and power coefficients
ZERO_THRUST_J = 1.15 * PROP_PITCH / (2 * PROP_RADIUS)  # ESTIMATE: advance ratio with no thrust

THROW_DEG = 30.0  # owner: about the most an elevon moves
# INAV's flying-wing mixer gives roll and pitch half of the servo travel each, so either axis
# alone moves the elevons 15 deg and both together 30.
AXIS_THROW_DEG = THROW_DEG / 2

# Owner: about 60 mph by GPS, level, full throttle, on 3S. The study's drag gives 35 m/s with this
# motor and a beveled leading edge, 29 m/s with the square one. The rest is spread over the wing as
# extra section drag. It holds the error of the power estimates too: 0.06 to 0.10 ohm moves it
# between about 0.024 and 0.003.
TOP_SPEED_MS = 26.8
EXTRA_CD = 0.012

FITTINGS_DRAG_CM2 = 24.0  # ESTIMATE from CAD/aero/perf: bay, cameras, motor, linkages
# Trimmed level flight, beveled leading edge, CAD/aero/perf: speed m/s, CD.
LEVEL_CD: Outline = [(10, 0.0767), (12, 0.0512), (14, 0.0417), (16, 0.0362), (20, 0.0309),
                     (25, 0.0287)]  # fmt: skip

# What a square leading edge adds to the section's cd: offset, and per unit of cl (CAD/aero/perf,
# from XFOIL). Its lift breaks near cl 0.6 at 5.5 deg.
SQUARE_CD = (0.020, 0.030)
SQUARE_BREAK = (5.5, 0.60)
SQUARE_CL_AT_8 = 0.65  # ESTIMATE

# --- Section: 2D RANS of the beveled, stepped section, CAD/aero/cfd (SST, Re 310k) ----------
# alpha deg, cl, cd, cm about the quarter chord with nose-up positive. The moment there is SU2's
# CMz, which is positive nose-down (lift behind the reference point), so its sign is turned here.
SECTION = [
    (0.0, 0.000, 0.0188, 0.0000),
    (2.0, 0.225, 0.0228, -0.0022),
    (4.0, 0.448, 0.0358, -0.0040),
    (6.0, 0.656, 0.0727, -0.0318),
    (8.0, 0.711, 0.1141, -0.0818),
]
SECTION_RE = 0.31  # million
PLATE_CD0 = 0.03  # ESTIMATE
PLATE_FROM_DEG = 20.0  # ESTIMATE: a stalled flat plate from here on, blended from 8 deg

# X-Plane 11.55 makes less lift and drag from this section on a wing swept 40 deg than the owner's
# AVL model and performance study give, and its propeller is more efficient than estimated here.
# These factors on the airfoil and on the motor's power bring it back to them. Found by flying it
# (28 Dec 2026). The airfoil factors fade out from 8 deg to FACTORS_TO_DEG: ending them at the stall
# made the lift drop by almost half there, where the CFD and XFOIL data stay nearly level.
XPLANE_LIFT, XPLANE_DRAG, XPLANE_POWER = 2.0, 1.3, 0.76
FACTORS_TO_DEG = 45.0  # ESTIMATE

# Stall corrections, for the airfoil file only: not physics but tuned by flying forced spins in
# X-Plane 11.55. Without them a stall locked into a flat spin of 570 deg/s to the ground, which the
# owner's aircraft has never done: X-Plane drags the wing that moves backwards further round.
# Force along the chord, backward positive, over alpha; and the least lift over alpha.
SPIN_CHORD_FORCE = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.4), (28.0, 0.4), (38.0, 0.0),
                    (55.0, -1.0), (115.0, -1.0), (140.0, 0.0), (180.0, 0.0)]  # fmt: skip
SPIN_LIFT = [(8.0, 1.3), (30.0, 1.3), (45.0, 0.9)]
# Moment added, nose-up positive: else it hung flat at 90 deg under power, like a parachute.
SPIN_MOMENT = [(0.0, 0.0), (35.0, 0.0), (60.0, -0.5), (120.0, -0.5), (160.0, 0.0), (180.0, 0.0)]

# The real aircraft is hand-launched and lands on its belly. The rig takes off from a runway, so
# the model stands on three small wheels, not drawn in the 3D object.
NOSE_WHEEL_S, MAIN_WHEEL_S, MAIN_WHEEL_X = 40.0, 230.0, 90.0
GROUND_DROP = 125.0  # mid-plane to the ground: 36 mm under the propeller
WHEEL_RADIUS = 20.0


def nose_cd(cl: float) -> float:
    """Drag the leading edge adds to the beveled section."""
    return 0.0 if BEVELED else SQUARE_CD[0] + SQUARE_CD[1] * abs(cl)


def section_rows() -> list[tuple[float, float, float, float]]:
    """alpha, cl, cd and cm of the section as built, 0 to 8 deg."""
    rows = SECTION
    if not BEVELED:
        at, cl = SQUARE_BREAK
        cd, cm = (kit.interp([(r[0], r[k]) for r in SECTION], at) for k in (2, 3))
        last = SECTION[-1]
        rows = [*[r for r in SECTION if r[0] < at], (at, cl, cd, cm)]
        rows.append((last[0], SQUARE_CL_AT_8, *last[2:]))
    return [(a, cl, cd + nose_cd(cl) + EXTRA_CD, cm) for a, cl, cd, cm in rows]


def chord(x: float) -> float:
    return kit.interp(WING_TE, x) - kit.interp(WING_LE, x)


def wing_area_mm2() -> float:
    n = 20000
    return 2 * sum(chord((k + 0.5) * HALF_SPAN / n) for k in range(n)) * HALF_SPAN / n


def surfaces() -> dict[str, kit.Trapezoid]:
    def front(x: float) -> float:
        return kit.interp(WING_LE, x)

    def back(x: float) -> float:
        return kit.interp(WING_TE, x)

    return {
        "center": kit.trapezoid(front, back, 0.0, WING_LE[1][0]),
        "notch": kit.trapezoid(front, back, WING_LE[1][0], ELEVON_X),
        "elevon panel": kit.trapezoid(front, back, ELEVON_X, HALF_SPAN),
        "winglet half": kit.trapezoid(
            lambda h: kit.interp(WINGLET_LE, h), lambda h: kit.interp(WINGLET_TE, h), 0.0, WINGLET_H
        ),
    }


def gyration_mm(inertia: float) -> float:
    return 1000 * math.sqrt(inertia / (ALL_UP_G / 1000))


# --- Power and speed ------------------------------------------------------------------------
def power(speed_ms: float = 0.0) -> kit.Power:
    """Full throttle at sea level: the rpm at which motor and propeller torque balance."""
    d = 2 * PROP_RADIUS / 1000
    newton_metre_per_a = 60 / (2 * math.pi * MOTOR_KV)

    def coefficients(n: float) -> tuple[float, float]:
        j = min(speed_ms / (n * d) / ZERO_THRUST_J, 1.0)
        return PROP_CT * (1 - j), PROP_CP * (1 - 0.55 * j**2)  # ESTIMATE: usual shapes

    low, high = 10.0, MOTOR_KV * BATTERY_V / 60
    for _ in range(60):
        n = (low + high) / 2
        torque = coefficients(n)[1] * RHO * n**2 * d**5 / (2 * math.pi)
        current = torque / newton_metre_per_a + IDLE_A
        faster = (BATTERY_V - current * RESISTANCE_OHM) * MOTOR_KV / 60 > n
        low, high = (n, high) if faster else (low, n)
    ct, cp = coefficients(n)
    return kit.Power(n * 60, ct * RHO * n**2 * d**4, cp * RHO * n**3 * d**5, n * PROP_PITCH / 1000)


def level_drag_n(speed_ms: float, extra_cd: float = EXTRA_CD) -> float:
    force = 0.5 * RHO * speed_ms**2 * wing_area_mm2() / 1e6  # per unit of coefficient
    cl = ALL_UP_G / 1000 * 9.81 / force
    return force * (kit.interp(LEVEL_CD, speed_ms) + nose_cd(cl) + extra_cd)


def top_speed_ms(extra_cd: float = EXTRA_CD) -> float:
    speed = 10.0
    while power(speed).thrust_n > level_drag_n(speed, extra_cd):
        speed += 0.1
    return speed


# --- Airfoil --------------------------------------------------------------------------------
def plate(alpha: float) -> tuple[float, float, float]:
    """Stalled flat plate, 0 to 180 deg: ESTIMATE. All its force is square to the plate."""
    a = math.radians(alpha)
    cl, cd = math.sin(2 * a), PLATE_CD0 + 2.0 * math.sin(a) ** 2
    normal = cl * math.cos(a) + cd * math.sin(a)
    centre = kit.interp([(PLATE_FROM_DEG, 0.40), (90.0, 0.50), (180.0, 0.75)], alpha)
    return cl, cd, -normal * (centre - 0.25)


def section(alpha: float, lift: float = 1.0, drag: float = 1.0) -> tuple[float, float, float]:
    """cl, cd and cm of the symmetrical section, -180 to 180 deg.

    ``lift`` and ``drag`` scale the attached range and fade to 1 at ``FACTORS_TO_DEG``."""
    a = abs(alpha)
    rows = section_rows()
    last = rows[-1][0]
    computed = [kit.interp([(row[0], row[k]) for row in rows], a) for k in (1, 2, 3)]
    share = min(max((a - last) / (PLATE_FROM_DEG - last), 0.0), 1.0)
    fade = min(max((FACTORS_TO_DEG - a) / (FACTORS_TO_DEG - last), 0.0), 1.0)
    cl, cd, cm = (
        (c + (p - c) * share) * (1 + (scale - 1) * fade)
        for c, p, scale in zip(computed, plate(a), (lift, drag, lift), strict=True)
    )
    if last < a < 90:
        # No suction at the leading edge once stalled: without this limit the section pulled itself
        # forward along its chord.
        cd = max(cd, cl * math.tan(math.radians(a)) + PLATE_CD0 * (a - last) / (90 - last))
    return (cl, cd, cm) if alpha >= 0 else (-cl, cd, -cm)


def xplane_section(alpha: float) -> tuple[float, float, float]:
    """The section as X-Plane needs it: scaled to fly like the targets, corrected in the stall."""
    a = abs(alpha)
    cl, cd, cm = section(a, XPLANE_LIFT, XPLANE_DRAG)
    along = kit.interp(SPIN_CHORD_FORCE, a)
    cl -= along * math.sin(math.radians(a))
    cm += kit.interp(SPIN_MOMENT, a)
    cd = max(cd + along * math.cos(math.radians(a)), PLATE_CD0)
    if SPIN_LIFT[0][0] < a < SPIN_LIFT[-1][0]:
        cl = max(cl, kit.interp(SPIN_LIFT, a))
    return (cl, cd, cm) if alpha >= 0 else (-cl, cd, -cm)


def alphas() -> list[float]:
    """X-Plane's table: every degree, every tenth between -20 and 20."""
    fine = [k / 10 for k in range(-200, 201)]
    return [*map(float, range(-180, -20)), *fine, *map(float, range(21, 181))]


def afl_text() -> str:
    t = 2 * STACK / 308.0  # at the mean chord
    # The outline Airfoil Maker draws: chord position from the quarter chord, height over thickness.
    sheet = SHEET / STACK / 2
    top = [(-0.25, 0.0), (-0.25, sheet), (-0.09, 0.5), (0.25, 0.5), (0.26, sheet), (0.75, sheet)]
    top.append((0.75, 0.0))
    if not BEVELED:
        top[1:3] = [(-0.25, 0.5), (-0.09, 0.5)]
    points = [*top, *[(x, -y) for x, y in reversed(top)]]
    slope = SECTION[2][1] / SECTION[2][0]
    knobs = [SECTION_RE, slope, 0.0, -8.0, 8.0, 5.0, 1.4, 1.3, 0.0, 1.4, 0.9,
             section_rows()[0][2], 0.0,
             0.03, 2.4, 0.0, 0.0, 0.0, 0.0, -6.0, 6.0, 0.08, 0.0, 0.0, -0.08]  # fmt: skip
    rows = [(a, *xplane_section(a)) for a in alphas()]
    lines = ["I", "1110 Version", "1234 device type code", f"{t:.6f}", "0.850000"]
    lines += [f"{x:.5f} {y:.5f}" for x, y in points]
    lines += ["1", " ".join(f"{k:.5f}" for k in knobs), "alpha cl cd cm:"]
    lines += [f"{a:6.1f} {cl:8.5f} {cd:8.5f} {cm:8.5f}" for a, cl, cd, cm in rows]
    return "\n".join([*lines, ""])


# --- Parts ----------------------------------------------------------------------------------
FOAM, ELEVON, BLACK, METAL, PLY = range(5)
PALETTE = [(236, 236, 232), (230, 90, 30), (30, 30, 32), (150, 152, 156), (206, 172, 120)]


def wing_ring(x: float, rear: float) -> list[kit.Point]:
    """Section from the leading edge to ``rear``: over the top going aft, back underneath."""
    le = kit.interp(WING_LE, abs(x))
    step = le + STEP * chord(abs(x))
    nose = SHEET if BEVELED else STACK
    top = [(le, nose), (le + BEVEL, STACK), (step, STACK), (step, SHEET), (rear, SHEET)]
    return [(x, h, s) for s, h in [*top, *[(s, -h) for s, h in reversed(top)]]]


def box(part: kit.Part, x: float, h0: float, h1: float, s0: float, s1: float) -> None:
    part.loft([[(-x, h0, s), (x, h0, s), (x, h1, s), (-x, h1, s)] for s in (s0, s1)])


def cylinder(part: kit.Part, radius: float, s0: float, s1: float) -> None:
    turns = [2 * math.pi * k / 16 for k in range(16)]
    part.loft([[(radius * math.cos(a), radius * math.sin(a), s) for a in turns] for s in (s0, s1)])


def build() -> list[kit.Part]:
    center = kit.Part("center", FOAM)
    xs = [0.0, WING_LE[1][0], NOTCH_X, ELEVON_X]
    center.loft([wing_ring(x, kit.interp(WING_TE, abs(x))) for x in [-x for x in xs[:0:-1]] + xs])
    panel = kit.Part("wing right", FOAM)
    ends = (ELEVON_X, HALF_SPAN)
    panel.loft([wing_ring(x, kit.interp(WING_TE, x) - ELEVON_CHORD) for x in ends])

    a, b = ((x, 0.0, kit.interp(WING_TE, x) - ELEVON_CHORD) for x in ends)
    d = math.dist(a, b)
    base = "sim/flightmodel/controls/wing3{0}_ail1def+sim/flightmodel/controls/wing3{0}_elv1def"
    elevon = kit.Part(
        "elevon right",
        ELEVON,
        pivot=a,
        axis=((b[0] - a[0]) / d, 0.0, (b[2] - a[2]) / d),
        dataref=base.format("r"),
        turn_deg=60.0,
    )
    rings = []
    for x in (ELEVON_X + 1, HALF_SPAN - 1):
        te = kit.interp(WING_TE, x)
        corners = [(te - ELEVON_CHORD + 1, SHEET), (te, SHEET), (te, -SHEET)]
        corners.append((te - ELEVON_CHORD + 1, -SHEET))
        rings.append([(x, h, s) for s, h in corners])
    elevon.loft(rings)

    winglet = kit.Part("winglet right", ELEVON)
    for sign in (1, -1):
        rear = [(WINGLET_TE[1][1], WINGLET_H), (WINGLET_TE[0][1], 0.0)]
        outline = [*[(s, h) for h, s in WINGLET_LE], *rear]
        kit.plate(winglet, [(HALF_SPAN + 2.5, sign * h, s) for s, h in outline], (5.0, 0.0, 0.0))

    bay, camera, motor = kit.Part("bay", PLY), kit.Part("camera", BLACK), kit.Part("motor", METAL)
    box(bay, 40.0, -15.0, 15.0, 5.0, 195.0)
    box(camera, 9.5, -9.5, 9.5, -8.0, 4.9)
    cylinder(motor, 14.0, 312.0, 337.0)
    prop = kit.Part(
        "propeller",
        BLACK,
        pivot=(0.0, 0.0, PROP_S),
        axis=(0.0, 0.0, -1.0),
        dataref="sim/flightmodel2/engines/prop_rotation_angle_deg[0]",
        turn_deg=360.0,
    )
    for side in (-1, 1):
        blade = []
        for r, half, twist in ((6.0, 6.0, 45.0), (45.0, 10.0, 28.0), (PROP_RADIUS, 4.0, 15.0)):
            c, t = math.cos(math.radians(twist)), math.sin(math.radians(twist))
            blade.append(
                [
                    (side * r, side * (u * half * c - v * t), PROP_S + u * half * t + v * c)
                    for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                ]
            )
        prop.loft(blade)
    return [
        center,
        panel,
        kit.mirrored(panel, "wing left"),
        elevon,
        kit.mirrored(elevon, "elevon left", base.format("l")),
        winglet,
        kit.mirrored(winglet, "winglet left"),
        bay,
        camera,
        motor,
        prop,
    ]


def obj_text() -> str:
    return kit.obj_text(build(), "fpv31.png", (0.0, 0.0, CG_S))


def panel_png() -> bytes:
    """A fully transparent instrument panel: without one X-Plane draws its default dashboard."""
    return kit.png_bytes(1024, 1024, [bytes(4 * 1024)] * 1024, alpha=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    out: Path = parser.parse_args().out
    (out / "fpv31.obj").write_text(obj_text(), encoding="ascii", newline="\n")
    (out / "fpv31.png").write_bytes(kit.paint_png(PALETTE))
    (out / "Panel_General.png").write_bytes(panel_png())
    (out / "FPV31 KFm-4.afl").write_text(afl_text(), encoding="ascii", newline="\n")
    p = power()
    print(f"wing {wing_area_mm2() / 1e4:.2f} dm2")
    print(f"full throttle: {p.rpm:.0f} rpm, {p.shaft_w:.0f} W shaft, {p.thrust_n:.1f} N static")
    print(f"level top speed: {top_speed_ms():.1f} m/s, {top_speed_ms(0.0):.1f} without EXTRA_CD")
    for v in (12.0, 16.0, 20.0):
        print(f"{v:.0f} m/s: {level_drag_n(v) * v / 0.5:.0f} W at 50 % propulsive efficiency")


if __name__ == "__main__":
    main()
