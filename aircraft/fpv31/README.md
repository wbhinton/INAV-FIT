# FPV31

A 784 mm depron flying wing with a KFm-4 section, for X-Plane 11 and 12. It models the owner's own build of the FPV31, designed by FPVTrond ([plans on Flite Test](https://flitetest.com/articles/fpv31-flying-wing-plans)). The plans are not in this repository. **Not loaded in X-Plane yet.**

| File | What |
| --- | --- |
| `fpv31.py` | Source: all dimensions and data at the top, estimates marked `ESTIMATE` |
| `fpv31.obj`, `fpv31.png` | Generated 3D object with moving elevons and propeller, and its paint |
| `FPV31 KFm-4.afl` | Generated airfoil |
| `fpv31_acf.py` | Fills a blank aircraft saved by Plane Maker 11 with the flight model |

Run `pixi run python aircraft/fpv31/fpv31.py` after a change; `tests/test_fpv31.py` fails if the generated files are out of date.

To make the aircraft, save a blank one in Plane Maker **11** (X-Plane 12 opens version 11 files, not the other way round), then run `pixi run python aircraft/fpv31/fpv31_acf.py blank.acf fpv31.acf`. Put the result in its own folder under X-Plane's `Aircraft`, with `fpv31.obj` and `fpv31.png` in `objects` and the `.afl` in `airfoils` beside it.

## Where the numbers come from

- **Shape:** the owner's CAD, through its AVL model. Standard winglets.
- **Weight:** 564 g weighed without the battery, plus 185 g assumed for the owner's 3S 2200. The inertias rest on estimated positions of the parts.
- **Section:** the owner's 2D CFD of the beveled, stepped section at Re 310k, 0 to 8 deg, plus the drag and earlier lift break of a square leading edge from its XFOIL study. Beyond that, an estimated stalled flat plate.
- **Power:** 2306 2450 kV motor, 7x6 propeller, 3S. Rpm, thrust and power come from estimated resistance and propeller coefficients.
- **Leading edge:** square, as on the owner's flights. `BEVELED = True` in `fpv31.py` gives the beveled one.
- **Top speed:** the owner measured about 60 mph (26.8 m/s) by GPS, level at full throttle on 3S. The study's drag with the square edge gives 29 m/s; `EXTRA_CD` makes up the rest.
- **Elevons:** 30 deg at most, half from roll and half from pitch, as INAV's flying-wing mixer shares them.
- **Drag of the bay, cameras and motor:** 24 cm2, estimated in the owner's performance study.

## Not like the real aircraft

- It stands on three small wheels, not drawn, because the rig takes off from a runway. The real one is hand-launched and lands on its belly.
- The bay is a plain box in the 3D object.

## Checks to make once it flies

Against flight: 26.8 m/s level at full throttle. Against the owner's calculations (`CAD/aero/perf`, `CAD/aero/avl`): wing stall from about 10 m/s; elevons 1 to 4 deg up in level flight; a 1.3 Hz Dutch roll that is neutral at 16 m/s and grows at 12 m/s.
