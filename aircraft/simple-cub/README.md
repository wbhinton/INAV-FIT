# Simple Cub

A small high-wing taildragger for X-Plane 12, meant as the rig's second aircraft. **Not flown yet:** the generated `.acf` loads in X-Plane 12 and stands still on its wheels, 22 deg nose-up.

![Preview: front, rear with the controls deflected, side and top](preview.png)

Dimensions come from the FT Simple Cub v1.1 plan, designed by Josh Bixler and drawn by Dan Sponholz for [Flite Test](https://www.flitetest.com). The plan is free for personal use only, so its sheets are not in this repository. This is not a Flite Test product.

| File | What |
| --- | --- |
| `simple_cub.py` | Source: all dimensions at the top, estimates marked `ESTIMATE` |
| `simple_cub.obj`, `simple_cub.png` | Generated 3D object with moving ailerons, elevator, rudder and propeller, and its paint |
| `plane-maker.md` | Generated values for Plane Maker, for checking by eye |
| `make_acf.py` | Fills a blank aircraft saved by Plane Maker 12 with those values |

Run `pixi run python aircraft/simple-cub/simple_cub.py` after changing a dimension. `tests/test_simple_cub.py` checks span and wing area against the published figures and fails if the generated files are out of date.

To make the aircraft, save a blank one in Plane Maker, then run `pixi run python aircraft/simple-cub/make_acf.py blank.acf simple_cub.acf`. Put the result in its own folder under X-Plane's `Aircraft`, with `simple_cub.obj` and `simple_cub.png` in an `objects` folder beside it. Plane Maker replaced the wheel spring values with much softer ones when it saved the file (23 Dec 2026), so compare the `_gear/` lines after saving there.

INAV settings: `configs/inav/variants/airframe-simple-cub.txt`, applied on top of the baseline (`--variant airframe-simple-cub`). Not flown yet; most of its numbers are calculated guesses.

## What is measured and what is not

- From the plan: outlines, control surfaces, throws, CG, dihedral, folded wing section, gear wire.
- From the owner's built aircraft: 750 g all-up weight, power system included; 1200 kV motor, 3S battery. It flew a 7x5 propeller; the model uses an 8x6 at the owner's choice.
- Estimated: how that weight is spread (so the radii of gyration and vertical CG), wheel sizes, tail wheel position, full-throttle rpm, thrust and power, blade width, wheel springs, fuselage drag. The battery never runs down: its capacity is left at Plane Maker's default. The folded-foam wing section has no airfoil data; the model uses X-Plane's Clark-Y, with flat plates for the tail.
