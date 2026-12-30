# PR-004 walkthrough, for the owner's review

Written 26 Dec 2026. Private: nothing here has been posted to INAV, and no pull request is to be opened.

The aim is that you can explain the bug and the fix without help. It has three parts: what goes wrong, the patch line by line, and questions a developer might ask. The one open decision, a waypoint sent twice, was made on 28 Dec 2026: [part 4](#4-decided-a-waypoint-sent-twice).

Evidence and test results are in [the report](PR-004-mission-uploads-wipe-autoland.md). The change itself is [`repro/pr004-fix.patch`](repro/pr004-fix.patch), the same as commits `ffb2d2c54` and `f2138323b` on the local branch `fix-mission-approach-wipe`.

## 1. What goes wrong

### The list of approaches

An *approach record* tells INAV how to land somewhere: heading, height, left or right pattern. INAV keeps 17 of them in one list:

| Records | Belong to       |
| ------- | --------------- |
| 0 to 7  | The 8 safehomes |
| 8 to 16 | Missions 1 to 9 |

A new mission may land somewhere else, so INAV clears that mission's old record during the upload. That idea is right. The mistake is in how it works out *which* record.

### One upload, followed through

A mission arrives as one `MSP_SET_WP` message per waypoint. The last waypoint carries a "last" flag. INAV counts missions in a variable called `mmIdx`, and clears record `8 + mmIdx` after **every** waypoint.

Here is a two-waypoint mission, uploaded twice after a reboot:

| Message                     | Old code: `mmIdx` becomes | Old code clears | Should clear |
| --------------------------- | ------------------------- | --------------- | ------------ |
| Upload 1, waypoint 1        | 0                         | 8               | 8            |
| Upload 1, waypoint 2 (last) | 1                         | **9**           | 8            |
| Upload 2, waypoint 1        | 1                         | **9**           | 8            |
| Upload 2, waypoint 2 (last) | 2                         | **10**          | 8            |

By the ninth upload `mmIdx` is 9, and 8 + 9 = 17. The list ends at 16.

### Why the ninth upload clears everything

This is the function that clears a record (`navigation.c`):

```c
void resetFwAutolandApproach(int8_t idx)
{
    if (idx >= 0 && idx < MAX_FW_LAND_APPOACH_SETTINGS) {
        memset(...);   // clear this one record
    } else {
        memset(...);   // clear ALL records
    }
}
```

Clearing everything is deliberate: the CLI's `fwapproach reset` calls it with -1. But 17 is outside the list too, so it is also taken as "clear all", safehomes included.

### What the pilot sees

Return to home no longer flies the configured approach. It circles down over the safehome instead. In the flight where we found this, the aircraft touched down at 29.4 m/s, 85 m off the centreline.

The records are lost in the FC's working memory. A reboot brings them back, unless something saves the settings first.

## 2. The patch, line by line

### The old lines, in `fc_msp.c`

```c
if (msp_wp_no == 0) {
    mmIdx = 0;
} else if (msp_wp.flag == NAV_WP_FLAG_LAST) {
    mmIdx++;
}
resetFwAutolandApproach(fwAppraochStartIdx + mmIdx);
```

There are four mistakes:

1. **Wrong start.** The count goes back to 0 on waypoint 0. Missions start at waypoint 1; waypoint 0 means "home".
2. **Wrong order.** The count goes up before the record is cleared, so the last waypoint clears the next mission's record.
3. **No limit.** Nothing stops the number at the end of the list.
4. **Not only missions.** The last line also runs for waypoints 0 (home) and 255 (fly here now).

### The new lines, in `fc_msp.c`

```c
uint8_t approachIdx;
if (navMissionUploadApproachIndex(msp_wp_no, msp_wp.flag == NAV_WP_FLAG_LAST, NAV_MAX_WAYPOINTS,
        fwAppraochStartIdx, MAX_FW_LAND_APPOACH_SETTINGS, &mmIdx, &lastWpNo, &approachIdx)) {
    resetFwAutolandApproach(approachIdx);
}
```

In words: ask the new function which record belongs to this waypoint. If there is one, clear it. If not, clear nothing.

The misspellings `Appraoch` and `APPOACH` are INAV's own names. We leave them alone to keep the change small.

### The new function, in `navigation_waypoint_logic.h`

**Ignore anything that is not a mission waypoint** (mistake 4):

```c
if (waypointNumber < 1 || waypointNumber > maximumWaypointCount) {
    return false;
}
```

**Waypoint 1 is the start of a new upload** (mistake 1), and **a waypoint we already had is ignored** (part 4):

```c
if (waypointNumber == 1) {
    *missionIndex = 0;
} else if (waypointNumber <= *lastWaypointNumber) {
    return false;
}
*lastWaypointNumber = waypointNumber;
```

**Stop at the end of the list** (mistake 3). A tenth mission has no record, so nothing is cleared:

```c
if (firstMissionApproachIndex + *missionIndex >= approachCount) {
    return false;
}
```

**Choose the record first, then count** (mistake 2):

```c
*approachIndex = firstMissionApproachIndex + *missionIndex;
if (isLastOfMission) {
    (*missionIndex)++;
}
return true;
```

`*missionIndex` is the same `mmIdx` as before, and `*lastWaypointNumber` is new. The caller keeps both, because they have to survive from one message to the next.

### The four unit tests

| Test                                              | Shows                                                                                    |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `RepeatedUploadsKeepUsingTheFirstMissionApproach` | 300 uploads in a row all use record 8                                                    |
| `MultiMissionUploadUsesOneApproachPerMission`     | Nine missions in one upload use 8 to 16, and a tenth uses none                           |
| `SpecialWaypointsHaveNoApproach`                  | Waypoints 0 and 255 clear nothing and do not disturb the count                           |
| `WaypointSentAgainDoesNotCountTheMissionTwice`    | A repeated last waypoint clears nothing, and the next mission still gets the next record |

The first three fail with the old logic put back, the fourth with the repeat check taken out.

## 3. Questions a developer might ask

Try to answer each one before reading on.

**Why has nobody noticed?**
INAV Configurator sends all 17 approach records again after every mission upload, which repairs the damage. It shows with tools that send only waypoints, as ours does. We have not checked other ground stations.

**Why not just change `== 0` to `== 1`?**
That cures the ninth-upload wipe for repeated uploads of one mission. The last waypoint would still clear the next mission's record, and nine missions in one upload would still clear everything.

**Why a new function instead of a few changed lines?**
So that it can be unit-tested. `fc_msp.c` is hard to test on a PC, and `navigation_waypoint_logic.h` already holds a small tested function of the same kind.

**Does uploading several missions at once still work?**
Yes. Their waypoints are numbered straight through, so waypoint 1 comes only once, and each "last" flag moves on to the next record. Tested on the FC with three and nine missions.

**What if an upload stops halfway and starts again?**
The new upload begins at waypoint 1, so the count starts again. Checked on the PC with the patched function, not on the FC.

**Does anyone rely on sending waypoint 0 to reset the count?**
It still works for them: waypoint 1 follows and resets it anyway. Tested on the FC, round 3 of the script.

**Does it change MAVLink uploads?**
No. They do not go through these lines, and they clear no approach records, before or after the patch. From reading the source.

**What if waypoints are sent while a mission is being flown?**
INAV refuses the waypoints but still clears the approach record. That was so before, and the patch does not change it. From reading the source, not tested.

**How was it tested?**

- On one FC (SKYSTARSF722HDPRO): 34 uploads, each clearing exactly the right records. That was before the check for repeated waypoints was added, which has run on the PC only.
- One simulator flight, mission and autoland.
- INAV's unit tests, except five DroneCAN programs that do not compile with our Windows compiler.

**What was not tested?**
Real aircraft and other boards. Also, our "before" results come from 10.0.0-rc2, not from an unpatched build of the branch we patched. The lines are the same in both.

## 4. Decided: a waypoint sent twice

I found this while writing the walkthrough. You chose to fix it (option A below), and the patch now does.

If a tool gets no reply to a waypoint, it may send it again. For most waypoints that is harmless. For the **last** waypoint of a mission it is not, because the count goes up twice:

| Message                       | Old code clears | First patch cleared | Patch now clears |
| ----------------------------- | --------------- | ------------------- | ---------------- |
| Waypoint 1                    | 8               | 8                   | 8                |
| Waypoint 2 (last)             | 9               | 8                   | 8                |
| Waypoint 2 (last), sent again | 10              | **9**               | nothing more     |

So with the first patch mission 2's approach was lost, although only mission 1 was uploaded. In an upload of several missions, every record after the repeat was off by one.

I ran these messages through all three versions on the PC, and the current patch on the FC as well (28 Dec 2026, rounds 6 and 7 of the script: right in all six uploads). I do not know which tools send waypoints again.

| Option                                   | For                                     | Against                                                     |
| ---------------------------------------- | --------------------------------------- | ----------------------------------------------------------- |
| **A. Fix it too** (my recommendation)    | The patch then does what its title says | A few more lines, one more unit test, and the FC test again |
| **B. Leave it, and say so in the draft** | The patch stays as tested               | A known gap, which a developer may ask us to close          |

The function remembers the number of the last waypoint it handled and skips any that is not higher. `setWaypoint()` ignores such a repeat as well, so the count now agrees with the mission INAV stores.

## 5. Review checklist

- [x] I can explain why the first upload clears two records.
- [x] I can explain why the ninth clears all 17.
- [x] I can say what each check in the new function is for.
- [x] I agree with what the report says was and was not tested.
- [x] I can explain why a waypoint sent twice no longer matters.
- [x] I have read [the draft text](PR-004-inav-pr-draft.md), including its last line about the AI assistant.
