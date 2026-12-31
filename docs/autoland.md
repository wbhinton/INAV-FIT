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
set nav_fw_land_approach_length = 60000    # 600 m final, from the 05 threshold; turn offset 300 m (default 350 m overshot, E1 and E1b)
set nav_fw_land_glide_alt = 800            # motor off at 8 m (default 2 m; E3)
set nav_fw_land_glide_pitch = 0            # (default; tune)
set nav_fw_land_final_approach_pitch2throttle_mod = 200   # 20 us throttle cut per deg nose-down on final (default 100; E2)
set nav_fw_wp_tracking_accuracy = 1        # 1 m deadband (INAV suggests 2; E5). without tracking accuracy the plane heads straight for the aim point instead of along the runway line
set nav_fw_wp_tracking_max_angle = 60      # INAV's default; 30 from 17 to 26 Dec 2026 (E4, E6, D-057)
```

**Landing altitude.** Without a rangefinder INAV measures the landing altitude from its altitude estimate above home, not above the ground (`getLandAltitude()`), so the variant uses sea-level reference 0 and lands at home altitude. Truth from the takeoff runs shows X-Plane's airport area flat at 818.9 m MSL from 100 m before the 05 threshold to 400 m past it and 300 m either side; the aim point at 600 m and the far end are not measured yet. The first landing run logs them.

**Terrain around the field.** The owner's missions use MSL altitudes to clear the ridges around GE99 (one waypoint at 1145 m MSL, 326 m above the field) and keep 150-180 m above the field north of the 23 end. The pattern for a landing on 23 puts the turn point 200 m south-east of a point 950 m down the runway, at 50 m above home: check the terrain there before letting INAV choose 23 (E6).

**Approach speed is the open question.** POSHOLD loiters this Surfwing at 30-33 m/s TAS at `nav_fw_cruise_thr = 1600`. A glide from 2 m at that speed floats a long way. Tuning levers: `nav_fw_land_final_approach_pitch2throttle_mod` (up to 400 %), `nav_fw_pitch2thr`, `nav_fw_cruise_thr`, glide pitch. A slow-flight test first gives the stall speed to tune against.

## The landing run (harness)

`pixi run takeoff --port COM11 --rx-port COM10 --end land` (`harness/runway.py`, phase LAND), then `pixi run grade-landing runs/<run>` (`harness/landing_grade.py`). Steps 1-8 of the standard run sequence are unchanged; step 9 lands instead of disarming:

| Step | Harness does | Gate |
| --- | --- | --- |
| 9a. RTH | Start mode off, NAV RTH on (CH7), sticks centred, throttle mid | FC reports NAV RTH within 3 s, else INVALID |
| 9b. Pattern | Holds RTH, sticks centred (any stick input aborts INAV's landing) | |
| 9c. Touchdown | Holds; logs the first sample below 0.5 m AGL: position, speeds, sink, attitude; then the highest bounce | |
| 9d. Rollout | Holds; ARM stays on so that INAV's landing detection does the disarm; logs where it stops | FC disarms within 420 s of RTH (guess); otherwise the harness disarms, the run is COMPLETE and the grader fails it |

Grading from truth (`grade-landing`; approach direction, bank and disarm measured, D-065; the rest are guesses):

| Measure | Pass |
| --- | --- |
| Final approach direction | Within 10 deg of 39.6 or 219.6 deg over the last 200 m; matches the wind rule |
| Touchdown point, along the runway | Between 100 m before and 300 m past the aim point |
| Touchdown point, across the runway | Within 5 m of the centreline (runway is 15 m wide) |
| At touchdown | Sink rate under 2 m/s, bank under 5 deg, heading within 10 deg of the runway |
| Bounce | No rise above 1 m AGL after touchdown |
| Rollout | Stops on the runway surface |
| Disarm | By INAV's landing detection within 6 s of stopping, not by the harness |

## Requirements and test cases

SYS-SCN-007 (landing step), SYS-GRD-005 (landing grader) and TC-003 (RTH and autoland in calm air, 5 of 5) are in [requirements.md](requirements.md). Later TC-3xx/2xx variants: landing with wind (headwind, crosswind, wind above `nav_fw_land_max_tailwind` so INAV picks 23), landing after a GPS or pitot fault.

## Tuning plan

One change at a time, each run logged and graded:

| # | Experiment | Varies |
| --- | --- | --- |
| E0 | Slow flight in ANGLE: throttle steps down until altitude cannot be held (`--program slowflight`) | Finds the stall speed and the throttle for a safe approach speed. Done, below |
| E0b | Glide at idle, one pitch target per step (`--program glide`) | Airspeed and sink for each `nav_fw_land_glide_pitch`. Done, below |
| E1 | Variant as above, calm air | Baseline landing: does the pattern fly, where does it touch down. First run done (wind 2.6 m/s), below |
| E2 | Approach speed | `nav_fw_land_final_approach_pitch2throttle_mod` 100 / 200 / 300 / 400 |
| E3 | Touchdown attitude | `nav_fw_land_glide_pitch` 0 / 3 / 6 |
| E4 | Pattern size | approach altitude 30 / 50 m; approach length 250 / 350 / 500 m |
| E5 | Flare | Simulated rangefinder from X-Plane AGL (sim protocol v3 has the field); flare altitude 1.5 m, pitch 5-8 deg |
| E6 | Wind | X-Plane wind 0, 3 m/s along 23 (forces a 23 landing), 3 m/s crosswind |

## Results

### E0: slow flight (17 Dec 2026, `runs/takeoff-20261217-111507`)

Level flight in a 15 deg bank, altitude held on the pitch stick (handover at 120 m):

| Throttle (us) | 1600 | 1500 | 1400 | 1300 | 1200 | 1100 |
| --- | --- | --- | --- | --- | --- | --- |
| TAS (m/s) | 32.0 | 29.3 | 25.7 | 21.6 | 16.1 | could not hold altitude |
| Pitch (deg) | -0.3 | 0.0 | 0.4 | 2.0 | 4.4 | 4 while 17 commanded |

At 1100 us the speed fell to 12.6-13 m/s and the nose would not rise to the commanded attitude while the aircraft sank: the wing at its limit. **Minimum flying speed about 12-13 m/s.** Also learned: INAV applies `rc_expo = 30` before the ANGLE target, so the harness now converts angles to sticks through the expo curve (`harness.rc_map.stick_for_angle`); before, every commanded angle came out about 30 % small.

### E0b: glide at idle (`runs/takeoff-20261217-111921`)

| Pitch target | Pitch held | TAS | Sink |
| --- | --- | --- | --- |
| 0 deg (INAV default) | -2.7 deg | ~18 m/s, still slowing after 10 s | 1.6 m/s |
| 3 deg | -1.4 deg | 15 m/s, steady | 1.9 m/s |
| 6 deg | 0 deg | 13 m/s, still slowing | 1.0 m/s |
| 9 deg | 3 deg, then the nose drops | 12-13 m/s (stall edge) | 1.1 m/s |

At idle the Surfwing holds 3-8 deg below the ANGLE target; at full throttle it overshoots (27 deg in the takeoff climb against 12-15). Its pitch attitude follows throttle, which matters for INAV's motor-off glide. The default glide pitch of 0 gives about 1.5 times the stall speed: kept for E1.

### E1, first autoland (`runs/takeoff-20261217-112601`)

RTH, about 150 s of loiter at 45-49 m (wind estimate), pattern, touchdown, FC disarm 0.1 s after stopping. X-Plane had **2.6 m/s of wind from 185 deg**, above `nav_fw_land_max_tailwind`, so INAV landed on **23**, into the wind, as designed. Grade: FAIL on two checks.

- **The base-to-final turn overshot.** The turn point was 200 m to the side of final (max(4 x 50 m loiter radius, 350 m / 2)), but a 180 deg turn at 33 m/s and 35 deg bank needs about 310 m. The aircraft swung 110 m through the runway line and S-turned back, so it never settled on final: track 24 deg off the runway over the last 200 m, touchdown 14 m left of the centreline (off the 15 m runway), rolled back onto it.
- **Fast and long.** Final at 34 m/s with the motor at 55 %; touchdown 152 m past the aim point at 27 m/s ground speed; 239 m rollout. Sink 0.7 m/s, bank 4 deg, bounce 0.5 m: gentle.

### E1b and E1c, calm wind: 350 m against 600 m final

X-Plane weather set to clear and calm; INAV landed on 05 both times.

| | E1b, 350 m final (`runs/takeoff-20261217-143052`) | E1c, 600 m final (`runs/takeoff-20261217-144806`) |
| --- | --- | --- |
| Final approach track error | 16.5 deg (FAIL) | 7.8 deg |
| Touchdown past aim point | 157 m | 136 m |
| Touchdown off centreline | 8.7 m (FAIL) | 5.5 m (FAIL, limit 5) |
| Touchdown speed | 34.5 m/s | 27.5 m/s |
| Sink at touchdown | 2.8 m/s (FAIL) | 0.9 m/s |
| Heading off runway at touchdown | 9.8 deg | 4.1 deg |
| Rollout | 266 m | 193 m |
| Stop off centreline | 11.2 m (FAIL) | 11.5 m (FAIL) |
| FC disarm after stop | 2.9 s | 2.7 s |

- **The overshoot happens in calm air too**, so it is the geometry, not the wind. The 600 m final (turn offset 300 m) fixed most of it: track error halved, touchdown slower and softer.
- **The stop is off the centreline because of the rollout heading.** The aircraft touches down 4 deg off the runway heading and rolls about 190 m in a straight line with nobody steering; 190 m x sin 4 deg is 13 m. Only a straighter final reduces it.
- **Still fast.** 27.5 m/s at touchdown, more than twice the stall speed: approach speed (E2) is next.

### E2, approach speed: `nav_fw_land_final_approach_pitch2throttle_mod` 100 against 200

Two landings at 200 (`runs/takeoff-20261217-145313`, `-145625`), compared with E1c at 100. Calm wind, 600 m final.

| | E1c, mod 100 | E2 run 1, mod 200 | E2 run 2, mod 200 |
| --- | --- | --- | --- |
| FC throttle on final (us) | ~1558 | ~1515 | ~1516 |
| TAS on final | 33.2 m/s | 32.5 m/s | 32.5 m/s |
| Touchdown speed | 27.5 m/s | 27.3 m/s | 27.1 m/s |
| Touchdown past aim point | 136 m | 127 m | 126 m |
| Touchdown off centreline | 5.5 m (FAIL) | 5.9 m (FAIL) | 5.0 m |
| Sink at touchdown | 0.9 m/s | 0.8 m/s | 0.8 m/s |
| Stop off centreline | 11.5 m (FAIL) | 11.6 m (FAIL) | 11.5 m (FAIL) |

- **The modifier barely slows the aircraft.** The final descends at about 5 deg nose-down, so doubling the modifier cuts only about 40 us more throttle (10 x 5 deg x 2 against x 1). Even the maximum, 400, would leave about 1475 us, near the 1400 us that gives 26 m/s in level flight. Final-approach speed is set by `nav_fw_cruise_thr`, and INAV's autoland has no airspeed target.
- **The runs repeat closely**: touchdown within 1 m along the runway and 1 m across, speed within 0.2 m/s.
- **The final is still converging at touchdown.** The aircraft rolls out of the base turn 25 m left of the centreline 200 m before the aim point, crosses the line near the aim point, and touches down 5 m right, heading 4 deg right. The rollout carries that on to 11.5 m right.
- **Kept at 200**: no worse, slightly shorter landings.

### E3, glide start: `nav_fw_land_glide_alt` 2 m against 8 m

Two landings at 8 m (`runs/takeoff-20261217-150723`, `-151034`), against the two E2 landings at 2 m. Calm wind, 600 m final, modifier 200.

| | E2 (2 m), both runs | E3 run 1 (8 m) | E3 run 2 (8 m) |
| --- | --- | --- | --- |
| Motor off | ~75 m past the aim point | at the aim point | at the aim point |
| Touchdown speed | 27.1-27.3 m/s | 21.4 m/s | 21.7 m/s |
| Touchdown past aim point | 126-127 m | 133 m | 131 m |
| Sink at touchdown | 0.8 m/s | 1.8 m/s | 1.7 m/s (limit 2.0) |
| Touchdown off centreline | 5.0-5.9 m | 11.0 m (FAIL) | 5.6 m (FAIL) |
| Rollout | 190-191 m | 135 m | 142 m |
| Stop off centreline | 11.5-11.6 m (FAIL) | 13.0 m (FAIL) | 10.2 m (FAIL) |

- **Slower and shorter:** touchdown 5.5 m/s slower, rollout 50 m shorter.
- **Harder:** at idle with glide pitch 0 the nose sags from -1 to -4 deg during the glide (as in E0b), so sink at touchdown doubles to just under the limit. A higher `nav_fw_land_glide_pitch` should flatten it and slow the aircraft further.
- **Lateral error grows in the glide.** INAV's glide does not track the runway line: it only holds the landing course (`navigation.c`, `NAV_STATE_FW_LANDING_GLIDE`: `setDesiredPosition(NULL, course, NAV_POS_UPDATE_HEADING)`). The aircraft enters the glide still crossing the line from the base-turn overshoot, heading 45-46 deg against 39.6, and the heading hold brings it back only to 44 deg in the 6 s glide. INAV's heading matched truth to 0.1 deg, so the estimate is not the cause.
- **Kept at 8 m** for the speed; the lateral fault is the S-turn after the base turn, which has to settle before the glide starts.

### E4, line intercept: `nav_fw_wp_tracking_max_angle` 60 against 30 deg

Two landings at 30 deg (`runs/takeoff-20261217-151614`, `-151927`), against the two E3 landings at 60. Calm wind, 600 m final, modifier 200, glide from 8 m.

| | E3 (60 deg) | E4 run 1 (30 deg) | E4 run 2 (30 deg) |
| --- | --- | --- | --- |
| Final approach track error | 6.9-7.5 deg | 2.1 deg | 2.2 deg |
| Worst offset over the last 200 m before the aim point | 21-26 m left | 4.7 m right | 6.6 m right |
| Offset at the aim point (glide start) | 1.7-2.8 m | 3.3 m right | 3.5 m right |
| Touchdown past aim point | 131-133 m | 256 m | 143 m |
| Touchdown off centreline | 5.6-11.0 m (FAIL) | 6.5 m (FAIL) | 6.5 m (FAIL) |
| Touchdown speed | 21.4-21.7 m/s | 21.1 m/s | 21.1 m/s |
| Sink at touchdown | 1.7-1.8 m/s | 1.8 m/s | 1.8 m/s |
| Stop off centreline | 10.2-13.0 m (FAIL) | 10.6 m (FAIL) | 9.8 m (FAIL) |

- **The S-turn is gone.** The aircraft converges from the right without crossing the line and holds it: track error down from 7 to 2 deg. Kept at 30.
- **Later (26 Dec 2026):** 30 makes INAV miss the runway by 110 m or more after some loiter exits, where 60 landed normally in 3 of 3; from another direction 60 missed too, by 16 and 17 m (PR-005). Back to 60 since then (E6, D-057).
- **A steady 3 m right of the centreline on final.** The GPS INAV receives matches truth across the runway to 0.4 m, so this is INAV's tracking, not its estimate: `nav_fw_wp_tracking_accuracy = 2` leaves the track uncorrected within 2 m of the line, and `fwapproach` takes whole degrees, so INAV's line runs at 40 deg against the runway's 39.6.
- **Drift to the right in the glide.** Heading 40.8-41 deg at the glide start, 42.6-43 deg near touchdown, with the course over ground following: the motor-off aircraft yaws right faster than INAV's heading hold corrects. Over the 140-250 m glide that adds 2-3 m.
- **Run 1 was 13 m high on final** (44.7 m AGL 350 m before the aim point, against 31.4 m in run 2) and touched down 256 m past the aim point, inside the 300 m limit. Not yet explained; watch it.

### E5, tracking deadband: `nav_fw_wp_tracking_accuracy` 2 against 1 m

Two landings at 1 m (`runs/takeoff-20261217-152522`, `-152839`), against the two E4 landings at 2 m.

| | E4 (2 m) | E5 run 1 (1 m) | E5 run 2 (1 m) |
| --- | --- | --- | --- |
| Offset at the aim point | 3.3-3.5 m right | 3.4 m right | 3.0 m right |
| Touchdown off centreline | 6.5 m (FAIL) | 6.3 m (FAIL) | 6.7 m (FAIL) |
| Touchdown past aim point | 143-256 m | 146 m | 255 m |
| Stop off centreline | 9.8-10.6 m (FAIL) | 9.7 m (FAIL) | 10.5 m (FAIL) |

- **No effect**: the deadband is not what holds the aircraft 3 m right. The safehome is on the centreline (0.03 m), and INAV's 40 deg line would put the aircraft left of the centreline before the aim point, not right. The aircraft also yaws right in the glide, so the likely cause is a right-turning tendency of the X-Plane Surfwing that INAV's position controller (`nav_fw_pos_xy_p/i/d` 75/5/8) does not fully trim out in the 20 s of final. Not yet proven.
- **Two approach heights.** Of four landings with the 30 deg intercept, two came down final about 13 m high (44.5-44.7 m AGL 350 m before the aim point, entering the final 28-29 m right of the line) and touched down 255-256 m past the aim point; the other two (31.4-31.6 m AGL, 36 m right) at 143-146 m. Not yet explained: INAV scales the final's descent from the altitude where it reaches the final-approach waypoint, so where the base turn ends probably decides it. **Explained 26 Dec 2026:** in the high landings INAV has dropped the final-approach point early (PR-005).

### E6, line intercept again: 60 against 30 deg (26 Dec 2026)

Thirteen landings on rc2, configuration otherwise the normal test setup, in the order 60, 30, 60, 30. None missed the runway.

| | 60 deg (6) | 30 deg (7) |
| --- | --- | --- |
| Worst offset over the last 200 m before the aim point | 12-25 m | 5-13 m |
| Offset at the aim point | 0.5-1.7 m | 2.9-3.3 m |
| Touchdown off centreline (limit 5.0) | 5.0-7.4 m | 4.0-7.0 m |
| Stop off centreline (limit 7.6) | 8.7-10.7 m | 9.1-10.7 m |
| Sink at touchdown | 1.7-1.8 m/s | 1.8 m/s |

- The S-turn is back at 60. The touchdowns are about the same in these thirteen. (First written here: "it is over by the aim point". Wrong, see E7: the offset is small there, but the aircraft is still moving sideways.)
- An ordinary mission also swings 13 m at 30 (`takeoff-20261226-161119`), so 30 does not remove the S-turn everywhere.
- Runs at 60: `takeoff-20261226-155223`, `-155741`, `-160205`, `-161848`, `-162403`, `-162817`; at 30: `-160608`, `-161119`, `-161443`, `-163419`, `-163919`, `-164418`, `-164917`. Two of the 60 deg runs were in wind (5 m/s from 310), the rest calm.
- **TC-101 at 60 lands wider.** Five failsafe landings on the new setting: 8.0-9.7 m off the centreline at touchdown and 9.1-12.4 m at the stop. The ten TC-101 landings of 21 and 23 Dec at 30: 6.3-7.0 m and 9.7-10.4 m. The runway is 15 m wide, so at 60 these touch down just beside it. INAV dropped the final-approach point in all five (PR-005), and they pass the aim point 3.4-6.4 m right of the line.
- **Back to 60** (owner, D-057), because 30 can end more than 110 m beside the runway (PR-005).

### E7, why TC-101 lands wide at 60 deg (26 Dec 2026)

TC-101 flown three times on the patched PR-005 build (`b6581658`, D-056: not test results), same settings, to see whether the dropped final-approach point is the reason. **It is not:** INAV kept the point for 8.3 s in all three, and they landed wider.

| | rc2 (5) | Patched build (3) |
| --- | --- | --- |
| Final-approach point | dropped after 0.02 s | kept 8.3 s |
| Touchdown past the aim point | 265-268 m | 143-144 m |
| Touchdown off centreline | 8.0-9.7 m | 11.4-13.9 m |
| Stop off centreline | 9.1-12.4 m | 12.3-15.2 m |

What the logs show, at the moment the motor stops for the glide (offsets from the runway's true line, + = right):

| Landings | Motor off, from the aim point | Offset | Moving right at | Drift in the glide |
| --- | --- | --- | --- | --- |
| TC-101 patched (3) | 46-47 m before | 1.9 to 4.9 m | **4.1-4.6 deg** | **8.3-9.1 m** |
| Descent on time at 60, others (`-155223`, `-162403`, `-152610`) | 21-30 m before | -3.4 to -1.2 m | 3.4-5.0 deg | 7.3-8.6 m |
| Late descent at 60 (TC-101 on rc2, all 5) | 107-109 m past | 5.9 to 8.3 m | -0.4 to -0.1 deg | 1.0-1.7 m |
| Descent on time at 30 (`-163919`) | 23 m before | 2.8 m | 0.4 deg | 3.1 m |

- **The S-turn is not finished when the motor stops.** The aircraft is still crossing the line to the right, and in the glide INAV holds the landing heading, not the line, so it keeps drifting.
- A late descent hides this: the aircraft has another 130 m or more to settle. That is a side effect of losing the final-approach point, so **landings at 60 will get wider on INAV builds with #12176.**
- INAV's position estimate is not the cause: within 0.4 m of truth across the runway over the last 100 m before the aim point, in the seven landings where the log covers it.
- The PR-005 fix is not the cause either: in these three flights the point was given up at 188-189 m, at the normal lead distance, 29-30 deg off the leg, where the fix does nothing.
- Runs: `takeoff-20261226-181236`, `-181856`, `-182518`. Logs: `runs/blackbox/2026-12-26-tc101-pr005-patched-*.bbl` (not in git).
- To try: 45 deg (done, E8), or a longer final, which needs the terrain checked first.

### E8, line intercept at 45 deg: no compromise (26 Dec 2026)

Four landings with `nav_fw_wp_tracking_max_angle = 45`, everything else as in E7 (`track-angle-30` with 45 in it). Trials on test builds, not test results.

| Run | Build | Flight | Final-approach point | Motor off: offset, moving right at | Touchdown off centreline |
| --- | --- | --- | --- | --- | --- |
| `takeoff-20261226-184421` | patched `b6581658` | TC-101 | kept 7.7 s | 7.1 m, 2.2 deg | 12.1 m |
| `takeoff-20261226-185041` | patched `b6581658` | TC-101 | kept 7.7 s | 6.8 m, 2.6 deg | 12.7 m |
| `takeoff-20261226-185857` | unpatched `3b49f08` | from 270 deg | kept 7.6 s | -0.6 m, 2.6 deg | 6.3 m |
| `takeoff-20261226-190442` | unpatched `3b49f08` | northwest | **dropped after 0.013 s** | far off the line | **46.4 m** |

- **TC-101 lands no nearer the centreline** than at 60 on the same build (11.4-13.9 m). The aircraft crosses the line more slowly, but is already 7 m right of it when the motor stops.
- **A lost final-approach point costs 46 m,** between 16-17 m at 60 and 112-133 m at 30.
- So `autoland-ge99` stays at 60. The angle alone does not bring these landings onto the runway.
- Configurations `2026-12-26-skystarsf722hdpro-26.txt` and `-27.txt`; logs `runs/blackbox/2026-12-26-angle45-*.bbl` (not in git).

### E9, 30 deg again, with the skipped base leg fixed (31 Dec 2026)

E6 went back to 60 because at 30 INAV could skip the base leg and miss the runway (PR-005). With the fix of [#12416](https://github.com/iNavFlight/inav/pull/12416) on rc2 (build `aefd0988e`) that reason is gone, so TC-101 was flown four times at each angle on that build, in calm air. Everything else is the same. Patched build: not test results (D-056).

| Offset from the centreline, + = right | 60 deg (4) | 30 deg (4) |
| --- | --- | --- |
| 200 m before the aim point | -17.1 to -17.4 m | -3.7 to -4.9 m |
| 100 m before | -4.7 to -5.1 m | -0.8 to 0.2 m |
| At the aim point | 4.1 to 5.0 m | 3.2 to 3.8 m |
| Touchdown (limit 5.0) | 11.2 to 11.9 m | **6.9 to 7.3 m** |
| Stop (limit 7.6) | 13.8 to 14.8 m | **10.4 to 10.5 m** |
| Heading off the runway at touchdown | 4.3 to 4.4 deg | 3.5 to 3.7 deg |
| Touchdown past the aim point | 122 to 127 m | 122 to 125 m |
| Base leg flown | 4 of 4, 7.7 s | 4 of 4, 8.2 to 8.3 s |

- **The S-turn is mostly gone and the landings are 4 to 5 m nearer the centreline, but both limits are still missed.**
- **What is left is a steady drift to the right that begins on the powered final:** on the line 100 m before the aim point, 3 to 4 m right at the aim point, 7 m right at touchdown, heading 3.5 deg right. E4 and E5 saw the same. The cause is not proven: a right-turning tendency of the X-Plane model, or something left over from the left-hand pattern.
- A mirrored pattern (right-hand, same runway direction) tells the two apart (flown, E10): if the drift stays to the right, it is the aircraft model or its trim. One earlier landing hints at both (`takeoff-20261226-153824`, right-hand, 60 deg, patched build): it swung in from the other side and touched down only 0.5 m off, but again with its heading 3.6 deg to the right. If the aircraft pulls right by about 6 m and the swing adds or takes away about as much, all of these landings fit. One flight, so only a guess.
- Ground for the right-hand pattern, from elevation minus height above ground in 716 logged flights: no higher than the aim point under the mirrored path of `takeoff-20261231-105448` or within 100 m of it. The aim point lies 12 m above the takeoff spot, so the pattern, 50 m above home, is about 40 m above that ground. The right-hand landing of 26 Dec was never below 41 m there. The nearest higher ground, 19 m above the aim point, is about 600 m before the start of the pattern.
- `autoland-ge99` stays at 60: stock rc2 does not have the fix, and at 30 it can miss the runway by more than 100 m.
- Configurations `2026-12-31-skystarsf722hdpro-11.txt` (60) and `-14.txt` (30); suites `tc101-pr12416-20261231-080405` and `tc101-pr12416-angle30-20261231-105027`; log `runs/blackbox/20261231-110918.bbl` (not in git).

### E10, the same landing mirrored: two causes (31 Dec 2026)

As E9 at 30 deg (rc2 with #12416, build `aefd0988e`), with only the pattern changed to right-hand (`land-right-pattern`). Four TC-101 landings, calm air, base leg flown in all four. Patched build: not test results (D-056).

| Offset from the centreline, + = right | Left-hand pattern (E9, 4) | Right-hand pattern (4) |
| --- | --- | --- |
| At the aim point | 3.2 to 3.8 m | **-3.4 to -4.6 m** |
| Touchdown (limit 5.0) | 6.9 to 7.3 m | **-0.2 to -1.3 m** |
| Stop (limit 7.6) | 10.4 to 10.5 m | 2.1 to 2.8 m |
| Added between the aim point and touchdown | 3.5 to 4.0 m | 3.2 to 3.4 m |
| Added on the ground | 3.1 to 3.6 m | 2.9 to 3.5 m |
| Heading off the runway at touchdown | 3.5 to 3.7 deg | 3.5 deg |

1. **From the pattern, changes sides with it:** INAV passes the aim point about 4 m off the line, on the far side of the last turn. It has not finished settling onto the line.
2. **From the aircraft model or its trim, always to the right:** 3 to 4 m in the glide and about 3 m on the ground, with the heading going 3.5 deg to the right. In the glide INAV holds left roll (about -20 of its command units) for wings that are nearly level, in both patterns, so the model wants to roll right. Two candidates are left (below).

- In the right-hand pattern the two cancel, and **all four landings are inside both centreline limits**, which only 20 of the 364 graded landings so far are, these four included. That is luck, not accuracy, so the pattern stays as it is.
- So about 6 to 7 of the 10.5 m at the stop belong to our simulated aircraft, not to INAV.
- Configuration `2026-12-31-skystarsf722hdpro-15.txt`; suite `tc101-pr12416-right30-20261231-114028`; log `runs/blackbox/20261231-115956.bbl` (not in git).

#### Why the model pulls right: what its file says (31 Dec 2026)

Read from `NK_FPVSW.acf` (the installed INAV version of the Surfwing; nothing changed). Lengths in the file are feet.

- **Symmetric, so not the cause:** the wing panels (every value the same or mirrored), centre of gravity, fuel tank, trim, wheel positions, and the control surfaces as measured (D-030).
- **Candidate 1, a crooked body part:** `_part/58`, a 9 cm long body near the nose, is mounted 3.4 cm right of the centre, turned 90 deg on its side and tilted 8 deg, so it points sideways. It has no partner on the left. The 2018 original has it too.
- **Candidate 2, the propeller:** one propeller, turning one way (`_prop_dir` 1). Its twist and its wash on the fin change with throttle.
- Only the left main wheel has a brake (`_gear/2`). The harness releases the parking brake on arming and does not brake after landing, so this should not matter.

What the flights show (12 calm TC-101 flights of 31 Dec, straight and nearly level, medians):

| Throttle command | Airspeed | INAV's roll command | Track minus heading |
| --- | --- | --- | --- |
| 50 to 100 (cruise) | 31.9 m/s | -10.4 | -0.3 deg |
| -100 to 50 | 32.5 m/s | -11.0 | -0.6 deg |
| -500 (motor stopped) | 25.9 m/s | -17.6 | -1.0 deg |

So the aircraft always needs some left roll and flies with its nose a little right of its track, most of all in the glide. Speed and throttle change together in these flights, so they cannot tell the two candidates apart. A copy of the model with part 58 straightened, and one with the propeller reversed, would. Both are made by [`aircraft/surfwing-copies/make_copies.py`](../aircraft/surfwing-copies/make_copies.py), and flown below.

The 3 m added on the ground need no pull of their own: the aircraft touches down moving 2 to 3 deg to the right, rolls about 130 to 250 m, and its heading comes back to the runway's meanwhile.

**Both copies flown, 31 Dec 2026: neither candidate is the cause.** Two TC-101 landings each on stock rc2 with the normal test setup, 60 deg, calm; all four PASS. Medians over straight, nearly level flight:

| Model | Flights | Roll command, cruise | Roll command, glide | Track minus heading, cruise | Track minus heading, glide | Touchdown |
| --- | --- | --- | --- | --- | --- | --- |
| Original | 18 | -10.4 | -17.7 | -0.3 deg | -1.0 deg | 9.0 to 10.2 m right (last 6 on stock rc2) |
| Part 58 straight | 2 | -9.1 | -19.7 | -0.2 deg | -1.0 deg | 9.6, 9.7 m right |
| Propeller reversed | 2 | **-36.4** | -26.2 | **-2.5 deg** | -2.0 deg | 11.5, 13.4 m right |

- Part 58 makes no difference.
- **The propeller pulls to the left and hides part of the pull to the right.** Reversed, it adds to it instead. Halfway between the two directions the roll command is about -23 in cruise and -22 in the glide, so what is left is a steady pull to the right that hardly depends on the motor. It also fits the swerve to the left at full power on the takeoff roll.
- The source of that steady pull is not found. Not trim, wind, or weight off the centre (read from X-Plane: all zero), nor the bridge, which passes INAV's commands on without an offset. The single fins (`_wing/18`, `19`, `24`) have not been examined.
- Only two flights per copy, and few straight stretches in the reversed one's (43 and 8 half-second samples), so its numbers are rough; the direction is clear.
- Left there: INAV holds the aircraft against it, and the landing numbers should be read with it in mind.
- Suites `surfwing-part58-20261231-140631` and `surfwing-prop-20261231-142312`. Modified models: not test results.

Next experiments: the position controller's I gain (`nav_fw_pos_xy_i`) for the steady offset, the cause of the two approach heights, then glide pitch, all with X-Plane's wind fixed.

## Before more landings

- **Weather.** X-Plane's wind is not calm (2.6 m/s from 185 deg on 17 Dec). Set it to calm for E1-E5 so runs repeat and INAV lands on 05.
- **FC writes.** Every settings change goes through `apply-config` with the owner's confirmation.
