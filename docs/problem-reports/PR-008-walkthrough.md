# PR-008 walkthrough, for the owner's review

**31 Dec 2026: no review needed, our fix is withdrawn.** [#12428](https://github.com/iNavFlight/inav/pull/12428) fixes the same bug in the same way and passes our flights, so the owner decided not to open our own pull request. Kept for the record.

Written 30 Dec 2026, before anything was posted. The aim is that you can explain the bug and the fix without help. All flights are in [the report](PR-008-gps-failsafe-freezes-fc.md); the text to post is [the draft](PR-008-inav-pr-draft.md).

## 1. What goes wrong

### Two rules that are both sensible

| Rule | Why |
| --- | --- |
| GPS gone for 7 s in a mission: fly home on the estimated position | The estimate gets worse with time |
| Pilot moves the sticks during a failsafe RTH: give control back | The pilot must always be able to take over |

The second rule was made for radio loss. There the RTH starts because there is **no** radio link, so the pilot cannot be moving the sticks at the same moment. The GPS rule came later and can start the RTH with a good link. Then both rules can be true together.

### Why that stops the whole board

The failsafe code is a loop: do one step, and if that changed something, do another.

```
        GPS gone 7 s                 sticks move
 IDLE ----------------> RETURN HOME -------------> RECOVERED
  ^                                                    |
  +----------------------------------------------------+
```

It looks at the sticks only once, before the loop starts. So inside it nothing can ever change: RTH on, RTH off, for ever. INAV runs its jobs one after another, so while this one does not finish, nothing else runs: no stabilisation, no telemetry, no disarming.

## 2. The patch, line by line

All in `src/main/flight/failsafe.c`.

**A name for "the pilot is in control"**, the same test that ends an RTH:

```c
const bool pilotInControl = receivingRxDataAndNotFailsafeMode && sticksAreMoving;
```

**The start of the RTH asks for it.** Before:

```c
if ( !posControl.flags.forcedRTHActivated ) {
```

After:

```c
if (!posControl.flags.forcedRTHActivated && !pilotInControl) {
```

Read it as: *start the RTH, unless one is already running or the pilot has the sticks.*

The rest only passes `pilotInControl` into the function, at its two calls. The function also becomes `static`, because no other file uses it.

### One flight, followed through

| Time after the GPS loss | rc2 | With the patch |
| --- | --- | --- |
| 5 s: roll stick held | Mission goes on | Mission goes on |
| 7 s | RTH on, off, on, off... **the board stops** | The pilot has the sticks: wait |
| 15 s: stick released | - | RTH starts |

### The unit tests

| Test | Without the fix |
| --- | --- |
| Centred sticks: RTH after 7 s | passes |
| **Sticks held at 7 s: no RTH, and it starts on release** | **fails** |
| Pilot takes over during the RTH, next RTH 7 s later | passes |
| **Threshold 0: returns** | **fails** |
| **GPS back while the sticks move: next loss gets the full 7 s** | **fails** |
| Radio lost with the stick off centre: RTH still starts | passes |

Without the fix the loop would hang the test as well. So the test's stand-in for "start the RTH" ends the loop after ten calls.

## 3. The evidence

| Build | Stick | Flights | Result |
| --- | --- | --- | --- |
| rc2 | held | 3 | froze 3 of 3 |
| fix | held | 3 | kept running 3 of 3, every frame answered |
| fix | centred | 1 | RTH at 7.3 s, as before |
| fix | moved during the RTH | 1 | failsafe ended, came back 7 s later |

**Say this part plainly:** the freezes were on rc2 and the fix was flown on the newer branch. We did not fly the newer branch without the fix.

## 4. Questions a developer might ask

**Why not just limit the number of rounds in the loop?**
The board would keep running, but the RTH would still be started and aborted on every pass while the sticks move.

**What if the pilot holds the sticks for a long time?**
Then the mission goes on, on the estimated position, until the sticks are released. The pilot is flying along at that point. This is a choice, and a developer may prefer something else.

**What about the failsafe switch or radio loss?**
Then the pilot does not count as in control, whatever the sticks do. The RTH starts as before.

**What about `failsafe_stick_threshold = 0`?**
See part 5.

**Did the pilot really get control in the last flight?**
The failsafe ended at once. INAV then stayed in an ordinary RTH, because the mission switch was still on and INAV does not resume an interrupted mission. To fly by hand, the pilot also has to leave the mission switch.

**What was not tested?**
A real aircraft, a multirotor, other boards, wind, and the zero threshold in flight.

## 5. For you to decide: the zero threshold

With `failsafe_stick_threshold = 0` INAV counts the sticks as always moving. Today that should freeze the board after 7 s with nobody touching the sticks. With our fix it does not freeze, but there is no RTH on GPS loss either while the radio link is good.

| Option | For | Against |
| --- | --- | --- |
| **A. Submit as it is, and say so** (my recommendation) | Small and easy to check; the draft names the case and offers the alternative | Pilots with 0 lose this RTH, though today they lose the aircraft |
| **B. Keep the RTH for them** | Complete | INAV must remember why the RTH started, and we must decide how such a pilot takes over. A bigger change, new flights |

## 6. Review checklist

- [ ] I can explain the two rules and why they could not collide before GPS estimation existed.
- [ ] I can explain why one endless loop stops the whole board.
- [ ] I can read the changed line aloud and say what it means.
- [ ] I can say which build the freezes were on and which the fix was flown on.
- [ ] I have decided about the zero threshold (part 5).
- [ ] I have read [the draft](PR-008-inav-pr-draft.md) and would sign every sentence.
