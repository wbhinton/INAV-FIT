"""Simple Cub for X-Plane: 3D object, paint and the numbers to type into Plane Maker.

Dimensions were measured from the FT Simple Cub v1.1 plan by Flite Test (1:1 vector sheets).
Anything the plan does not give is marked ESTIMATE. Run from the repository root:

    pixi run python aircraft/simple-cub/simple_cub.py

Plan coordinates, in mm: s runs aft from the fuselage nose, h up from the top of the fuselage
under the wing, x to the right wing tip.
"""

import argparse
import itertools
import math
import struct
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

Point = tuple[float, float, float]
Outline = Sequence[tuple[float, float]]

# --- Plan dimensions (mm) -------------------------------------------------------------------
FOAM = 5.0
WING_LE_S = 152.2
CG_BEHIND_LE = 45.0  # specs page
HINGE_S = 660.5  # elevator and rudder hinge line, at the end of the fuselage
FUSELAGE_HALF_WIDTH = 30.0
TAPER_START_S = 380.0
TAIL_HALF_WIDTH = 8.0
FUSELAGE_TOP: Outline = [
    (0, -70.6), (3, -61), (9.9, -53.6), (19.9, -48.7), (30.7, -46.3), (105.1, -40),
    (152.2, 0), (660.5, 0),
]  # fmt: skip
FUSELAGE_BOTTOM: Outline = [
    (0, -70.6), (1.3, -81.7), (5.8, -91.9), (12.4, -101), (20.4, -108.9), (29.3, -115.6),
    (53.1, -127.9), (78.6, -136.3), (104.7, -142), (140.2, -146.5), (166.9, -147.5),
    (211.4, -145.1), (660.5, -50.3),
]  # fmt: skip

WING_HALF = 486.6  # flat, along the panel
LOWER_SKIN_HALF = 367.0  # outboard of this the wing is a single sheet
DIHEDRAL_DEG = 6.6  # dihedral gauge G2, each side
DIHEDRAL_BREAK_X = 28.0
# Flat distance behind the leading edge, against distance along the panel.
WING_LE: Outline = [
    (0, 0), (380, 0), (418, 1), (436, 4.3), (453, 11.3), (467.6, 22.5), (478.1, 37.6),
    (484.1, 55), (486.6, 73.2),
]  # fmt: skip
WING_TE: Outline = [
    (0, 209.1), (358.6, 209.1), (379.5, 207.2), (399.9, 202.3), (417.1, 195.6), (433.1, 186.6),
    (447.6, 175.3), (460.2, 161.9), (470.4, 146.6), (478.3, 130), (483.5, 112.4), (486.6, 94.2),
]  # fmt: skip
# Folded upper skin: flat distance -> (chord position, height). The folds are at 50 and 81.4 mm;
# the height is the spar plus both skins.
UPPER_SKIN = [(0.0, 0.0, 8.0), (50.0, 47.0, 25.0), (81.4, 78.4, 25.0), (209.1, 204.5, 5.0)]
LOWER_SKIN_END = 150.0
AILERON_CHORD = 47.0
AILERON_X = (54.0, 460.0)

STAB_H = -10.0
STAB_FRONT: Outline = [
    (0, 82.6), (13.7, 82.6), (38.7, 80.2), (63.5, 75.7), (87.8, 68.8), (111.3, 59.6),
    (128.1, 51), (143.8, 40.6), (157.9, 28), (168.8, 12.6), (171.9, 0),
]  # fmt: skip
ELEVATOR_REAR: Outline = [
    (9.1, 0), (9.1, 13.3), (15.4, 31), (27.6, 45.3), (44.1, 54.3), (62.6, 58.3), (81.5, 58.7),
    (100.2, 56.8), (118.7, 52.9), (136.5, 46.6), (152.8, 37), (165.6, 23.2), (171.9, 5.7),
    (171.9, 0),
]  # fmt: skip
# (behind the hinge, height)
FIN: Outline = [
    (-104.9, 0), (-46.3, 101), (-41.8, 108), (-36.3, 114.4), (-29.7, 119.8), (-22.5, 123.9),
    (-14.6, 126.8), (-6.3, 128.2), (0, 128.2), (0, 0),
]  # fmt: skip
RUDDER: Outline = [
    (0, 128.2), (10.3, 126.8), (18.2, 123.8), (25.4, 119.5), (31.5, 113.7), (36.3, 106.8),
    (38.6, 100.5), (70.1, 5.4), (72.2, -2.5), (72.2, -10.7), (70.2, -18.6), (66.1, -25.7),
    (60.3, -31.4), (53.4, -35.9), (44.5, -40), (25.7, -45.8), (0, -51.1),
]  # fmt: skip

