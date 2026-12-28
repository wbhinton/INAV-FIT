# FPV31

A 784 mm depron flying wing with a KFm-4 section, for X-Plane 11 and 12. It models the owner's own build of the FPV31, designed by FPVTrond ([plans on Flite Test](https://flitetest.com/articles/fpv31-flying-wing-plans)). The plans are not in this repository. Flown in X-Plane 11 by a test script, not yet with INAV and not yet in X-Plane 12.

| File | What |
| --- | --- |
| `fpv31.py` | Source: all dimensions and data at the top, estimates marked `ESTIMATE` |
| `fpv31.obj`, `fpv31.png` | Generated 3D object with moving elevons and propeller, and its paint |
| `FPV31 KFm-4.afl` | Generated airfoil |
| `Panel_General.png` | Transparent instrument panel, so that no dashboard covers the view |
| `fpv31_acf.py` | Fills a blank aircraft saved by Plane Maker 11 with the flight model |

Run `pixi run python aircraft/fpv31/fpv31.py` after a change; `tests/test_fpv31.py` fails if the generated files are out of date.

To make the aircraft, save a blank one in Plane Maker **11** (X-Plane 12 opens version 11 files, not the other way round), then run `pixi run python aircraft/fpv31/fpv31_acf.py blank.acf fpv31.acf`. Put the result in its own folder under X-Plane's `Aircraft`, with `fpv31.obj` and `fpv31.png` in `objects` the `.afl` in `airfoils` and `Panel_General.png` in `cockpit/-PANELS-` beside it.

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

## Flown against the targets

X-Plane 11.55, 28 Dec 2026, at GE99 in calm air, flown by a simple attitude hold without the flight controller:

| Speed | X-Plane | Target |
| --- | --- | --- |
| Full throttle | 26.3 m/s, still climbing 1 m/s | 26.8 m/s, the owner's GPS |
| 20 m/s | alpha 2.8 deg, elevons 1.1 deg up (at 19.1 m/s) | 2.7 and 1.0 deg, AVL |
| 16 m/s | alpha 4.0 deg, elevons 1.5 deg up, 47 W of thrust power | 4.2 and 1.6 deg, AVL; 44 W, calculated |
| 11 m/s | drops a wing | stall from about 10 m/s, calculated |

X-Plane gave the untouched section only 58 % of the lift per degree of the AVL model, and a top speed of 33.4 m/s. The factors `XPLANE_LIFT`, `XPLANE_DRAG` and `XPLANE_POWER` correct that. The targets for alpha and trim are for 719 g, the model weighs 749 g.

Roll and pitch rates, against what the feed-forward in the owner's aircraft (INAV, 28 Dec 2026) implies for the same command. These were not used to build the model:

| Command | X-Plane at 20 m/s | X-Plane at 16 m/s | Owner's tune |
| --- | --- | --- | --- |
| Roll 40 % | 87 deg/s | 66 deg/s | 85 deg/s |
| Pitch up 30 % | 18 to 23 deg/s | 14 to 18 deg/s | 34 deg/s |
| Pitch down 30 % | 37 to 53 deg/s | 39 to 54 deg/s | 34 deg/s |

Pitch starts from the trimmed elevon position, so up and down differ; their average is near the tune. One flight, pulses of 0.4 to 0.6 s.

**Flat spin, corrected.** On the first hand flights (28 Dec 2026) a stall locked the model into a flat spin of about 570 deg/s, down to the ground. The real aircraft has never done this. The body, the winglets and X-Plane's number of flight models per frame were not the cause. X-Plane drags the wing that moves backwards further round, so the airfoil file now carries corrections above 8 deg of alpha (`SPIN_CHORD_FORCE`, `SPIN_LIFT`, `SPIN_MOMENT`). They are tuned, not physics. In forced spins (4 s of full up elevator and full throttle with roll) the final version stopped by itself in 4 of 4 with hands off and power off. With half throttle and a crude wing leveller a nearly identical version stopped rotating but took 5 to 10 s to leave the stall.

INAV settings: `configs/inav/variants/airframe-fpv31.txt`, the owner's tune with a cruise throttle for this model. Flown by hand on 28 Dec 2026: ANGLE, ACRO and MANUAL, ending in stalls.

Not checked: the Dutch roll (AVL: 1.3 Hz, neutral at 16 m/s, growing at 12 m/s), glide, X-Plane 12.
