"""INAV-FIT bench stand, built with FreeCAD.

Open-top stand for the HITL rig electronics: the Skystars F722 HD Pro 4 flight
controller, the ESP32-S3 SuperMini, the ELRS receiver and its antenna. Both USB-C
ports (FC and ESP32-S3) stay reachable.

Run it with FreeCAD's own Python, not pixi (FreeCAD is not a project dependency):

    freecadcmd bench_stand.py                      # Linux / FreeCAD AppImage
    & "C:\\Program Files\\FreeCAD 1.0\\bin\\freecadcmd.exe" bench_stand.py   # Windows

or open it in the FreeCAD GUI with Macro > Macros... > Execute. It writes
bench_stand.FCStd (one named object per feature, plus the fused part),
bench_stand.step and bench_stand.stl next to this file.

Change sizes in the PARAMETERS block and run it again. All dimensions in mm.
X runs left to right along the plate, Y front to back, Z up.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import FreeCAD as App  # type: ignore[import-not-found]
import Mesh  # type: ignore[import-not-found]
import Part  # type: ignore[import-not-found]

V = App.Vector

# --- PARAMETERS ----------------------------------------------------------------

# Layout, compact: the FC sits on standoffs with the receiver under it, the ESP32-S3
# beside it with its USB-C off the +X edge, and the dipole along the front (-Y) edge.

# Base plate
PLATE_L = 68.0  # X
PLATE_W = 47.0  # Y
PLATE_T = 3.0
PLATE_R = 5.0  # corner radius
PLATE_CHAMFER = 0.8  # top edge
LABEL = "INAV-FIT"  # engraved on top ("" = none)
LABEL_SIZE = 4.0
LABEL_X, LABEL_Y = 44.0, 11.0  # lower left of the text, front right of the plate

# Flight controller (30.5 x 30.5 mm M3 pattern per retailer listings; square, can face any way)
FC_X, FC_Y = 22.0, 25.5  # board centre
FC_BOARD = 37.0  # outline, only for the preview ghost
FC_HOLE_SPACING = 30.5
FC_STANDOFF_H = 10.0  # board underside above the plate
FC_STANDOFF_D = 7.0
# "self_tap": M3 threads straight into the plastic; "insert": M3 heat-set insert;
# "nut": M3 nylon screw through, nut trapped underneath.
FC_MOUNT = "self_tap"
FC_HOLE_D = {"self_tap": 2.7, "insert": 4.0, "nut": 3.3}[FC_MOUNT]

# ESP32-S3 SuperMini (USB-C on a short edge, points off the +X edge)
ESP_PCB_L = 22.6  # along the USB axis; 23.5 with the USB-C overhang
ESP_PCB_W = 18.0
ESP_PCB_T = 1.0
ESP_USB_W = 9.3  # USB-C shell width, centred on the short edge
ESP_FIT = 0.3  # clearance per side
ESP_Y = 31.0  # pocket centre line; wire exit clear of the back-right standoff
ESP_SUPPORT_H = 4.0  # PCB underside above the plate
ESP_RELIEF_W = 3.0  # channels under the pin rows for header or wire tails
ESP_WALL = 1.6
ESP_STOP_T = 1.2  # corner stops beside the USB-C
ESP_LIP = 1.4  # wall height above the PCB top

# ELRS receiver pocket (receiver 23 x 13 mm, u.FL dipole antenna)
RX_L, RX_W = 23.0, 13.0  # receiver length (X) and width (Y)
RX_FIT = 0.3  # clearance per side
RX_IN_L, RX_IN_W = RX_L + 2 * RX_FIT, RX_W + 2 * RX_FIT
RX_H = 5.0  # wall height above the plate
RX_WALL = 1.6
RX_X, RX_Y = FC_X, FC_Y  # under the FC, between the standoffs

# Antenna: two snap clips hold the dipole horizontally along the front edge
ANT_LEN = 53.0  # dipole tip to tip
ANT_D = 2.0  # dipole element diameter (measure yours, heat-shrink included)
ANT_X0 = 6.0  # left tip
ANT_Y = 4.0
ANT_CLIP_H = 4.0  # element centre above the plate
ANT_CLIP_T = 4.0  # clip thickness along X
ANT_CLIP_XS = (ANT_X0 + 7.0, ANT_X0 + ANT_LEN - 7.0)

# Zip ties: tunnels cut into the plate top (ties up to ~3.6 x 1.3 mm), none underneath
TIE_W = 4.2
TIE_DEPTH = 1.6  # tunnel floor below the plate top (1.4 mm of plate left under it)
TIE_ABOVE = 0.2  # tunnel side walls end this far above the plate top; a 45 deg
# peaked roof (half of TIE_W high) sits on them, so it prints without support
TIE_LEAD = 3.0  # how far the tunnel runs out beside a holder

# Label fonts tried in order
FONTS = [
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

EPS = 0.01

# --- Helpers ---------------------------------------------------------------------


def box(x: float, y: float, z: float, lx: float, ly: float, lz: float) -> Part.Shape:
    """Axis-aligned box from its minimum corner."""
    return Part.makeBox(lx, ly, lz, V(x, y, z))


def cyl(x: float, y: float, z: float, d: float, h: float) -> Part.Shape:
    return Part.makeCylinder(d / 2, h, V(x, y, z))


def cut_all(shape: Part.Shape, tools: list[Part.Shape]) -> Part.Shape:
    for tool in tools:
        shape = shape.cut(tool)
    return shape


def fuse_all(shapes: list[Part.Shape]) -> Part.Shape:
    result = shapes[0]
    for s in shapes[1:]:
        result = result.fuse(s)
    return result


def vertical_edges(shape: Part.Shape) -> list[Part.Edge]:
    return [
        e
        for e in shape.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[-1].Point.x) < 1e-6
        and abs(e.Vertexes[0].Point.y - e.Vertexes[-1].Point.y) < 1e-6
    ]


# --- Features ----------------------------------------------------------------------


def base_plate() -> Part.Shape:
    plate = box(0, 0, 0, PLATE_L, PLATE_W, PLATE_T)
    plate = plate.makeFillet(PLATE_R, vertical_edges(plate))
    top_edges = [e for e in plate.Edges if all(abs(v.Point.z - PLATE_T) < 1e-6 for v in e.Vertexes)]
    plate = plate.makeChamfer(PLATE_CHAMFER, top_edges)
    label = label_solid()
    return plate if label is None else plate.cut(label)


def label_solid() -> Part.Shape | None:
    font = next((f for f in FONTS if os.path.exists(f)), None)
    if not LABEL or font is None:
        if LABEL:
            App.Console.PrintWarning("No label font found; label skipped\n")
        return None
    wires = Part.makeWireString(LABEL, font, LABEL_SIZE, 0)
    faces = []
    for char in wires:
        if not char:
            continue
        # outer wire is the largest; the rest are holes (e.g. the inside of "A")
        char = sorted(char, key=lambda w: Part.Face(w).Area, reverse=True)
        face = Part.Face(char[0])
        for hole in char[1:]:
            face = face.cut(Part.Face(hole))
        faces.append(face)
    solid = fuse_all([f.extrude(V(0, 0, 0.6 + EPS)) for f in faces])
    solid.translate(V(LABEL_X, LABEL_Y, PLATE_T - 0.6))
    return solid


def fc_standoffs() -> Part.Shape:
    s = FC_HOLE_SPACING / 2
    posts = []
    for dx in (-s, s):
        for dy in (-s, s):
            x, y = FC_X + dx, FC_Y + dy
            post = cyl(x, y, PLATE_T - EPS, FC_STANDOFF_D, FC_STANDOFF_H + EPS)
            foot = Part.makeCone(
                (FC_STANDOFF_D + 3) / 2, FC_STANDOFF_D / 2, 2, V(x, y, PLATE_T - EPS)
            )
            posts.append(post.fuse(foot))
    return fuse_all(posts)


def fc_holes() -> list[Part.Shape]:
    s = FC_HOLE_SPACING / 2
    holes = []
    for dx in (-s, s):
        for dy in (-s, s):
            x, y = FC_X + dx, FC_Y + dy
            if FC_MOUNT == "nut":
                holes.append(cyl(x, y, -EPS, FC_HOLE_D, PLATE_T + FC_STANDOFF_H + 1))
                nut = Part.makePolygon(
                    [V(x + 3.3 * _cos(a), y + 3.3 * _sin(a), -EPS) for a in range(0, 361, 60)]
                )
                holes.append(Part.Face(nut).extrude(V(0, 0, 2.5 + EPS)))
            else:
                holes.append(cyl(x, y, PLATE_T + 1.5, FC_HOLE_D, FC_STANDOFF_H))
    return holes


def _cos(deg: float) -> float:
    return math.cos(math.radians(deg))


def _sin(deg: float) -> float:
    return math.sin(math.radians(deg))


# ESP32-S3 cradle geometry: the PCB rests on a centre rib, with channels under both
# pin rows for header or wire tails. The back wall takes the plug-in force, two
# corner stops beside the USB-C take the pull-out force, and a zip tie through the
# tunnel in the plate top holds it down where the side walls are notched low.
ESP_IN_L = ESP_PCB_L + 2 * ESP_FIT
ESP_IN_W = ESP_PCB_W + 2 * ESP_FIT
ESP_FRONT_X = PLATE_L - ESP_STOP_T  # inner face of the stops
ESP_BACK_X = ESP_FRONT_X - ESP_IN_L  # inner face of the back wall
ESP_Y0 = ESP_Y - ESP_IN_W / 2
ESP_TIE_X = ESP_BACK_X + ESP_IN_L / 2
ESP_TOP = PLATE_T + ESP_SUPPORT_H + ESP_PCB_T + ESP_LIP


def esp_cradle() -> Part.Shape:
    block = box(
        ESP_BACK_X - ESP_WALL,
        ESP_Y0 - ESP_WALL,
        0,  # from the bed: the cradle fills the plate's edge chamfer, no overhang
        ESP_IN_L + ESP_WALL + ESP_STOP_T,
        ESP_IN_W + 2 * ESP_WALL,
        ESP_TOP,
    )
    block = block.makeFillet(0.8, [e for e in vertical_edges(block)])
    tall = 50.0
    cuts = [
        # pocket above the support rib
        box(ESP_BACK_X, ESP_Y0, PLATE_T + ESP_SUPPORT_H, ESP_IN_L, ESP_IN_W, tall),
        # USB-C opening between the corner stops
        box(
            ESP_FRONT_X - EPS,
            ESP_Y - (ESP_USB_W + 1.6) / 2,
            PLATE_T + 1,
            ESP_STOP_T + 1,
            ESP_USB_W + 1.6,
            tall,
        ),
        # wire exit through the back wall toward the FC
        box(
            ESP_BACK_X - ESP_WALL - 1,
            ESP_Y - 5,
            PLATE_T + ESP_SUPPORT_H - 1,
            ESP_WALL + 2,
            10,
            tall,
        ),
    ]
    # relief channels under the pin rows, 1 mm floor left
    for y in (ESP_Y0, ESP_Y0 + ESP_IN_W - ESP_RELIEF_W):
        cuts.append(box(ESP_BACK_X, y, PLATE_T + 1, ESP_IN_L, ESP_RELIEF_W, tall))
    # side notches: finger access and a seat for the zip tie on the PCB
    for y in (ESP_Y0 - ESP_WALL - 1, ESP_Y0 + ESP_IN_W - EPS):
        cuts.append(
            box(
                ESP_TIE_X - 4,
                y,
                PLATE_T + ESP_SUPPORT_H + 0.6,
                8,
                ESP_WALL + 1 + EPS,
                tall,
            )
        )
    return cut_all(block, cuts)


def tie_tunnel(x: float, y0: float, y1: float) -> Part.Shape:
    """Zip-tie tunnel across Y, cut into the top of the plate so no tie passes under
    it and the plate sits flat. It runs under a holder and opens beside it. The roof
    is peaked at 45 deg, so the tunnel prints without support."""
    z0, z1 = PLATE_T - TIE_DEPTH, PLATE_T + TIE_ABOVE
    w = TIE_W / 2
    profile = Part.makePolygon(
        [V(x - w, y0, z0), V(x + w, y0, z0), V(x + w, y0, z1), V(x, y0, z1 + w), V(x - w, y0, z1)],
        True,
    )
    return Part.Face(profile).extrude(V(0, y1 - y0, 0))


def esp_tie_tunnel() -> Part.Shape:
    return tie_tunnel(
        ESP_TIE_X, ESP_Y0 - ESP_WALL - TIE_LEAD, ESP_Y0 + ESP_IN_W + ESP_WALL + TIE_LEAD
    )


def rx_pocket() -> Part.Shape:
    """Open pocket; the lead leaves toward the FC, the antenna toward the clips.
    The side walls are notched where the zip tie crosses, so it lies on the receiver."""
    ox, oy = RX_X - RX_IN_L / 2, RX_Y - RX_IN_W / 2
    block = box(
        ox - RX_WALL,
        oy - RX_WALL,
        PLATE_T - EPS,
        RX_IN_L + 2 * RX_WALL,
        RX_IN_W + 2 * RX_WALL,
        RX_H,
    )
    block = block.makeFillet(0.8, vertical_edges(block))
    cuts = [
        box(ox, oy, PLATE_T, RX_IN_L, RX_IN_W, RX_H + 1),
        # lead exit toward the FC (-X)
        box(ox - RX_WALL - 1, RX_Y - 3.5, PLATE_T + 1, RX_WALL + 2, 7, RX_H),
        # antenna exit toward the clips (+X)
        box(ox + RX_IN_L - 1, RX_Y - 3, PLATE_T + 1, RX_WALL + 2, 6, RX_H),
    ]
    for y in (oy - RX_WALL - 1, oy + RX_IN_W - EPS):
        cuts.append(box(RX_X - TIE_W / 2 - 1, y, PLATE_T + 1, TIE_W + 2, RX_WALL + 1 + EPS, RX_H))
    return cut_all(block, cuts)


def rx_tie_tunnel() -> Part.Shape:
    return tie_tunnel(
        RX_X,
        RX_Y - RX_IN_W / 2 - RX_WALL - TIE_LEAD,
        RX_Y + RX_IN_W / 2 + RX_WALL + TIE_LEAD,
    )


def antenna_clip(x: float, y: float) -> Part.Shape:
    """Snap clip that holds a dipole element horizontally along X."""
    zc = PLATE_T + ANT_CLIP_H
    ri, ro = ANT_D / 2 + 0.1, ANT_D / 2 + 1.6
    post = box(x - ANT_CLIP_T / 2, y - ro, PLATE_T - EPS, ANT_CLIP_T, 2 * ro, ANT_CLIP_H + EPS)
    ring = Part.makeCylinder(ro, ANT_CLIP_T, V(x - ANT_CLIP_T / 2, y, zc), V(1, 0, 0))
    bore = Part.makeCylinder(ri, ANT_CLIP_T + 2, V(x - ANT_CLIP_T / 2 - 1, y, zc), V(1, 0, 0))
    mouth = box(x - ANT_CLIP_T / 2 - 1, y - ANT_D * 0.4, zc, ANT_CLIP_T + 2, ANT_D * 0.8, ro + 1)
    return post.fuse(ring).cut(bore).cut(mouth)


# --- Preview ghosts (not exported) -------------------------------------------------


def ghosts() -> dict[str, Part.Shape]:
    fc = box(
        FC_X - FC_BOARD / 2, FC_Y - FC_BOARD / 2, PLATE_T + FC_STANDOFF_H, FC_BOARD, FC_BOARD, 1.6
    )
    esp_x = ESP_FRONT_X - ESP_FIT - ESP_PCB_L
    esp = box(esp_x, ESP_Y - ESP_PCB_W / 2, PLATE_T + ESP_SUPPORT_H, ESP_PCB_L, ESP_PCB_W, 1.0)
    usb = box(
        esp_x + ESP_PCB_L - 7.4 + 2.1,
        ESP_Y - 4.5,
        PLATE_T + ESP_SUPPORT_H + ESP_PCB_T,
        7.4,
        9,
        3.2,
    )
    rx = box(RX_X - RX_L / 2, RX_Y - RX_W / 2, PLATE_T, RX_L, RX_W, 3.5)
    dipole = Part.makeCylinder(
        ANT_D / 2, ANT_LEN, V(ANT_X0, ANT_Y, PLATE_T + ANT_CLIP_H), V(1, 0, 0)
    )
    return {"Ghost_FC": fc, "Ghost_ESP32": esp.fuse(usb), "Ghost_RX": rx, "Ghost_Dipole": dipole}


# --- Build ---------------------------------------------------------------------------


def build() -> tuple[dict[str, Part.Shape], Part.Shape]:
    features = {
        "Plate": base_plate(),
        "FC_Standoffs": fc_standoffs(),
        "ESP32_Cradle": esp_cradle(),
        "RX_Pocket": rx_pocket(),
        "Antenna_Clips": fuse_all([antenna_clip(x, ANT_Y) for x in ANT_CLIP_XS]),
    }
    stand = fuse_all(list(features.values()))
    stand = cut_all(stand, [*fc_holes(), esp_tie_tunnel(), rx_tie_tunnel()])
    stand = stand.removeSplitter()
    return features, stand


def output_dir() -> Path:
    try:
        return Path(__file__).resolve().parent
    except NameError:  # FreeCAD GUI macro execution may not set __file__
        return Path.cwd()


def main() -> None:
    features, stand = build()
    if not stand.isValid():
        raise RuntimeError("bench stand solid is not valid")
    out = output_dir()
    doc = App.newDocument("BenchStand")
    part = doc.addObject("Part::Feature", "BenchStand")
    part.Shape = stand
    for name, shape in {**features, **ghosts()}.items():
        obj = doc.addObject("Part::Feature", name)
        obj.Shape = shape
        if App.GuiUp:
            obj.Visibility = name.startswith("Ghost")
            if name.startswith("Ghost"):
                obj.ViewObject.Transparency = 70
    doc.recompute()
    doc.saveAs(str(out / "bench_stand.FCStd"))
    stand.exportStep(str(out / "bench_stand.step"))
    mesh = Mesh.Mesh(stand.tessellate(0.05))
    mesh.write(str(out / "bench_stand.stl"))
    bb = stand.BoundBox
    App.Console.PrintMessage(
        f"bench stand: {bb.XLength:.1f} x {bb.YLength:.1f} x {bb.ZLength:.1f} mm, "
        f"{stand.Volume / 1000:.1f} cm3, {len(stand.Solids)} solid(s), written to {out}\n"
    )


main()
