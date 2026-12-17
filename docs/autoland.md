# Autoland: definition and tuning plan (draft)

Draft, 17 Dec 2026. How INAV-FIT will test INAV 10's fixed-wing autoland: RTH, a landing pattern, and a touchdown on the takeoff heading or its reciprocal. Everything about INAV's behaviour below was read from the INAV 10 source (`maintenance-10.x`: `navigation/navigation.c`, `navigation_fixedwing.c`, `flight/wind_estimator.c`, `fc/settings.yaml`) and its docs (`Fixed Wing Landing.md`, `Safehomes.md`). Nothing here has been flown yet. Numbers marked (guess) are starting points for tuning.

## Why the earlier landing just circled down

With `nav_rth_allow_landing` on but no landing site defined, INAV falls back to its old fixed-wing landing: it circles over home while descending until it reaches the ground, with no approach and no runway direction. INAV's own docs warn about this ("This is probably not what you want"). The pattern landing runs only when RTH goes to a **safehome** that has an **`fwapproach`** entry, or when a mission's LAND waypoint has one in slot 8 + (multi-mission index - 1) (`navigation.c`, `navOnEnteringState_NAV_STATE_RTH_LANDING`).

The owner's XITL config (`configs/applied/2026-12-17-skystarsf722hdpro-before-baseline.txt`) did have both: `safehome 0` on the centreline 941 m past the 05 threshold, and `fwapproach 0 88600 83100 0 -40 0 1`. But the safehome was 924 m from the takeoff spot, and `safehome_max_distance` was at its default of 200 m. INAV only takes a safehome within that distance of the arming point, so RTH went to the arming point, which has no `fwapproach`: circling landing. The owner's LAND-waypoint mission (`missions/heavensLandingTest.mission`) had no `fwapproach 8`, so it circled too. Two smaller points in that setup: the land altitude of 831 m MSL is 12 m above the runway (818.9 m in X-Plane), and heading -40 allows 05 only.

## How INAV 10 lands a fixed wing

| Phase | What INAV does | Ends when |
| --- | --- | --- |
| RTH | Climbs to `nav_rth_altitude` (50 m in the baseline), flies to the safehome picked at arming | Over the safehome |
| Climb/descend to loiter | Moves to the approach altitude over the safehome | Within tolerance of the approach altitude |
| Loiter | Circles the safehome for at least 30 s to estimate the wind | A valid wind estimate exists. **Without one it keeps circling at approach altitude** (the loiter timer restarts) |
| Choose direction | Wind under `nav_fw_land_max_tailwind` (1.4 m/s): heading 1 as configured. Stronger wind: the configured direction with a headwind. A positive heading allows both it and its reciprocal; a negative heading allows only itself | Immediately |
| Downwind / base | Flies to a turn point offset sideways from the final-approach start by `max(4 x nav_fw_loiter_radius, approach_length / 2)`, at approach altitude, then to the final-approach start, descending to 2/3 of the approach altitude | Waypoint reached |
| Final approach | Tracks the runway line from `nav_fw_land_approach_length` before the aim point, descending linearly so the path reaches the landing altitude **at the aim point**. `nav_fw_land_final_approach_pitch2throttle_mod` cuts throttle as the nose drops | Altitude within `nav_fw_land_glide_alt` of the landing altitude |
| Glide | Motor stopped, roll held level, pitch held at `nav_fw_land_glide_pitch`, course held on the landing direction | Landing detected, or flare |
| Flare | Only with a healthy rangefinder: pitch `nav_fw_land_flare_pitch` from `nav_fw_land_flare_alt`. Without one the glide lasts until touchdown | Landing detected |
| Finished | `nav_disarm_on_landing` (default ON) disarms once ground speed < 1 m/s, vertical speed < 0.5 m/s, gyro rates < 2 deg/s and attitude steady | |

Any roll or pitch stick outside `nav_fw_launch_land_abort_deadband` aborts the landing, so the harness keeps the sticks centred throughout.

The wind estimator needs GPS heading and NED velocity and works from the changes in heading while turning (`wind_estimator.c`). The bridge sends true NED velocity (D-015); with XITL's zero velocity the estimate would be wrong.

MSP does not report the autoland phase (`fwLandState` is not in any MSP reply). The harness has to infer it from truth and the FC's throttle output: motor at idle means glide.

## The landing site: Heaven's Landing (GE99), runway 05/23

From X-Plane 12's `apt.dat`: runway 05/23 is 1534 m long and 15.24 m wide, true heading 39.6 deg (05) and 219.6 deg (23). The 05 threshold is at 34.9089037, -83.4647627; the 23 threshold at 34.9195393, -83.4540447; field elevation 2686 ft. The harness's takeoff spot is 16.5 m past the 05 threshold, heading 39.3 deg.

**Aim point: 600 m past the 05 threshold**, 34.9130632, -83.4605710. INAV only uses a safehome within `safehome_max_distance` of the arming point, and that setting's maximum is 65000 cm (650 m). The runway midpoint would be the natural aim for landing either way, but it is 751 m from the takeoff spot. The 600 m point is 583 m from it, and still leaves 934 m of runway landing on 05 and 600 m landing on 23: far more than a 1 m wing needs to float and roll out. The 350 m final approach then lies over the runway itself whichever way INAV lands.

## Proposed configuration (a variant file, not the baseline)

The baseline keeps `nav_rth_allow_landing = NEVER` on purpose: failsafe tests must end in a loiter the grader can measure. Landing goes in a variant, `configs/inav/variants/autoland-ge99.txt`, applied only for landing runs. `apply-config` applies it like any variant and reads the `safehome` and `fwapproach` lines back before `save`: `pixi run apply-config --port COM11 --rx esp32 --variant autoland-ge99`.