GEAR_S = 166.3
GEAR_HALF_SPREAD = 107.6  # wire bending gauge G4
GEAR_DROP = 98.8
WHEEL_X = GEAR_HALF_SPREAD + 25.0
WHEEL_RADIUS = 32.0  # ESTIMATE
TAIL_WHEEL = (650.0, -70.0, 12.0)  # ESTIMATE: s, h, radius
PROP_S = -42.0  # published length 775 mm, less the fuselage and rudder
# The owner's built aircraft had a 1200 kV motor on 3S with a 7x5; the model uses an 8x6.
MOTOR_KV = 1200.0
BATTERY_V = 11.1
PROP_RADIUS = 8 * 25.4 / 2
PROP_PITCH = 6 * 25.4
LOADED_RPM_RATIO = 0.70  # ESTIMATE: full-throttle rpm against no-load rpm
PROP_CT, PROP_CP = 0.10, 0.05  # ESTIMATE: static thrust and power coefficients
THROW_DEG = 12.0  # specs page

CG_S = WING_LE_S + CG_BEHIND_LE
ORIGIN_H = -60.0  # height of the model origin; the origin is at CG_S

# --- Mass (g) -------------------------------------------------------------------------------
ALL_UP_G = 750.0  # owner's figure for the aircraft they built, power system included


@dataclass(frozen=True)
class Mass:
    """One item: mass in g, centre in mm, and its extent in mm for its own inertia."""

    name: str
    g: float
    s: float
    h: float
    x: float = 0.0
    size_x: float = 0.0
    size_s: float = 0.0


# ESTIMATE: the split. The battery takes what is left, and sits where the CG needs it.
MASSES = [
    Mass("wing", 120, 245, 12, size_x=965, size_s=205),
    Mass("fuselage", 85, 270, -75, size_s=660),
    Mass("tail", 25, 650, 15, size_x=300, size_s=140),
    Mass("motor and prop", 75, -25, -80),
    Mass("power pod and ESC", 35, 40, -80),
    Mass("servos and linkage", 50, 260, -30),
    Mass("landing gear", 60, 166, -215, size_x=265),
    Mass("INAV electronics", 80, 230, -50),
]


@dataclass(frozen=True)
class MassProperties:
    battery: Mass
    cg_h: float
    roll_mm: float  # radii of gyration
    pitch_mm: float
    yaw_mm: float


def mass_properties() -> MassProperties:
    g = ALL_UP_G - sum(m.g for m in MASSES)
    s = (ALL_UP_G * CG_S - sum(m.g * m.s for m in MASSES)) / g
    battery = Mass("battery", g, s, -100.0, size_s=100)
    items = [*MASSES, battery]
    h = sum(m.g * m.h for m in items) / ALL_UP_G
    x2 = sum(m.g * (m.x**2 + m.size_x**2 / 12) for m in items) / ALL_UP_G
    s2 = sum(m.g * ((m.s - CG_S) ** 2 + m.size_s**2 / 12) for m in items) / ALL_UP_G
    h2 = sum(m.g * (m.h - h) ** 2 for m in items) / ALL_UP_G
    return MassProperties(battery, h, math.sqrt(x2 + h2), math.sqrt(s2 + h2), math.sqrt(x2 + s2))


