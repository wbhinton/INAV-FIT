# Bench stand

A compact, open-top 3D-printed stand, 68 x 47 mm, that holds the rig electronics:

| Part | Where | Retention |
| --- | --- | --- |
| Skystars F722 HD Pro 4 | Left half, on four 10 mm standoffs (30.5 x 30.5 mm M3 pattern) | 4 x M3 screws |
| ELRS receiver (23 x 13 mm) | Under the FC, between the standoffs, in a 5 mm deep pocket | One zip tie |
| ESP32-S3 SuperMini | Right half, in a cradle with its USB-C pointing off the right edge | Back wall, corner stops beside the USB-C, one zip tie |
| u.FL dipole (53 mm) | Along the front edge, entirely on the plate, in two snap clips | Snap fit |

No zip tie passes under the plate: each one runs through a tunnel cut into the top of the plate, under its holder, so the stand sits flat on the bench.

## Files

| File | What |
| --- | --- |
| `bench_stand.py` | Source: a FreeCAD Python script with all dimensions at the top |
| `bench_stand.FCStd` | FreeCAD document: the fused part `BenchStand`, each feature as its own object, and transparent ghosts of the FC, ESP32-S3, receiver and dipole |
| `bench_stand.step` | For other CAD tools |
| `bench_stand.stl` | For the slicer |

To change a size, edit the PARAMETERS block in `bench_stand.py` and run it again. That rewrites the three output files. Use FreeCAD's own Python (FreeCAD 1.0 or later), not pixi:

```powershell
& "C:\Program Files\FreeCAD 1.0\bin\freecadcmd.exe" bench_stand.py
```

On Linux with the AppImage: `freecad.appimage freecadcmd bench_stand.py`. In the FreeCAD GUI: Macro > Macros... > Execute.

## Printing

Print it flat, top up, with no supports: PLA or PETG, 0.2 mm layers, 3 perimeters, 20 % infill. The part is 68 x 47 x 13 mm (the FC standoffs are the tallest feature), about 13 cm3. Nothing overhangs more than 45 degrees: the tie tunnels have peaked roofs and the ESP32-S3 cradle goes down to the bed where it meets the plate edge.

## Assembly

Fit the parts in this order: the receiver sits under the FC, so it goes in first.

1. **Receiver.** Thread a zip tie through the tunnel under the pocket, lay the receiver on it, and close the tie over the receiver where the walls are notched. The lead leaves toward the left; the u.FL coax leaves toward the right and runs forward to the dipole. Its LED and bind button end up under the FC, so bind it before you mount the FC.
2. **Dipole.** Press its elements into the two clips along the front edge from above. If they are thicker or thinner than 2 mm, change `ANT_D` and rebuild.
3. **FC.** Screw it onto the standoffs with its USB-C pointing left, front or back. Left and back are clear. Front works too: the plug passes about 3 mm above the dipole if the FC's USB-C is on its top side. Pointing right would cover the ESP32-S3. With HITL the FC's own IMU is not used, so board orientation does not matter.
4. **ESP32-S3.** Slide it into the cradle, components up, USB-C toward the right edge. Thread a zip tie through the tunnel under the cradle and close it over the middle of the board, where the walls are cut low. Wires to FC UART6 leave through the gap in the back wall, toward the FC.

## Parameters to check before printing

These dimensions were measured or assumed, not checked against a printed part:

| Parameter | Default | Source |
| --- | --- | --- |
| `ESP_PCB_L`, `ESP_PCB_W` | 22.6 x 18.0 mm | SuperMini drawing (`esp32s3-dims.jpg`); 23.5 mm including the USB-C overhang |
| `FC_BOARD` | 37 mm | Guess; only drawn in the ghost. The FC sits above every other part, so its outline cannot collide. The 30.5 mm hole pattern is what matters |
| `FC_MOUNT` | `self_tap` | Pick `insert` for M3 heat-set inserts or `nut` for nylon screws and nuts |
| `RX_L`, `RX_W` | 23 x 13 mm | Owner's receiver; `RX_FIT` adds 0.3 mm per side |
| `ANT_D` | 2.0 mm | Guess for the dipole elements with heat-shrink; measure yours |
| `ANT_LEN` | 53 mm | Owner's dipole, tip to tip |
| `ESP_FIT` | 0.3 mm per side | Raise it if the board is tight on your printer |