```
set nav_rth_allow_landing = ALWAYS         # FS_ONLY: land only on failsafe
set safehome_usage_mode = RTH
set safehome_max_distance = 65000          # 650 m, the maximum; the aim point is 583 m from the takeoff spot
safehome 0 1 349130632 -834605710          # 600 m past the 05 threshold
# fwapproach <idx> <approach alt cm> <land alt cm> <0 left/1 right> <heading1> <heading2> <sea level ref>
fwapproach 0 5000 0 0 40 0 0               # 50 m approach, land at home altitude, left pattern, 40 deg or 220 deg by wind
fwapproach 8 5000 0 0 40 0 0               # the same for a mission's LAND waypoint (mission 1)
set nav_fw_land_approach_length = 35000    # 350 m final (default)
set nav_fw_land_glide_alt = 200            # motor off at 2 m (default)
set nav_fw_land_glide_pitch = 0            # (default; tune)
set nav_fw_land_final_approach_pitch2throttle_mod = 100   # (default; tune for approach speed)
set nav_fw_wp_tracking_accuracy = 2        # INAV recommends it: without it the plane heads straight for the aim point instead of along the runway line
```

**Landing altitude.** Without a rangefinder INAV measures the landing altitude from its altitude estimate above home, not above the ground (`getLandAltitude()`), so the variant uses sea-level reference 0 and lands at home altitude. Truth from the takeoff runs shows X-Plane's airport area flat at 818.9 m MSL from 100 m before the 05 threshold to 400 m past it and 300 m either side; the aim point at 600 m and the far end are not measured yet. The first landing run logs them.

**Terrain around the field.** The owner's missions use MSL altitudes to clear the ridges around GE99 (one waypoint at 1145 m MSL, 326 m above the field) and keep 150-180 m above the field north of the 23 end. The pattern for a landing on 23 puts the turn point 200 m south-east of a point 950 m down the runway, at 50 m above home: check the terrain there before letting INAV choose 23 (E6).

**Approach speed is the open question.** POSHOLD loiters this Surfwing at 30-33 m/s TAS at `nav_fw_cruise_thr = 1600`. A glide from 2 m at that speed floats a long way. Tuning levers: `nav_fw_land_final_approach_pitch2throttle_mod` (up to 400 %), `nav_fw_pitch2thr`, `nav_fw_cruise_thr`, glide pitch. A slow-flight test first gives the stall speed to tune against.

## The landing run (harness)

Steps 1-7 of the standard run sequence are unchanged. Step 8 becomes the landing, and step 9 no longer disarms:

| Step | Harness does | Gate |
| --- | --- | --- |
| 8a. RTH | Start mode off, NAV RTH on (CH7), sticks centred, throttle mid | FC reports NAV RTH |
| 8b. Pattern | Holds RTH, sticks centred (any stick input aborts INAV's landing); logs the pattern from truth | Final approach flown within the time limit (guess: 5 min from RTH) |
| 8c. Touchdown | Holds | Touchdown (truth AGL near zero after the glide) on the runway |
| 9. Rollout | Holds; ARM stays on so that INAV's landing detection does the disarm | FC disarms itself within 15 s of coming to rest (guess); harness disarms only on timeout, and that fails the run |

Grading from truth (all guesses until the first landings):

| Measure | Pass |
| --- | --- |
| Final approach direction | Within 15 deg of 39.6 or 219.6 deg over the last 200 m; matches the wind rule |
| Touchdown point, along the runway | Between 100 m before and 300 m past the aim point |
| Touchdown point, across the runway | Within 5 m of the centreline (runway is 15 m wide) |
| At touchdown | Sink rate under 2 m/s, bank under 10 deg, heading within 10 deg of the runway |
| Bounce | No rise above 1 m AGL after touchdown |
| Rollout | Stops on the runway surface |
| Disarm | By INAV's landing detection, not by the harness |

## Requirements and test cases to add (after this draft is agreed)

- SYS-SCN-007: a scenario can end with RTH and INAV's fixed-wing autoland at a safehome on the test runway, without disarming from the harness.
- SYS-GRD-xxx: grade a landing from truth against the touchdown envelope above.
- TC-003: RTH and autoland on runway 05/23 in calm air, repeated (5 of 5).
- Later TC-3xx/2xx variants: landing with wind (headwind, crosswind, wind above `nav_fw_land_max_tailwind` so INAV picks 23), landing after a GPS or pitot fault.

## Tuning plan

One change at a time, each run logged and graded:

| # | Experiment | Varies |
| --- | --- | --- |
| E0 | Slow flight in ANGLE: throttle steps down until altitude cannot be held | Finds the stall speed and the throttle for a safe approach speed |
| E1 | Variant as above, calm air | Baseline landing: does the pattern fly, where does it touch down |
| E2 | Approach speed | `nav_fw_land_final_approach_pitch2throttle_mod` 100 / 200 / 300 / 400 |
| E3 | Touchdown attitude | `nav_fw_land_glide_pitch` 0 / 3 / 6 |
| E4 | Pattern size | approach altitude 30 / 50 m; approach length 250 / 350 / 500 m |
| E5 | Flare | Simulated rangefinder from X-Plane AGL (sim protocol v3 has the field); flare altitude 1.5 m, pitch 5-8 deg |
| E6 | Wind | X-Plane wind 0, 3 m/s along 23 (forces a 23 landing), 3 m/s crosswind |

## Before the first landing

- **Runway reset.** Done (D-022): `pixi run takeoff` starts every run with X-Plane's `reset_flight`, so a plane that landed and stopped down the runway goes back to the start spot.
- **Weather.** Fix X-Plane's wind (calm for E1-E5) so runs repeat.
- **FC writes.** The variant changes FC settings: the owner confirms before it is applied.