# --- Geometry helpers -----------------------------------------------------------------------
def interp(outline: Outline, at: float) -> float:
    """Linear interpolation, clamped at both ends."""
    if at <= outline[0][0]:
        return outline[0][1]
    for (a, va), (b, vb) in itertools.pairwise(outline):
        if at <= b:
            return va + (vb - va) * (at - a) / (b - a) if b > a else vb
    return outline[-1][1]


def upper_skin(flat: float) -> tuple[float, float]:
    """Chord position and height of the upper skin, from the flat distance."""
    return (
        interp([(f, c) for f, c, _ in UPPER_SKIN], flat),
        interp([(f, h) for f, _, h in UPPER_SKIN], flat),
    )


def wing_point(x: float, chord: float, h: float) -> Point:
    """Panel coordinates to (x, h, s), bent up at the dihedral break. x >= 0."""
    if x <= DIHEDRAL_BREAK_X:
        return (x, h, WING_LE_S + chord)
    a = math.radians(DIHEDRAL_DEG)
    out = x - DIHEDRAL_BREAK_X
    return (
        DIHEDRAL_BREAK_X + out * math.cos(a) - h * math.sin(a),
        out * math.sin(a) + h * math.cos(a),
        WING_LE_S + chord,
    )


@dataclass
class Part:
    """Triangles, counter-clockwise seen from outside, optionally turning about a pivot."""

    name: str
    color: int
    tris: list[tuple[Point, Point, Point]] = field(default_factory=list)
    pivot: Point | None = None
    axis: Point = (0.0, 0.0, 0.0)
    dataref: str = ""
    turn_deg: float = 90.0

    def face(self, points: Sequence[Point]) -> None:
        self.tris += [(points[0], b, c) for b, c in itertools.pairwise(points[1:])]

    def loft(self, rings: Sequence[Sequence[Point]]) -> None:
        """Skin closed rings of equal length, cap the ends, and turn the solid outside out."""
        tris: list[tuple[Point, Point, Point]] = []
        for r0, r1 in itertools.pairwise(rings):
            for k in range(len(r0)):
                n = (k + 1) % len(r0)
                tris += [(r0[k], r0[n], r1[n]), (r0[k], r1[n], r1[k])]
        first, last = rings[0], rings[-1]
        tris += [(first[0], c, b) for b, c in itertools.pairwise(first[1:])]
        tris += [(last[0], b, c) for b, c in itertools.pairwise(last[1:])]
        if volume(tris) < 0:
            tris = [(a, c, b) for a, b, c in tris]
        self.tris += tris

    def visible(self) -> list[tuple[Point, Point, Point]]:
        """The triangles worth drawing: folded outlines leave some with no area."""
        return [t for t in self.tris if area(*t) > 1e-6]


def cross(a: Point, b: Point, c: Point) -> Point:
    u = [b[k] - a[k] for k in range(3)]
    w = [c[k] - a[k] for k in range(3)]
    return (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])


def area(a: Point, b: Point, c: Point) -> float:
    return math.hypot(*cross(a, b, c)) / 2


def normal(a: Point, b: Point, c: Point) -> Point:
    n = cross(a, b, c)
    size = math.hypot(*n)
    return (n[0] / size, n[1] / size, n[2] / size)


def volume(tris: Sequence[tuple[Point, Point, Point]]) -> float:
    """Signed volume of a closed surface: positive when its faces point outward."""
    o = tris[0][0]
    total = 0.0
    for a, b, c in tris:
        n = cross(o, a, b)
        total += sum(n[k] * (c[k] - o[k]) for k in range(3)) / 6
    return total


def add_box(part: Part, a: Point, b: Point, half: float) -> None:
    """A square bar from a to b, for bars lying roughly in the x-h plane."""
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    nx, nh = -(b[1] - a[1]) / d * half, (b[0] - a[0]) / d * half
    part.loft(
        [
            [
                (p[0] + i * nx, p[1] + i * nh, p[2] + j * half)
                for i, j in ((1, 1), (1, -1), (-1, -1), (-1, 1))
            ]
            for p in (a, b)
        ],
    )


