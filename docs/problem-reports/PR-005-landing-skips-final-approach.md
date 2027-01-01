# PR-005: INAV's landing pattern skips the final-approach point and lands beside the runway

| | |
| --- | --- |
| Status | Open in INAV. Our fix works in the 7 flights that needed it (26 Dec 2026, below); reviewed by the owner on 30 Dec 2026 and open at INAV as [#12416](https://github.com/iNavFlight/inav/pull/12416) since then (D-055). Flown again on 31 Dec, on rc2: 4 of 4 landings fly the base leg (below). Cause found by reading the source and replaying it over logged flights; shown without any fault on 24 Dec 2026. Two ways to skip the point: the defect INAV fixed in #12176, and a second one, described below, that is still there in a build with that fix (nightly 20261223.554, `9af67f8`). With that build, `nav_fw_wp_turn_max_lead_time` 4000 cured it in 3 of 3 landings and 6000 missed in 3 of 3 |
| Found | 23 and 24 Dec 2026, TC-205 and TC-206 (`takeoff-20261223-194313`, `takeoff-20261224-065126`, `takeoff-20261223-175444`) |
| Where | INAV 10.0.0-rc2 (`f1cd5c6f`, the firmware on the FC): `navigation.c` (`NAV_STATE_FW_LANDING_APPROACH`, `isWaypointReached`, `setLandWaypoint`), `navigation_fixedwing.c` (`calculateVirtualPositionTarget_FW`) |
| Effect | INAV lands by itself 50 to 155 m beside the runway, with a good position and no warning |

## Correction, 26 Dec 2026

Read this first: parts of the sections below are wrong. INAV's own targets were read from every blackbox log with a landing, and the source again at `3b49f08`.

**Skipping FINAL is not enough to miss the runway.** On rc2 INAV drops FINAL after 9 to 27 ms in all five other landings logged, whatever the distance, and those with GPS landed normally:

| Log | Firmware | FINAL was the target for | Landing |
| --- | --- | --- | --- |
| `2026-12-25-tc203` | rc2 | 9 ms, from 293 m | not graded |
| `2026-12-25-warmup` | rc2 | 16 ms, from 197 m | 6.0 m off the centreline |
| `2026-12-25-tc206` | rc2 | 17 ms, from 446 m | on the estimate, no GPS |
| `2026-12-24-tc206-headwind` | rc2 | 27 ms, from 189 m | on the estimate, no GPS |
| `2026-12-24-tc206-wind` | rc2 | 21 ms, from 156 m | on the estimate, no GPS |

So the replay table under "Evidence" ("FINAL reached 1 s or more after TURN", 74 flights) does not describe rc2. What it does pick out is the geometry that ends in a miss.

**The leg to LAND is the runway line**, not a line from the aircraft's position: `calculateAndSetActiveWaypointToLocalPosition` takes the bearing from the waypoint before. INAV does steer back. In `takeoff-20261224-161058` the aircraft closes on the line at about 25 deg all the way down, from 369 m beside it 20 s before touchdown to 201 m at 7 s, and runs out of room.

**Our own setting may be a large part of it.** The angle onto the line is limited by `nav_fw_wp_tracking_max_angle`. `autoland-ge99` sets 30, the lowest INAV allows; the default is 60. At 60 the same flight might get back to the line in time. That was an estimate from the track; the flights below show something else.

**What makes the bad case:** the loiter exit sends the aircraft to TURN flying almost straight away from FINAL, a turn of about 157 deg. INAV begins it 190 m early as for an ordinary corner, FINAL is dropped at once, and the turn goes the short way, away from the runway.

**Flown at 60 and 30 deg, 26 Dec 2026.** Northwest mission, unpatched `3b49f08`, lead time at its default 6000, same wind, in this order:

| Run | `nav_fw_wp_tracking_max_angle` | Turn at TURN | Aircraft to FINAL when that bank began | Touchdown off the centreline |
| --- | --- | --- | --- | --- |
| `takeoff-20261226-123950` | 60 (default) | right, towards the runway | 212 m | 4.6 m |
| `takeoff-20261226-124446` | 30 (ours) | left, away from it | 145 m | **113.6 m** |
| `takeoff-20261226-125011` | 60 (default) | right, towards the runway | 193 m | 5.8 m |

- **Our setting decides whether this mission misses.** The 30 deg miss is the same as before; at 60 both landings are normal (they fail `grade-landing` only on 9.6 m at the stop and 5.8 m at touchdown).
- **Not for the reason predicted above.** At 60 the aircraft does not get back from a miss: it takes another path to TURN, is farther from FINAL there, and turns the right way.
- **INAV was not cleared by this** (and the next table shows the miss at 60). 193 and 212 m are close to the lead distance of about 190 m, so the margin may be small, and another loiter exit might still miss at 60. That is a guess: the distances are from the true track, 25 deg of bank being the mark, not from INAV's own switch of target. The blackbox flash was full, so whether FINAL was skipped in these three flights is not known.

**INAV misses at its default angle too, 26 Dec 2026.** Five more landings at 60, same build, wind and lead time, coming home from different directions (`missions/pr005-ge99-*.mission`, the bearing of the last waypoint from the safehome):

| Run | From | FINAL became the target at | Lead limit | FINAL stayed the target for | Touchdown off the centreline |
| --- | --- | --- | --- | --- | --- |
| `takeoff-20261226-133147` | 270 deg | no log | | | **16.0 m**, track error 29.3 deg |
| `takeoff-20261226-134252` | 270 deg | 181 m | 191 m | **0.026 s** | **17.1 m**, track error 29.1 deg |
| `takeoff-20261226-134900` | 285 deg | 220 m | 191 m | 10.5 s | 3.3 m |
| `takeoff-20261226-132752` | 300 deg (northwest) | 188 m | 186 m | 13.4 s | 5.4 m |
| `takeoff-20261226-133642` | 330 deg | no log | | | 0.1 m, every landing check passed |

- **So it is INAV's defect, and our 30 deg makes it much worse.** With FINAL dropped the aircraft still turns away from the runway. At 60 it gets most of the way back (16 and 17 m off, still crossing the line at 29 deg), at 30 it does not (110 to 133 m).
- The northwest mission at 60 escapes by about 2 m.
- **The cause fits all nine logged landings on builds with #12176:** FINAL is dropped at once in the four where it is set inside the lead limit, and kept for 10 to 21 s in the five where it is not. In all nine the aircraft flies 133 to 173 deg away from the base leg at that moment; when FINAL is given up normally, it is within 29 deg of it.
- One landing fills the flash or nearly, hence the two without a log. Logs: `runs/blackbox/2026-12-26-pr005-base-60-*.bbl` (not in git).

**Fix, flown 26 Dec 2026 (table below):** in the landing approach, begin a turn early only when the course is within 60 deg of the leg to that point. The lead distance assumes an aircraft that flies along the leg. Patch: [repro/pr005-fix.patch](repro/pr005-fix.patch), commit `b6581658c` on the local branch `fix-autoland-base-leg` of our INAV fork (based on `3b49f08`; nothing it touches has changed in `maintenance-10.x` up to `d8783cbc0`).

- By the logged courses it blocks all four drops and changes none of the five normal turns.
- Two new unit tests pass, and fail with the rule switched off. INAV's other tests pass in the 44 programs that build here (530 tests); the five DroneCAN programs do not compile with MinGW, with or without the patch.

Patched build (`b6581658`, D-056: evidence for the fix, not test results), same wind and lead time, in this order:

| Run | From | Angle | FINAL became the target at | Course off the base leg | FINAL stayed the target for | Touchdown off the centreline | Without the fix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `takeoff-20261226-140854` | 270 deg | 60 | 293 m | 109 deg | 7.8 s | 8.6 m, landed toward 40 | not comparable |
| `takeoff-20261226-141432` | 270 deg | 60 | **180 m** (limit 191) | 173 deg | 18.8 s | **5.1 m** | 0.026 s, 17.1 m |
| `takeoff-20261226-142050` | 330 deg | 60 | 241 m | 126 deg | 9.8 s | 0.1 m | 0.1 m |
| `takeoff-20261226-142746` | 300 deg | 30 | **110 m** (limit 191) | 156 deg | 18.4 s | **0.3 m**, every landing check passed | 0.013 to 0.021 s, 112 to 133 m (nightly) |

- **Two flights exercised the fix, the second and the fourth, and both kept FINAL.** They reached TURN at the same distance and course as flights that dropped it.
- The first landed the other way (toward 40 instead of 220), where FINAL was outside the lead limit. It says nothing about the fix. The wind is almost square to the runway, so either direction can come out.
- The other checks that failed: 5.1 and 8.6 m at touchdown (limit 5.0), 8.8 and 9.7 m at the stop (limit 7.6), as on unpatched builds; sink 2.2 m/s in the third (limit 2.0; 1.7 without the fix). One flight each, so no trend can be read from it.

**Repeats and regression flights, same patched build, 26 Dec 2026.** Nine more, wind as above except run 4 (calm), in this order:

| | Run | Mission | Angle | FINAL became the target at | FINAL stayed the target for | Touchdown off the centreline | Stop off the centreline |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `takeoff-20261226-144834` | northwest | 30 | **110 m** (limit 191) | 18.5 s | 0.0 m | 1.2 m |
| 2 | `takeoff-20261226-145455` | northwest | 30 | **131 m** (limit 191) | 18.1 s | 0.9 m | 3.9 m |
| 3 | `takeoff-20261226-150115` | northwest | 30 | **122 m** (limit 191) | 18.3 s | 0.5 m | 1.1 m |
| 4 | `takeoff-20261226-150800` | `tc001-ge99-box` | 30 | 263 m | 8.8 s | 6.0 m | 7.7 m |
| 5 | `takeoff-20261226-151425` | from 270 deg | 60 | 294 m | 7.7 s | 6.8 m, toward 40 | 8.3 m |
| 6 | `takeoff-20261226-152020` | from 270 deg | 60 | **137 m** (limit 190) | 18.1 s | 2.8 m | 8.8 m |
| 7 | `takeoff-20261226-152610` | from 270 deg | 60 | 294 m | 7.8 s | 6.4 m, toward 40 | 7.7 m |
| 8 | `takeoff-20261226-153148` | from 270 deg | 60 | **177 m** (limit 191) | 18.8 s | 5.2 m | 11.1 m |
| 9 | `takeoff-20261226-153824` | from 270 deg, right-hand pattern | 60 | 278 m | 8.3 s | 0.5 m, toward 40 | 0.5 m |

- **With the first four, seven flights have exercised the fix, and all seven kept FINAL** (18.1 to 18.8 s): four from the northwest at 30 deg, 0.0 to 0.9 m off, and three from the west at 60, 2.8 to 5.2 m off. Without it the same missions gave 112 to 133 m and 16 to 17 m.
- **The right-hand pattern landed well but did not exercise the fix:** FINAL was set 278 m away, outside the limit. It shows that the rule does no harm there, not that it cures a right-hand miss.
- **The ordinary mission passes `grade-mission`:** 35.9 deg of bank at most, legs flown within 8.2 m. The rule acts only in the landing approach.
- Runs 1, 2, 3 and 9 pass every landing check. Runs 4 to 8 fail only on the centreline limits (5.0 m at touchdown, 7.6 m at the stop), as unpatched landings here often do. Sink was 1.6 to 1.9 m/s, so the 2.2 m/s above was not seen again; that mission was not repeated.
- Still open: a right-hand landing that reaches the bad geometry, other approach lengths and speeds, any other airframe, a real aircraft.
- Configurations: `2026-12-26-skystarsf722hdpro-15.txt` (runs 1 to 4), `-16.txt` (5 to 8), `-17.txt` (9, with the variant `land-right-pattern`). Logs: `runs/blackbox/2026-12-26-pr005-patched-r2-*.bbl` (not in git).

- Configurations of the first three flights: `2026-12-26-skystarsf722hdpro-6.txt`, `-7.txt`, `-8.txt`. The angle is the only setting that differs, except stored gyro zeros in the first.

**A second symptom: a late, steep descent (26 Dec 2026).** Landings here touch down in two groups, about 140 or about 260 m past the aim point, with the final about 13 m higher in the second (an open question in `docs/autoland.md` since 17 Dec). FINAL dropped early is the reason:

- When LAND becomes the target, INAV takes the distance and height of that moment as the start of the descent. If FINAL is dropped before the aircraft has flown the base leg, it is still flying away from LAND or level with it. It then holds its height until it is back within that distance, and comes down more steeply.
- Four standard landings on rc2, normal setup, same start, logged:

  | Run | FINAL set at | kept for | LAND set at | Descent begins, before the aim point | Touchdown past the aim point |
  | --- | --- | --- | --- | --- | --- |
  | `takeoff-20261226-163419` | 212 m | **0.010 s** | 1080 m | 464 m | **256 m** |
  | `takeoff-20261226-163919` | 211 m | 6.9 s | 1283 m | 665 m | 145 m |
  | `takeoff-20261226-164418` | 211 m | 6.9 s | 1283 m | 666 m | 145 m |
  | `takeoff-20261226-164917` | 211 m | 6.9 s | 1283 m | 665 m | 145 m |

- The eight other landings checked fit as well: FINAL dropped at once, descent from 445 to 454 m (2); FINAL kept, from 642 to 843 m (6).
- **This corrects "rc2 drops FINAL in every landing logged" above:** it does not always. At 211 to 212 m, outside the lead limit, the same landing kept it three times and lost it once. That is the timing-dependent defect of #12176.
- `takeoff-20261226-125011` (northwest at 60 deg, unpatched, 5.8 m off, no log) also came down late and steep, 265 m past the aim point. So FINAL was probably dropped there too, without a miss.
- None of the 13 patched landings came down late.
- Three TC-101 flights on the patched build (`takeoff-20261226-181236`, `-181856`, `-182518`) kept FINAL for 8.3 s from 319 to 320 m, outside the lead limit, so they do not exercise the fix. They landed 11.4 to 13.9 m off the centreline because of the S-turn at 60 deg, not the fix (E7 in `docs/autoland.md`).
- At 45 deg the northwest mission on unpatched `3b49f08` lost FINAL after 0.013 s, set at 143 m (limit 188), and touched down 46.4 m off (`takeoff-20261226-190442`): the smaller the angle, the larger the miss.
- **TC-101 loses FINAL every time on rc2:** 5 of 5 failsafe landings at 60 deg (`takeoff-20261226-171711`, `-172405`, `-173100`, `-173755`, `-174449`), set at 324 to 325 m, far outside the lead limit, and dropped after 18 to 21 ms. That is #12176's defect, not the second one. All five came down late, 265 to 268 m past the aim point and 8.0 to 9.7 m off the centreline. Logs: `runs/blackbox/2026-12-26-tc101-60-*.bbl`.
- Logs: `runs/blackbox/2026-12-26-heights-rc2-*.bbl` (not in git).

## What happens

INAV flies its landing through three points: TURN, FINAL (start of the final approach, on the runway line) and LAND. With our settings TURN is 300 m to the side of FINAL.

It begins each turn early, before the point. The lead distance grows with the turn angle and is capped at `nav_fw_wp_turn_max_lead_time` (default 6000 ms), about 192 m at our 32 m/s. Beginning the turn counts as reaching the point.

INAV leaves its landing loiter when 30 s are up, on whatever heading it has. From some headings it flies to TURN from the runway side:

1. TURN counts as reached 192 m before it, which is then only about 160 m from FINAL.
2. The turn at FINAL is 90 deg (INAV measures it from the leg TURN to FINAL), which asks for about 204 m of lead (149 m of radius and 55 m of roll-in), so its lead distance is the full 192 m too. The aircraft is already inside it, and FINAL counts as reached in the same moment.
3. INAV makes for LAND from there, about 130 m beside the runway line, flying away from it. It draws the new track from its present position, not along the runway, so nothing brings it back to the runway line. It turns the short way round, which takes it up to 400 m out, and glides down beside the runway.

## Evidence

The rules above were replayed over the true track of every logged landing with a pattern (79 flights):

| Replay says | Flights | Touchdown off the centreline |
| --- | --- | --- |
| FINAL skipped at the same moment as TURN | 3 | 154.4, 155.3 and 49.6 m: the three largest of the 79 |
| FINAL reached 1 s or more after TURN | 74 | at most 19.5 m |
| TURN never reached | 2 | 14.1 and 8.7 m (17 Dec, first landing runs) |

- The track turns left at TURN in both 155 m misses, as step 3 says, instead of right towards FINAL.
- All three had a GPS loss, but the cause does not need one. In the two TC-205 runs GPS was back and the position sent to INAV was within a few metres of truth. The GPS loss changes when, and so on which heading, INAV leaves the loiter.

**Three more, flown after the replay was written** (24 Dec, suite `gps-loss-wind-20261224-124846`, TC-205, GPS back for the landing). The replay marks FINAL as skipped in all three:

| Run | Loiter exit heading | Touchdown off the centreline |
| --- | --- | --- |
| `takeoff-20261224-125428` | 127 deg | 155.4 m |
| `takeoff-20261224-130047` | 170 deg | 115.5 m |
| `takeoff-20261224-130706` | 168 deg | 113.5 m |

The same mission in the same wind without a fault (`takeoff-20261224-064401`) left the loiter at 59 deg, skipped nothing and touched down 2.4 m off.

**Shown without a GPS loss** (24 Dec, same wind, 3D fix in every frame, no fault). Two missions that differ in where INAV starts for home; the replay agrees with both landings:

| Run | Mission | Loiter exit heading | Replay says | Touchdown off the centreline |
| --- | --- | --- | --- | --- |
| `takeoff-20261224-143756` | `pr005-ge99-northeast` | 237 deg | FINAL 7.9 s after TURN | 0.7 m, every landing check passed |
| `takeoff-20261224-144236` | `pr005-ge99-northwest` | 140 deg | FINAL skipped, 172 m away when TURN counted | 154.8 m |

To reproduce: `pixi run takeoff --port COM11 --rx-port COM10 --program mission --mission missions/pr005-ge99-northwest.mission --handover-agl 200 --end land --wind 5,310`, then `pixi run grade-landing`. Flown four times, two of them at 4000: it missed every time.

## INAV's own fix does not cover this

INAV merged [#12176](https://github.com/iNavFlight/inav/pull/12176) into `maintenance-10.x` on 23 Dec 2026, after rc2: "fixed-wing autoland no longer skips the base leg". Same symptom (55 to 84 m off the centreline in its author's tests), other trigger: after TURN, the early-turn check could compare the *old* distance, left over from TURN, with FINAL's lead distance. It depended on timing. The fix sets the distance afresh.

Here the *fresh* distance is already too short: 159 to 164 m from FINAL, lead distance 192 m. The early-turn check itself is the same in rc2 and in the branch on 24 Dec, so from the source the fix leaves this case as it is. Not tested. rc2 has the other defect too, but it would strike at any loiter exit heading, and none of the other 74 flights that reached TURN shows a skip in its touchdown.

## Workaround tried: it does not cure it

24 Dec, `nav_fw_wp_turn_max_lead_time` 4000 saved on the FC (variant `land-turn-lead`), otherwise as above. One flight each:

| Run | Mission | Loiter exit heading | Distance to FINAL when TURN counted | Lead limit | Touchdown off the centreline |
| --- | --- | --- | --- | --- | --- |
| `takeoff-20261224-145537` | northwest | 138 deg | 205 m | 128 m | **198.3 m** |
| `takeoff-20261224-150127` | northeast | 237 deg | 256 m | 128 m | 0.2 m, every landing check passed |

- The setting worked as such: the turn at TURN began 2 s later than with 6000.
- In the northwest flight the aircraft again turned left at TURN, away from FINAL, and rolled out on the bearing to LAND. So FINAL was skipped again, 205 m away, where the rule under "What happens" does not allow it. The replay predicted no skip.
- **A second way to skip exists, and the blackbox shows it.** The northwest mission flown again at 4000 (`takeoff-20261224-151720`, 202.6 m off), INAV's own target from the log:

  | Time in the landing approach | Target | INAV's position |
  | --- | --- | --- |
  | 0 to 23.837 s | TURN | |
  | 23.837 s | FINAL | 127.0 m from TURN, 208.4 m from FINAL, 32.0 m/s |
  | 23.850 s | LAND | 208.8 m from FINAL |

  FINAL was the target for 13 ms. At 208 m it is outside the 128 m lead limit, but the 127.0 m left over from TURN is inside it. That is #12176's defect as its author describes it (the variable itself is not logged; no other rule in the source allows a skip there).
- That defect depends on timing. It may also have a part in the misses at 6000, where both ways are open. Why it struck in 2 of 2 northwest landings at 4000, and apparently in none of about 80 landings that the replay calls normal, is not known.
- Flown again at 6000 (`takeoff-20261224-152143`): 152.0 m off. The northwest mission has now missed in 4 of 4 landings, two at each setting. The flash filled up before this landing, so INAV's target is not logged for it.
- INAV's bearing check (over 100 deg from the leg) does not explain it: the bearing to FINAL was 20 deg off the leg.

## On a build with INAV's fix

INAV nightly 20261223.554 (`9af67f8`, contains #12176), same configuration and wind, northwest mission, 24 Dec. INAV's own targets from the blackbox:

| | `takeoff-20261224-161058` | `takeoff-20261224-161740` |
| --- | --- | --- |
| `nav_fw_wp_turn_max_lead_time` | 6000 (default) | 4000 |
| Loiter exit heading | 157 deg | 156 deg |
| FINAL became the target | 128.2 m from FINAL, 190.3 m from TURN, 31.9 m/s | 176.4 m from FINAL, 126.2 m from TURN, 31.8 m/s |
| Lead limit | 191 m: FINAL already inside it | 127 m: FINAL outside it |
| LAND became the target | **13 ms later** | 20.1 s later |
| Touchdown off the centreline | **133.3 m** | 1.1 m |

- Both came out as expected from the source before the flights. The early-turn check is unchanged in this build.
- So #12176 is needed but not enough: with the default lead time, FINAL is still skipped when TURN is counted closer to it than the lead distance.
- **Repeated the same day, in the order 4000, 6000, 6000, 4000:**

  | Run | Setting | FINAL became the target at | and stayed it for | Touchdown off the centreline |
  | --- | --- | --- | --- | --- |
  | `takeoff-20261224-162615` | 4000 | 177.0 m | 21.0 s | 0.3 m |
  | `takeoff-20261224-163223` | 6000 | 127.8 m | 13 ms | 129.6 m |
  | `takeoff-20261224-163809` | 6000 | 110.0 m | 20 ms | 111.8 m |
  | `takeoff-20261224-164444` | 4000 | 177.2 m | 21.0 s | 0.4 m |

  In both 4000 repeats INAV disarmed just before the harness counted the aircraft as stopped, so `grade-landing` failed them on the stop alone (harness fault, not INAV's).
- The nightly is about 300 commits newer than rc2 and differs in other ways too (more bank against wind in turns and loiters, airspeed-based PID scaling on by default), so the loiter exits are not the same as on rc2.

## Flown on rc2 with only this change, 31 Dec 2026

TC-101 in calm air on rc2 plus the commit of #12416 (build `aefd0988e`; it applies without conflicts). INAV's log shows the base leg flown for 7.7 s in 4 of 4 landings.

| | Landings | Touchdown past the landing point | Beside the centreline |
| --- | --- | --- | --- |
| rc2, night of 30 Dec | 8 | 266 to 272 m | 8.5 to 10.1 m |
| rc2 with #12416 | 4 | 122 to 127 m | 11.2 to 11.8 m |

The landings are shorter, but not nearer to the centreline: that steady offset is a separate open question. The eight landings of the night have no INAV log, so their skipped base leg is inferred from the logged long landing in [inav-issues/11751.md](../inav-issues/11751.md). These runs are on a patched build and do not count for TC-101 (D-056).

## Flown on today's INAV with and without the change, 1 Jan 2027

For the reviewers of #12416: `maintenance-10.x` of that day (`ce266fa77`, with #12176 and #12415), then the same with #12416 (`8788c6b27`), on the Skystars. Suites `pr005-west` (INAV's default angle of 60 deg, twice) and `pr005-northwest` (30 deg), wind 5 m/s from 310 deg above 140 m AGL. Times and distances are from INAV's own log.

| Build | From | Run | FINAL became the target at | Course off the base leg | FINAL stayed the target for | Touchdown off the centreline | Past the aim point |
| --- | --- | --- | --- | --- | --- | --- | --- |
| without | west | `takeoff-20270101-064631` | 151 m | 177 deg | **0.017 s** | 15.6 m | 246 m |
| without | west | `takeoff-20270101-065054` | 297 m | 108 deg | 7.6 s | 7.3 m, toward 40 | 163 m |
| without | west | `takeoff-20270101-065548` | 154 m | 176 deg | **0.017 s** | 15.0 m | 241 m |
| without | west | `takeoff-20270101-065943` | 158 m | 174 deg | **0.025 s** | 12.7 m | 234 m |
| without | northwest | `takeoff-20270101-070553` | 110 m | 157 deg | **0.017 s** | **108.2 m** | 188 m |
| without | northwest | `takeoff-20270101-071008` | 110 m | 157 deg | **0.025 s** | **108.5 m** | 185 m |
| with | west | `takeoff-20270101-071903` | 296 m | 109 deg | 7.6 s | 6.4 m, toward 40 | 162 m |
| with | west | `takeoff-20270101-072317` | 161 m | 175 deg | 19.4 s | 5.5 m | 123 m |
| with | west | `takeoff-20270101-072831` | 155 m | 176 deg | 19.6 s | 3.9 m | 126 m |
| with | west | `takeoff-20270101-073243` | 166 m | 173 deg | 19.1 s | 5.5 m | 122 m |
| with | northwest | `takeoff-20270101-073925` | 110 m | 157 deg | 18.8 s | 0.2 m | 76 m |
| with | northwest | `takeoff-20270101-074412` | 110 m | 156 deg | 18.8 s | 0.4 m | 76 m |

- **In the bad geometry (FINAL set at 166 m or less) the base leg was lost in 5 of 5 landings without the change and kept in 5 of 5 with it.**
- One landing per build went the other way, toward 40 deg, where the bad geometry does not occur. The two are alike: 7.6 s each, 7.3 and 6.4 m off. The change did no harm there.
- Both northwest landings with the change pass every landing check. The west ones still fail our centreline limits by up to 1.4 m at touchdown and 5.9 m at the stop: the steady offset in [autoland.md](../autoland.md), E9 and E10.
- The merge commit on the pull request's branch has exactly the source that was flown. These builds do not count for a test case (D-056).
- Configurations: `2027-01-01-skystarsf722hdpro.txt` and `-2.txt` (without, 60 and 30 deg), `-3.txt` and `-4.txt` (with). Logs: `runs/blackbox/20270101-06*.bbl` and `-07*.bbl` (not in git).

## Flown after INAV's review, with the limit at 90 deg and tracking off, 1 Jan 2027

b14ckyy's review of #12416 asked for a limit of 90 deg instead of 60 and for a flight with `nav_fw_wp_tracking_accuracy = 0`, INAV's default; ours was 1. Build `6a747f4a3` ([patch](repro/pr005-fix-review.patch)) against `ce266fa77`, same suites and wind as above. Variant `track-accuracy-off`.

| Build | Accuracy | From | Run | FINAL became the target at | Course off the base leg | FINAL stayed the target for | Touchdown off the centreline |
| --- | --- | --- | --- | --- | --- | --- | --- |
| with | 0 | west | `takeoff-20270101-164915` | 239 m | 129 deg | 9.5 s | 78.3 m, toward 40 |
| with | 0 | west | `takeoff-20270101-165336` | 239 m | 129 deg | 9.6 s | 79.6 m, toward 40 |
| with | 0 | west | `takeoff-20270101-165848` | 150 m | 156 deg | 18.6 s | 39.1 m |
| with | 0 | west | `takeoff-20270101-170258` | 157 m | 154 deg | 18.5 s | 40.2 m |
| with | 0 | northwest | `takeoff-20270101-170828` | 125 m | 164 deg | 19.9 s | 37.8 m |
| with | 0 | northwest | `takeoff-20270101-171258` | 125 m | 164 deg | 19.8 s | 35.2 m |
| with | 1 | west | `takeoff-20270101-171916` | 296 m | 109 deg | 7.7 s | 7.3 m, toward 40 |
| with | 1 | west | `takeoff-20270101-172328` | 177 m | 172 deg | 18.8 s | 5.4 m |
| with | 1, 30 deg | northwest | `takeoff-20270101-173011` | 110 m | 157 deg | 18.7 s | 0.5 m |
| with | 1, 30 deg | northwest | `takeoff-20270101-173458` | 110 m | 157 deg | 18.8 s | 0.3 m |
| without | 0 | west | `takeoff-20270101-174315` | 239 m | 129 deg | 9.5 s | 79.4 m, toward 40 |
| without | 0 | west | `takeoff-20270101-174735` | 239 m | 129 deg | 9.5 s | 78.4 m, toward 40 |
| without | 0 | northwest | `takeoff-20270101-175249` | 126 m | 163 deg | **0.017 s** | **219.7 m** |
| without | 0 | northwest | `takeoff-20270101-175701` | 125 m | 164 deg | **0.034 s** | **218.4 m** |

- **The defect also shows with tracking off, and the miss is larger.** In the bad geometry the base leg was lost in 2 of 2 landings without the change and flown in 4 of 4 with it. With tracking on it was flown in 3 of 3.
- **With tracking off every landing is 35 to 80 m beside the centreline**, also where the defect does not occur, and equally on both builds. That is a separate matter, not looked into. At 32 m/s with a 600 m approach only.
- The two flights from the west without the change landed toward 40 deg, so that case with tracking off has no comparison.
- It is an edge case: a simple geometry simulation with INAV's default pattern (loiter radius 75 m, approach 350 m, calm air) has no cases up to 26 m/s (94 km/h) and the first at 28 m/s (101 km/h). Our statement in the pull request that it happens at default settings was wrong.
- These builds do not count for a test case (D-056). Configurations: `2027-01-01-skystarsf722hdpro-6.txt` to `-9.txt`. Logs: `runs/blackbox/20270101-165337.bbl` to `-175702.bbl` (not in git).

## Limits

- The replay takes the turn angle at FINAL from the aircraft's position (about 125 deg), INAV from the leg (90 deg). At 32 m/s both hit the lead limit, so its results stand.

- INAV does not report its landing step; the skip is inferred, not seen.
- The replay uses true position. In TC-206 (`takeoff-20261223-175444`) INAV flew on its own estimate, which may differ.
- It uses today's landing settings for every flight; some 17 Dec landings were flown with others.
- The 19.5 m of `takeoff-20261223-164129` is not explained by this.
- One flight without a fault shows it so far.

## Possible workarounds

By the rule under "What happens", FINAL cannot be skipped if the lead distance is under half the distance from TURN to FINAL (150 m here).

| Change | Effect | Cost |
| --- | --- | --- |
| `nav_fw_wp_turn_max_lead_time` 4000 (**flown, failed**) | Lead at most 128 m at 32 m/s | Later turns in missions as well; INAV's help warns of overshoot |
| Longer `nav_fw_land_approach_length` or larger `nav_fw_loiter_radius` | TURN farther from FINAL (over 400 m needed) | Larger pattern over terrain not checked; the landing tuning starts over |

## Next

- Done, 30 Dec 2026: the owner opened [#12416](https://github.com/iNavFlight/inav/pull/12416) with the text in [PR-005-inav-pr-draft.md](PR-005-inav-pr-draft.md). Reviewed with [PR-005-walkthrough.md](PR-005-walkthrough.md) on 30 Dec 2026; submitted without a right-hand landing that reaches the bad geometry, and the text says so.
- Done: `autoland-ge99` is back at 60 (D-057). To reproduce the flights at 30, add the variant `track-angle-30`.
- Keep our other tests on rc2 at 6000 until INAV's next release candidate.
- If wanted before posting: an unpatched right-hand landing that misses, then the same with the fix.
