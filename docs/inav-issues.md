# Open INAV issues this rig can test

INAV's open issues and pull requests that fit the rig, each with a suite. Picked on 30 Dec 2026 from 326 open issues and 205 open pull requests, by title, then by reading about 20 of them. Rules: D-064.

| INAV | What it says | Suite | Test cases | How the defect shows | Extra FC variant | Flown |
| --- | --- | --- | --- | --- | --- | --- |
| [#12410](https://github.com/iNavFlight/inav/issues/12410) | The FC freezes in flight: GPS lost in a mission while the sticks move | `inav-12410` | TC-207, against TC-201 | INVALID, "bridge aborted" because the FC stopped replying; USB must be replugged | none | 30 Dec 2026: [**reproduced**](inav-issues/12410.md), [comment posted](https://github.com/iNavFlight/inav/issues/12410#issuecomment-8239361682); 31 Dec: no freeze in five flights with [#12428](https://github.com/iNavFlight/inav/pull/12428) |
| [#12341](https://github.com/iNavFlight/inav/issues/12341), fix in [#12343](https://github.com/iNavFlight/inav/pull/12343) | A camera command after a waypoint makes the aircraft overshoot that corner | `inav-12341` | TC-006, against TC-001 | FAIL on the overshoot past waypoint 3 | none | 30 Dec 2026: [**reproduced**](inav-issues/12341.md); the fix works |
| [#12317](https://github.com/iNavFlight/inav/pull/12317), a fix | A simulator that connects right after boot leaves the FC calibrating forever | `inav-12317` | TC-007 | INVALID, with CAL among the arming blockers | none | 30 Dec 2026: [**reproduced**](inav-issues/12317.md), [comment posted](https://github.com/iNavFlight/inav/pull/12317#issuecomment-8256390348). 31 Dec: **its build fixes it**, 3 of 3 |
| [#12329](https://github.com/iNavFlight/inav/pull/12329), a fix | Losing the radio link while soaring with the motor stopped disarms in flight | `inav-12329` | TC-113 | FAIL on failsafe, RTH and landing | `soaring-motor-stop` | 30 Dec 2026: [**reproduced** on rc2](inav-issues/12329.md); the fix, merged the same day, works; [comment posted](https://github.com/iNavFlight/inav/pull/12329#issuecomment-8256337638) |
| [#11117](https://github.com/iNavFlight/inav/issues/11117) | A value in `nav_rth_home_altitude` keeps autoland from landing | `inav-11117` | TC-008 | FAIL on "landed and disarmed by INAV" | `rth-home-altitude` | 30 Dec 2026: [not reproduced](inav-issues/11117.md), [comment posted](https://github.com/iNavFlight/inav/issues/11117#issuecomment-8256221097) |
| [#12265](https://github.com/iNavFlight/inav/issues/12265), fix in [#12289](https://github.com/iNavFlight/inav/pull/12289) | AUTO TUNE: pitch learns almost nothing while roll is tuning | `inav-12265` | TC-114 | Fewer pitch updates in the blackbox log when both sticks move. The verdict alone cannot show it: gains end at INAV's maximum | `autotune-switch` | 30 Dec 2026: [**confirmed**, milder than described](inav-issues/12265.md); the fix works, [comment posted](https://github.com/iNavFlight/inav/pull/12289#issuecomment-8256527512) |
| [#12427](https://github.com/iNavFlight/inav/issues/12427) | AUTO TUNE updates its gains in bursts: `& 25` where `% 25` was probably meant | `inav-12265` | TC-114 | Four gain updates 40 ms apart, then a gap of 520 ms, in the blackbox log | `autotune-switch` | 31 Dec 2026: [**confirmed**](inav-issues/12427.md); with `% 25` the bursts are gone; [comment posted](https://github.com/iNavFlight/inav/issues/12427#issuecomment-8262609079) |
| [#12432](https://github.com/iNavFlight/inav/pull/12432), a fix | In NAV ALTHOLD a plane ignores its geofence and flies on | `inav-12432` | TC-115 | FAIL in both ALTHOLD entries, PASS in NAV CRUISE | `geozone-circle`, and a build with geozones (D-066) | 31 Dec 2026: [**reproduced**, 4 of 4](inav-issues/12432.md); with the pull request's change 4 of 4 turn back |
| [#12394](https://github.com/iNavFlight/inav/pull/12394), a fix, needs [#12391](https://github.com/iNavFlight/inav/pull/12391) | While a geofence action waits in NAV ALTHOLD, the mode switches do nothing, NAV RTH included | `inav-12394` | TC-116 | FAIL with ANGLE on, PASS with ANGLE off | `geozone-circle`, and a build with geozones (D-066) | 31 Dec 2026: [**reproduced**, 4 of 4](inav-issues/12394.md); with both changes the switch works 4 of 4 times |
| [#12391](https://github.com/iNavFlight/inav/pull/12391), a fix | With ANGLE on, less than 10 m above its geofence's ceiling, a plane is sent down toward 0 m | `inav-12391` | TC-117 | FAIL with ANGLE on, PASS in NAV CRUISE alone | `geozone-ceiling`, and a build with geozones (D-066) | Not answered yet. First try on 31 Dec 2026: 6 runs INVALID, the aircraft never got above the ceiling (the program climbed in NAV ALTHOLD, which INAV stops 10 m below it; it now climbs in ACRO) |
| [#11751](https://github.com/iNavFlight/inav/issues/11751) | Autoland touches down about 50 m past the landing point, without an airspeed sensor | `inav-11751` | TC-003 | A longer `touchdown past aim point` than with a sensor | `pitot-none` | 30 Dec 2026: [long touchdowns seen](inav-issues/11751.md), sensor makes no difference; the longest come from a skipped base leg; none with #12416 (31 Dec, 4 flights) |
| [#10275](https://github.com/iNavFlight/inav/issues/10275) | On a mission with laps, a jump sometimes leads to the waypoint after its target | `inav-10275` | TC-009 | FAIL on the order of waypoints or on how near each was passed. It comes and goes: 5 jumps per flight | none | 30 Dec 2026: [not reproduced](inav-issues/10275.md), 15 jumps |
| [#10588](https://github.com/iNavFlight/inav/issues/10588) | GPS that comes and goes makes the aircraft pitch up and down on the way home | `inav-10588` | TC-208, against TC-205 | FAIL on bank, altitude or the way home, or many more pitch swings than with one long loss | none | 30 Dec 2026: [not reproduced](inav-issues/10588.md) |

All suites need the test setup (baseline, `autoland-ge99`, `gps-fix-estimation`, ESP32-S3 receiver) plus the variant named above. Each suite file says what it compares and how long it takes.

## What a result means

- A suite runs on stock INAV 10.0.0-rc2 first. That shows whether the issue is real on a flight controller in our setup.
- If a fix exists, the same suite is flown on a build with it. Those flights never count as results for a test case (D-056).
- "Not reproduced" is a result too: it says under which conditions the issue did not show.
- Every suite that has flown gets a findings page, `docs/inav-issues/<number>.md`, from the [template](inav-issues/TEMPLATE.md): all runs, the cause, the limits and a draft comment for INAV. That includes issues we could not reproduce.
- Nothing is posted to INAV without the owner's go-ahead (D-055).
- A confirmed issue gets a problem report in [problem-reports/](problem-reports/), with the INAV number in its title.

## Looked at and left out

| What | Why |
| --- | --- |
| Multirotors, GPS modules, motor telemetry | The rig has one fixed wing, simulated GPS and no motor |
| Crash reports from a single flight | Nothing to repeat |
| [#12323](https://github.com/iNavFlight/inav/pull/12323) and [#12324](https://github.com/iNavFlight/inav/pull/12324) (drafts) | They speed up the simulator link. Not a defect, but they may lift our limit of about 100 commands per second: look again when they are ready |
| [#12054](https://github.com/iNavFlight/inav/pull/12054), [#11644](https://github.com/iNavFlight/inav/issues/11644) | Flight detection without GPS, close to PR-007: look again after PR-007 is posted |
| [#12333](https://github.com/iNavFlight/inav/pull/12333), a fix | Nose stays off level in ANGLE after a throttle change: testable, but needs a new flight program and a build with the fix |