def add_wheel(part: Part, at: Point, radius: float, half_width: float) -> None:
    sides = 20
    part.loft(
        [
            [
                (
                    at[0] + dx,
                    at[1] + radius * math.cos(2 * math.pi * k / sides),
                    at[2] + radius * math.sin(2 * math.pi * k / sides),
                )
                for k in range(sides)
            ]
            for dx in (-half_width, half_width)
        ],
    )


def mirrored(part: Part, name: str, dataref: str = "") -> Part:
    def flip(p: Point) -> Point:
        return (-p[0], p[1], p[2])

    return Part(
        name,
        part.color,
        [(flip(a), flip(c), flip(b)) for a, b, c in part.tris],
        flip(part.pivot) if part.pivot else None,
        (part.axis[0], -part.axis[1], -part.axis[2]),
        dataref or part.dataref,
        part.turn_deg,
    )


# --- Parts ----------------------------------------------------------------------------------
FOAM_BROWN, STRIPE, BLACK, METAL, GLASS = range(5)
PALETTE = [(201, 164, 110), (196, 60, 40), (30, 30, 32), (150, 152, 156), (52, 64, 78)]


def fuselage() -> list[Part]:
    body, glass = Part("fuselage", FOAM_BROWN), Part("windshield", GLASS)
    stations = sorted({s for s, _ in [*FUSELAGE_TOP, *FUSELAGE_BOTTOM]} | {TAPER_START_S})
    rings = []
    for s in stations:
        top, bottom = interp(FUSELAGE_TOP, s), interp(FUSELAGE_BOTTOM, s)
        w = interp([(TAPER_START_S, FUSELAGE_HALF_WIDTH), (HINGE_S, TAIL_HALF_WIDTH)], s)
        rings.append([(-w, top, s), (w, top, s), (w, bottom, s), (-w, bottom, s)])
    body.loft(rings)
    w = FUSELAGE_HALF_WIDTH - 3
    glass.face([(-w, -39, 107), (-w, -2, 150.6), (w, -2, 150.6), (w, -39, 107)])
    glass.tris = [
        tuple((p[0], p[1] + 0.8, p[2] - 0.8) for p in t)  # type: ignore[misc]
        for t in glass.tris
    ]
    for side in (-1, 1):
        x = side * (FUSELAGE_HALF_WIDTH + 0.5)
        window = [(x, -12.0, 160.0), (x, -12.0, 290.0), (x, -50.0, 250.0), (x, -50.0, 125.0)]
        glass.face(window if side > 0 else window[::-1])
    return [body, glass]


def wing_ring(x: float, first: float, last: float) -> list[Point]:
    """Section at x between two flat distances: upper skin going aft, then the underside."""
    le, te = interp(WING_LE, x), interp(WING_TE, x)
    first, last = max(first, le), min(last, te)
    flats = [first + (last - first) * k / 12 for k in range(13)]
    flats = sorted(min(max(f, first), last) for f in [*flats, 50.0, 81.4])
    upper = [upper_skin(f) for f in flats]
    lower = []
    for c, h in upper:
        sheet = h - FOAM
        closed = 0.0 if c <= LOWER_SKIN_END else interp([(150, 0), (163, sheet)], c)
        lower.append((c, closed if x <= LOWER_SKIN_HALF else sheet))
    return [wing_point(x, c, h) for c, h in [*upper, *lower[::-1]]]


def wing() -> list[Part]:
    panel = Part("wing right", FOAM_BROWN)
    hinge = WING_TE[0][1] - AILERON_CHORD
    tips = [417.1, 433.1, 447.6, 460.0, 470.4, 478.3, 483.5, WING_HALF]
    spans = [
        ([0.0, DIHEDRAL_BREAK_X, AILERON_X[0]], 999.0),
        ([AILERON_X[0], 200.0, LOWER_SKIN_HALF], hinge),
        ([LOWER_SKIN_HALF + 0.01, 399.9, *tips[:4]], hinge),
        (tips[3:], 999.0),
    ]
    for xs, last in spans:
        panel.loft([wing_ring(x, 0.0, last) for x in xs])

    chord, h = upper_skin(hinge)
    a, b = (wing_point(x, chord, h) for x in AILERON_X)
    d = math.dist(a, b)
    aileron = Part(
        "aileron right",
        STRIPE,
        pivot=a,
        axis=((b[0] - a[0]) / d, (b[1] - a[1]) / d, (b[2] - a[2]) / d),
        dataref="sim/flightmodel/controls/wing1r_ail1def",
    )
    xs = [AILERON_X[0] + 1, 200.0, 379.5, 399.9, 417.1, 433.1, 447.6, AILERON_X[1] - 1]
    rings = []
    for x in xs:
        ends = [upper_skin(hinge + 1), upper_skin(max(interp(WING_TE, x), hinge + 1.5))]
        section = [ends[0], ends[1], (ends[1][0], ends[1][1] - 3), (ends[0][0], ends[0][1] - FOAM)]
        rings.append([wing_point(x, c, y) for c, y in section])
    aileron.loft(rings)
    return [
        panel,
        mirrored(panel, "wing left"),
        aileron,
        mirrored(aileron, "aileron left", "sim/flightmodel/controls/wing1l_ail1def"),
    ]


def plate(part: Part, points: Sequence[Point], thick: Point) -> None:
    """Extrude a convex outline by +/- half of thick."""
    part.loft(
        [[(p[0] + k * thick[0], p[1] + k * thick[1], p[2]) for p in points] for k in (-0.5, 0.5)],
    )


def tail() -> list[Part]:
    flat, upright = (0.0, FOAM, 0.0), (FOAM, 0.0, 0.0)
    stab = Part("stabilizer right", FOAM_BROWN)
    front = [(x, STAB_H, HINGE_S - d) for x, d in STAB_FRONT]
    plate(stab, [(0.0, STAB_H, HINGE_S), *front], flat)
    elevator = Part(
        "elevator right",
        STRIPE,
        pivot=(0.0, STAB_H, HINGE_S),
        axis=(1.0, 0.0, 0.0),
        dataref="sim/flightmodel/controls/hstab1_elv1def",
    )
    plate(elevator, [(x, STAB_H, HINGE_S + 1 + d) for x, d in ELEVATOR_REAR], flat)
    fin = Part("fin", FOAM_BROWN)
    plate(fin, [(0.0, h, HINGE_S + d) for d, h in FIN], upright)
    rudder = Part(
        "rudder",
        STRIPE,
        pivot=(0.0, 0.0, HINGE_S),
        axis=(0.0, 1.0, 0.0),
        dataref="sim/flightmodel/controls/vstab1_rud1def",
    )
    plate(rudder, [(0.0, h, HINGE_S + 1 + d) for d, h in RUDDER], upright)
    left = [mirrored(stab, "stabilizer left"), mirrored(elevator, "elevator left")]
    return [stab, elevator, *left, fin, rudder]


def gear_and_power() -> list[Part]:
    bottom = interp(FUSELAGE_BOTTOM, GEAR_S)
    axle_h = bottom - GEAR_DROP
    wire, wheels = Part("gear wire", METAL), Part("wheels", BLACK)
    for side in (-1, 1):
        elbow = (side * GEAR_HALF_SPREAD, axle_h, GEAR_S)
        add_box(wire, (0.0, bottom, GEAR_S), elbow, 1.5)
        add_box(wire, elbow, (side * WHEEL_X, axle_h, GEAR_S), 1.5)
        add_wheel(wheels, (side * WHEEL_X, axle_h, GEAR_S), WHEEL_RADIUS, 10)
    s, h, radius = TAIL_WHEEL
    add_box(wire, (0.0, interp(FUSELAGE_BOTTOM, s), s), (0.01, h, s), 1.5)
    add_wheel(wheels, (0.0, h, s), radius, 4)

    motor = Part("motor", METAL)
    rings = [
        [(r * math.cos(k * math.pi / 8), -80 + r * math.sin(k * math.pi / 8), s) for k in range(16)]
        for s, r in ((PROP_S - 8, 4.0), (PROP_S + 6, 14.0), (12.0, 14.0))
    ]
    motor.loft(rings)
    prop = Part(
        "propeller",
        BLACK,
        pivot=(0.0, -80.0, PROP_S),
        axis=(0.0, 0.0, -1.0),
        dataref="sim/flightmodel2/engines/prop_rotation_angle_deg[0]",
        turn_deg=360.0,
    )
    for side in (-1, 1):
        blade = []
        for r, half, twist in ((6.0, 6.0, 45.0), (45.0, 11.0, 24.0), (PROP_RADIUS, 5.0, 10.0)):
            c, t = math.cos(math.radians(twist)), math.sin(math.radians(twist))
            blade.append(
                [
                    (side * r, -80 + side * (u * half * c - v * t), PROP_S + u * half * t + v * c)
                    for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                ]
            )
        prop.loft(blade)
    return [wire, wheels, motor, prop]


def build() -> list[Part]:
    return [*fuselage(), *wing(), *tail(), *gear_and_power()]


# --- Output ---------------------------------------------------------------------------------
def to_xplane(p: Point, origin: Point = (0.0, ORIGIN_H, CG_S)) -> Point:
    """Plan mm to X-Plane metres: x right, y up, z aft."""
    return ((p[0] - origin[0]) / 1000, (p[1] - origin[1]) / 1000, (p[2] - origin[2]) / 1000)


def obj_text(
    parts: Sequence[Part],
    texture: str = "simple_cub.png",
    origin: Point = (0.0, ORIGIN_H, CG_S),
) -> str:
    vertices: list[str] = []
    commands: list[str] = []
    for part in parts:
        start = len(vertices)
        u = (part.color + 0.5) / 8
        for tri in part.visible():
            n = normal(*tri)
            for p in (tri[0], tri[2], tri[1]):  # X-Plane faces are clockwise
                x, y, z = to_xplane(p, part.pivot or origin)
                vertices.append(
                    f"VT {x:.6f} {y:.6f} {z:.6f} {n[0]:.4f} {n[1]:.4f} {n[2]:.4f} {u:.4f} 0.5"
                )
        draw = f"TRIS {start} {len(vertices) - start}"
        commands.append(f"# {part.name}")
        if part.pivot:
            x, y, z = to_xplane(part.pivot, origin)
            at = f"{x:.6f} {y:.6f} {z:.6f}"
            ax = " ".join(f"{a:.6f}" for a in part.axis)
            t = part.turn_deg
            low = 0.0 if t >= 360 else -t
            commands += [
                "ANIM_begin",
                f"ANIM_trans {at} {at} 0 0 none",
                *[
                    f"ANIM_rotate {ax} {low:g} {t:g} {low:g} {t:g} {dataref}"
                    for dataref in part.dataref.split("+")  # mixed controls add up
                ],
                draw,
                "ANIM_end",
            ]
        else:
            commands.append(draw)
    count = len(vertices)
    lines = ["A", "800", "OBJ", "", f"TEXTURE {texture}", f"POINT_COUNTS {count} 0 0 {count}"]
    lines += ["", *vertices, ""]
    for i in range(0, count - count % 10, 10):
        lines.append("IDX10 " + " ".join(str(k) for k in range(i, i + 10)))
    lines += [f"IDX {k}" for k in range(count - count % 10, count)]
    return "\n".join([*lines, "", *commands, ""])


def png_bytes(width: int, height: int, rows: Sequence[bytes], alpha: bool = False) -> bytes:
    """8-bit RGB, or RGBA with ``alpha``."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\0" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def paint_png(palette: Sequence[tuple[int, int, int]] = PALETTE) -> bytes:
    """Eight vertical swatches, one per palette colour."""
    colors = [*palette, *[(255, 255, 255)] * (8 - len(palette))]
    row = b"".join(bytes(c) * 16 for c in colors)
    return png_bytes(128, 128, [row] * 128)


@dataclass(frozen=True)
class Trapezoid:
    """Straight-tapered panel with the area and spanwise centroid of the real outline."""

    span: float
    root: float
    tip: float
    area: float
    quarter_s: float  # root quarter chord
    sweep_deg: float  # of the quarter-chord line


def trapezoid(
    front: Callable[[float], float], back: Callable[[float], float], x0: float, x1: float
) -> Trapezoid:
    n = 2000
    span = x1 - x0
    dx = span / n
    xs = [(k + 0.5) * dx for k in range(n)]
    chords = [back(x0 + x) - front(x0 + x) for x in xs]
    size = sum(chords) * dx
    moment = sum(c * x for c, x in zip(chords, xs, strict=True)) * dx
    tip = 6 * moment / span**2 - 2 * size / span
    quarters = [front(x0 + x) + c / 4 for c, x in zip(chords, xs, strict=True)]
    mean_x = moment / size
    mean_q = sum(q * c for q, c in zip(quarters, chords, strict=True)) * dx / size
    top = sum(c * (x - mean_x) * (q - mean_q) for x, c, q in zip(xs, chords, quarters, strict=True))
    slope = top / sum(c * (x - mean_x) ** 2 for x, c in zip(xs, chords, strict=True))
    return Trapezoid(
        span,
        2 * size / span - tip,
        tip,
        size,
        mean_q - slope * mean_x,
        math.degrees(math.atan(slope)),
    )


WING_SPLIT_X = 380.0


def surfaces() -> dict[str, Trapezoid]:
    def wing_front(x: float) -> float:
        return WING_LE_S + upper_skin(interp(WING_LE, x))[0]

    def wing_back(x: float) -> float:
        return WING_LE_S + upper_skin(interp(WING_TE, x))[0]

    fin_front = [(h, HINGE_S + d) for d, h in FIN[:-1]]
    rudder_back = sorted((h, HINGE_S + d) for d, h in RUDDER)
    return {
        "wing inner": trapezoid(wing_front, wing_back, 0.0, WING_SPLIT_X),
        "wing tip": trapezoid(wing_front, wing_back, WING_SPLIT_X, WING_HALF),
        "horizontal tail": trapezoid(
            lambda x: HINGE_S - interp(STAB_FRONT, x),
            lambda x: HINGE_S + interp(ELEVATOR_REAR, x),
            0.0,
            STAB_FRONT[-1][0],
        ),
        "fin and rudder": trapezoid(
            lambda h: interp(fin_front, h), lambda h: interp(rudder_back, h), 0.0, FIN[-2][1]
        ),
    }


@dataclass(frozen=True)
class Power:
    """Full throttle, standing still, at sea level."""

    rpm: float
    thrust_n: float
    shaft_w: float
    pitch_speed_ms: float


def power() -> Power:
    rpm = MOTOR_KV * BATTERY_V * LOADED_RPM_RATIO
    n, d, rho = rpm / 60, 2 * PROP_RADIUS / 1000, 1.225
    return Power(
        rpm,
        PROP_CT * rho * n**2 * d**4,
        PROP_CP * rho * n**3 * d**5,
        n * PROP_PITCH / 1000,
    )


def ground_angle_deg() -> float:
    main_h = interp(FUSELAGE_BOTTOM, GEAR_S) - GEAR_DROP - WHEEL_RADIUS
    s, h, radius = TAIL_WHEEL
    return math.degrees(math.atan2(h - radius - main_h, s - GEAR_S))


def plane_maker_table() -> str:
    ft, mass, pw = 304.8, mass_properties(), power()
    out = [
        "| Panel | Semi-length ft | Root chord ft | Tip chord ft | Sweep deg | Dihedral deg "
        "| Root long arm ft | Root lat arm ft | Root vert arm ft |",
        "| --- " * 9 + "|",
    ]
    angle = math.radians(DIHEDRAL_DEG)
    out_x = WING_SPLIT_X - DIHEDRAL_BREAK_X
    places = {
        "wing inner": (DIHEDRAL_DEG, 0.0, 12.0),
        "wing tip": (
            DIHEDRAL_DEG,
            DIHEDRAL_BREAK_X + out_x * math.cos(angle),
            12.0 + out_x * math.sin(angle),
        ),
        "horizontal tail": (0.0, 0.0, STAB_H),
        "fin and rudder": (90.0, 0.0, 0.0),
    }
    for name, t in surfaces().items():
        dihedral, x, h = places[name]
        out.append(
            f"| {name} | {t.span / ft:.3f} | {t.root / ft:.3f} | {t.tip / ft:.3f} "
            f"| {t.sweep_deg:.1f} | {dihedral:.1f} | {(t.quarter_s - CG_S) / ft:.3f} "
            f"| {x / ft:.3f} | {(h - ORIGIN_H) / ft:.3f} |"
        )
    wheel_h = interp(FUSELAGE_BOTTOM, GEAR_S) - GEAR_DROP
    s, h, radius = TAIL_WHEEL
    hinge = AILERON_CHORD / WING_TE[0][1]
    out += [
        "",
        "| Other values | |",
        "| --- | --- |",
        f"| Weight | {ALL_UP_G / 453.592:.3f} lb |",
        f"| CG | long 0.000 ft, vert {(mass.cg_h - ORIGIN_H) / ft:.3f} ft |",
        f"| Radii of gyration (estimate) | roll {mass.roll_mm / ft:.3f}, "
        f"pitch {mass.pitch_mm / ft:.3f}, yaw {mass.yaw_mm / ft:.3f} ft |",
        f"| Control throws | {THROW_DEG:g} deg each way on every surface |",
        f"| Ailerons | {hinge:.0%} of chord, {AILERON_X[0] / ft:.3f} to {AILERON_X[1] / ft:.3f} ft "
        "along the panel |",
        "| Elevator, rudder | 41% and 40% of root chord |",
        f"| Main wheels | long {(GEAR_S - CG_S) / ft:.3f}, lat {WHEEL_X / ft:.3f}, "
        f"vert {(wheel_h - ORIGIN_H) / ft:.3f} ft, radius {WHEEL_RADIUS / ft:.3f} ft |",
        f"| Tail wheel | long {(s - CG_S) / ft:.3f}, lat 0, vert {(h - ORIGIN_H) / ft:.3f} ft, "
        f"radius {radius / ft:.3f} ft |",
        f"| Propeller | long {(PROP_S - CG_S) / ft:.3f}, vert {(-80 - ORIGIN_H) / ft:.3f} ft, "
        f"radius {PROP_RADIUS / ft:.3f} ft, pitch {PROP_PITCH / 25.4:g} in, 2 blades |",
        f"| Motor at full throttle (estimate) | {pw.rpm:.0f} rpm, {pw.shaft_w:.0f} W "
        f"({pw.shaft_w / 745.7:.3f} hp) at the shaft, {pw.thrust_n:.1f} N static thrust, "
        f"pitch speed {pw.pitch_speed_ms:.0f} m/s |",
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    out: Path = parser.parse_args().out
    parts = build()
    (out / "simple_cub.obj").write_text(obj_text(parts), encoding="ascii", newline="\n")
    (out / "simple_cub.png").write_bytes(paint_png())
    (out / "plane-maker.md").write_text(
        "# Plane Maker values\n\nGenerated by `simple_cub.py`. Arms are from the model origin, "
        "which is at the plan's CG station: aft, right and up are positive.\n\n"
        + plane_maker_table(),
        encoding="utf-8",
        newline="\n",
    )
    print(f"{sum(len(p.visible()) for p in parts)} triangles in {len(parts)} parts")
    print(plane_maker_table())


if __name__ == "__main__":
    main()
