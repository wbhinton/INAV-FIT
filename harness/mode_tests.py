"""Arming and flight-mode tests through the ESP32-S3 (catalog groups B and C).

Two scripts of timed steps, each holding one transmitter state and checking
what the FC reports (``MSP2_INAV_STATUS``: armed, arming blockers, active
modes):

* :func:`ground_steps`, run on the runway before arming (``--ground-checks``,
  TC-107): arming refused with the throttle high, with the ARM switch already
  on, with a nav mode on, with the FAILSAFE switch on and with no RC link, then
  a normal arm and disarm (RX-B1 to RX-B5).
* :func:`flight_steps`, run after T0 (``--program modes``, TC-108): every nav
  mode in and out, ACRO and MANUAL, mode priority, the FAILSAFE switch, switch
  chatter, and the ARM switch dropped in flight (RX-C1 to RX-C3, RX-C5, RX-B7).

INAV 10 rules the steps rely on (``fc/fc_core.c``, ``fc/rc_controls.c``,
``navigation/navigation.c``):

* throttle not low sets the THR blocker; ARMSW is set while the ARM switch is
  on and anything blocks arming, and clears only when the switch goes off;
* any nav switch but ALTHOLD (fixed wing) on while disarmed sets the NAV
  blocker; the FAILSAFE switch sets BOXFS; no RC data sets RX;
* the ARM switch disarms after ``switch_disarm_delay`` (250 ms) with
  ``disarm_always`` on, never in failsafe; within 5 s of a switch disarm an
  aircraft that is still flying may re-arm at once (emergency in-flight
  rearm);
* ten ARM switch flips within 10 s force an emergency arm, so no step
  toggles ARM more than once.

* :func:`arm_cycles` (``--ground-checks --arm-cycles N``, TC-118): the ARM switch on and off
  again N times with nothing blocking, every attempt judged (INAV issue 12262).

Each step ends with a verdict; ``judged`` False marks steps whose INAV
behaviour is recorded rather than known (mode priority with MANUAL, for
example). Pure logic like the run sequence; the results go into the run's
``summary.json`` and ``harness.mode_grade`` grades them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from harness.link_loss import FAILSAFE_BOX
from harness.rc_map import HIGH, MID, FlightMode, NavMode, RcCommand
from harness.runway import ARMING_BLOCKERS, Observation, arming_blockers

__all__ = [
    "MANUAL_BOX",
    "ModeScript",
    "Step",
    "StepResult",
    "arm_cycles",
    "flight_steps",
    "ground_steps",
]

ANGLE_BOX, MANUAL_BOX = 1, 12  # permanent box IDs (fc_msp_box.c)
BLOCKER_BIT = {name: bit for bit, name in ARMING_BLOCKERS.items()}

Condition = Callable[[Observation], bool]


def has(*boxes: int) -> Condition:
    return lambda o: o.active_modes is not None and all(b in o.active_modes for b in boxes)


def lacks(*boxes: int) -> Condition:
    return lambda o: o.active_modes is not None and not any(b in o.active_modes for b in boxes)


def armed(state: bool) -> Condition:
    return lambda o: o.armed is state


def blocked(*names: str) -> Condition:
    return lambda o: (
        o.arming_flags is not None and all(n in arming_blockers(o.arming_flags) for n in names)
    )


def not_blocked(*names: str) -> Condition:
    return lambda o: (
        o.arming_flags is not None and not any(n in arming_blockers(o.arming_flags) for n in names)
    )


def both(*conds: Condition) -> Condition:
    return lambda o: all(c(o) for c in conds)


@dataclass(frozen=True)
class Step:
    """Hold ``command(t)`` for ``hold_s``; ``expect`` must come true within
    ``within_s`` (and stay so if ``always``). It counts only from ``from_s`` into
    the step, and only once ``first``, if set, has been seen."""

    name: str
    catalog: str
    hold_s: float
    command: Callable[[float], RcCommand]
    expect: Condition
    within_s: float = 1.5
    always: bool = False  # the expectation must hold from ``from_s`` to the end of the step
    from_s: float = 0.0
    first: Condition | None = None
    link_on: bool = True
    judged: bool = True


@dataclass
class StepResult:
    name: str
    catalog: str
    passed: bool
    seconds: float  # when the expectation first held (inf: never), or the step length
    judged: bool
    note: str = ""


def _fixed(cmd: RcCommand) -> Callable[[float], RcCommand]:
    return lambda _t: cmd


SAFE = RcCommand()


def ground_steps() -> list[Step]:
    """RX-B1 to RX-B5 on the runway, disarmed, in ANGLE, throttle low between steps."""
    thr = RcCommand(throttle=HIGH)
    return [
        Step("throttle high sets THR", "RX-B2", 1.5, _fixed(thr), blocked("THR")),
        Step(
            "arming refused with the throttle high",
            "RX-B2",
            1.5,
            _fixed(RcCommand(throttle=HIGH, arm=True)),
            both(armed(False), blocked("ARMSW")),
            always=False,
        ),
        Step(
            "ARM held on: still refused with the throttle back low",
            "RX-B3",
            2.0,
            _fixed(RcCommand(arm=True)),
            both(armed(False), blocked("ARMSW"), not_blocked("THR")),
            within_s=1.0,
        ),
        Step("ARM off clears ARMSW", "RX-B3", 1.5, _fixed(SAFE), not_blocked("ARMSW", "THR")),
        Step(
            "nav switch on sets NAV",
            "RX-B5",
            1.5,
            _fixed(RcCommand(nav=NavMode.CRUISE)),
            blocked("NAV"),
        ),
        Step(
            "arming refused with NAV CRUISE on",
            "RX-B5",
            1.5,
            _fixed(RcCommand(nav=NavMode.CRUISE, arm=True)),
            armed(False),
            always=True,
        ),
        Step("nav switch off clears NAV", "RX-B5", 1.5, _fixed(SAFE), not_blocked("NAV", "ARMSW")),
        Step(
            "FAILSAFE switch sets BOXFS",
            "RX-C2",
            1.5,
            _fixed(RcCommand(failsafe=True)),
            blocked("BOXFS"),
        ),
        Step("FAILSAFE switch off clears BOXFS", "RX-C2", 1.5, _fixed(SAFE), not_blocked("BOXFS")),
        Step("no RC link sets RX", "RX-B4", 2.0, _fixed(SAFE), blocked("RX"), link_on=False),
        Step(
            "arming refused with no RC link",
            "RX-B4",
            1.5,
            _fixed(RcCommand(arm=True)),
            armed(False),
            always=True,
            link_on=False,
        ),
        Step(
            "link back, ARM off: RX clears",
            "RX-B4",
            3.0,
            _fixed(SAFE),
            not_blocked("RX", "ARMSW"),
            within_s=2.5,
        ),
        Step(
            "normal arm on the runway",
            "RX-B1",
            1.5,
            _fixed(RcCommand(arm=True)),
            armed(True),
            within_s=1.0,
        ),
        Step("normal disarm", "RX-B1", 1.5, _fixed(SAFE), armed(False), within_s=1.0),
    ]


def arm_cycles(attempts: int) -> list[Step]:
    """Arm and disarm again and again on the runway; INAV must arm at the first flip each time.

    6 s off: past the 5 s in which INAV may re-arm in flight without its checks, and far
    from the ten flips that force an emergency arm."""
    steps: list[Step] = []
    for i in range(1, attempts + 1):
        steps += [
            Step(f"attempt {i}: arms", "RX-B1", 2.0, _fixed(RcCommand(arm=True)), armed(True),
                 within_s=1.0),
            Step(f"attempt {i}: disarms, ready again", "RX-B1", 6.0, _fixed(SAFE),
                 both(armed(False), lambda o: o.arming_flags is not None
                      and not arming_blockers(o.arming_flags)), within_s=5.0),
        ]  # fmt: skip
    return steps


def _nav(nav: NavMode | None, **kw: object) -> RcCommand:
    return RcCommand(arm=True, throttle=MID, nav=nav, **kw)  # type: ignore[arg-type]


def _chatter(period_s: float, length_s: float) -> Callable[[float], RcCommand]:
    """NAV CRUISE switch alone flipped every ``period_s``, ending on; off is ANGLE.

    Never flip NAV POSHOLD like this: turning it on five times in a few seconds is
    INAV's manual emergency landing (``checkManualEmergencyLandingControl``)."""

    def cmd(t: float) -> RcCommand:
        if t >= length_s:
            return _nav(NavMode.CRUISE)
        return _nav(NavMode.CRUISE if int(t / period_s) % 2 == 0 else None)

    return cmd


def _arm_drop(drop_s: float) -> Callable[[float], RcCommand]:
    """ARM off for ``drop_s`` from 1 s into the step, then back on, in ANGLE."""

    def cmd(t: float) -> RcCommand:
        off = 1.0 <= t < 1.0 + drop_s
        return RcCommand(arm=not off, throttle=MID)

    return cmd


def _fs_switch(on_s: float) -> Callable[[float], RcCommand]:
    """FAILSAFE switch on for ``on_s``, then off with the roll stick nudged
    (a failsafe RTH clears only once the sticks move, ``failsafe_stick_threshold``)."""

    def cmd(t: float) -> RcCommand:
        if t < on_s:
            return _nav(NavMode.POSHOLD, failsafe=True)
        return _nav(NavMode.POSHOLD, roll=MID + 150.0)

    return cmd


def flight_steps() -> list[Step]:
    """RX-C1 to RX-C3, RX-C5 and RX-B7 after T0, starting from NAV POSHOLD."""
    rth, wp = NavMode.RTH.value, NavMode.WP.value
    ph, cr, ah = NavMode.POSHOLD.value, NavMode.CRUISE.value, NavMode.ALTHOLD.value
    return [
        Step("NAV CRUISE in", "RX-C1", 8.0, _fixed(_nav(NavMode.CRUISE)), has(cr)),
        Step(
            "NAV ALTHOLD in", "RX-C1", 8.0, _fixed(_nav(NavMode.ALTHOLD)), both(has(ah), lacks(cr))
        ),
        Step("NAV POSHOLD in", "RX-C1", 8.0, _fixed(_nav(NavMode.POSHOLD)), has(ph)),
        Step("NAV RTH in", "RX-C1", 6.0, _fixed(_nav(NavMode.RTH)), has(rth)),
        Step(
            "back to NAV POSHOLD",
            "RX-C1",
            6.0,
            _fixed(_nav(NavMode.POSHOLD)),
            both(has(ph), lacks(rth)),
        ),
        Step(
            "ANGLE, no nav",
            "RX-C1",
            3.0,
            _fixed(_nav(None)),
            both(has(ANGLE_BOX), lacks(ph, cr, ah, rth)),
        ),
        Step(
            "ACRO",
            "RX-C1",
            2.0,
            _fixed(_nav(None, mode=FlightMode.ACRO)),
            lacks(ANGLE_BOX, MANUAL_BOX),
        ),
        Step("MANUAL", "RX-C1", 2.0, _fixed(_nav(None, mode=FlightMode.MANUAL)), has(MANUAL_BOX)),
        Step(
            "MANUAL with NAV RTH: RTH flies",
            "RX-C3",
            5.0,
            _fixed(_nav(NavMode.RTH, mode=FlightMode.MANUAL)),
            has(rth),
            judged=False,
        ),
        Step("POSHOLD again", "RX-C1", 6.0, _fixed(_nav(NavMode.POSHOLD)), has(ph)),
        Step(
            "RTH over POSHOLD",
            "RX-C3",
            5.0,
            _two(NavMode.RTH, NavMode.POSHOLD),
            both(has(rth), lacks(ph)),
        ),
        Step(
            "POSHOLD over CRUISE",
            "RX-C3",
            5.0,
            _two(NavMode.POSHOLD, NavMode.CRUISE),
            both(has(ph), lacks(cr)),
        ),
        Step(
            "WP without a mission: not flown",
            "RX-C4",
            4.0,
            _fixed(_nav(NavMode.WP)),
            lacks(wp),
            always=True,
            judged=False,
        ),
        Step(
            "POSHOLD before the FAILSAFE switch",
            "RX-C1",
            5.0,
            _fixed(_nav(NavMode.POSHOLD)),
            has(ph),
        ),
        Step("FAILSAFE switch: failsafe and RTH", "RX-C2", 3.0, _fs_switch(3.0), has(FAILSAFE_BOX)),
        Step(
            "FAILSAFE switch off, stick moved: control back",
            "RX-C2",
            5.0,
            _fs_switch(0.0),
            lacks(FAILSAFE_BOX),
            within_s=3.0,
        ),
        Step(
            "switch chatter (CRUISE flipped every 0.1 s for 3 s)",
            "RX-C5",
            8.0,
            _chatter(0.1, 3.0),
            both(has(cr), armed(True)),
            always=True,
            from_s=4.0,  # 1 s after the last flip: a match during the chatter proves nothing
        ),
        Step("POSHOLD before the ARM tests", "RX-C1", 6.0, _fixed(_nav(NavMode.POSHOLD)), has(ph)),
        Step(
            "ARM off for 0.15 s: no disarm", "RX-B7", 3.0, _arm_drop(0.15), armed(True), always=True
        ),
        Step(
            "ARM off for 1 s: disarm, then in-flight rearm",
            "RX-B7",
            5.0,
            _arm_drop(1.0),
            armed(True),
            within_s=5.0,
            first=armed(False),  # still armed from before is not a rearm
            judged=False,
        ),
        Step("POSHOLD to finish", "RX-C1", 8.0, _fixed(_nav(NavMode.POSHOLD)), has(ph)),
    ]


def _two(a: NavMode, b: NavMode) -> Callable[[float], RcCommand]:
    """Two nav switches on at once (RcCommand carries one; the second is set by channel)."""
    return lambda _t: _nav(a, extra_nav=(b,))


@dataclass
class ModeScript:
    """Runs a list of steps; a ``TestProgram`` after T0, or the ground checks."""

    steps: Sequence[Step]
    events: list[tuple[float, str]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    results: list[StepResult] = field(default_factory=list)
    stage: str = ""
    invalid_reason: str = ""
    end_action: str | None = None
    _index: int = 0
    _start_t: float | None = None
    _met_at: float | None = None
    _broken: bool = False
    _first_seen: bool = False
    _saw_disarm: bool = False
    _blockers: dict[str, None] = field(default_factory=dict)  # seen in this step, in order

    @property
    def link_on(self) -> bool:
        step = self._current()
        return step.link_on if step is not None else True

    def _current(self) -> Step | None:
        return self.steps[self._index] if self._index < len(self.steps) else None

    def step(self, obs: Observation, t: float) -> RcCommand | None:
        step = self._current()
        if step is None:
            return None
        if self._start_t is None:
            self._start_t = t
            self._met_at, self._broken, self._saw_disarm = None, False, False
            self._first_seen = False
            self._blockers = {}
            self.stage = step.name
            self.events.append((obs.t_s, f"step {self._index + 1}: {step.name} ({step.catalog})"))
        since = t - self._start_t
        if step.first is None or step.first(obs):
            self._first_seen = True
        ok = self._first_seen and since >= step.from_s and step.expect(obs)
        if not obs.armed:
            self._saw_disarm = True
            self._blockers |= dict.fromkeys(arming_blockers(obs.arming_flags or 0))
        if ok and self._met_at is None and since <= step.within_s:
            self._met_at = since
        if step.always and not ok and since > step.from_s + 0.3:  # allow one status poll to arrive
            self._broken = True
        if since >= step.hold_s:
            self._finish(obs, step, since)
            return self.step(obs, t)
        return step.command(since)

    def _finish(self, obs: Observation, step: Step, since: float) -> None:
        if step.always:
            passed, seconds = not self._broken, since
        else:
            passed = self._met_at is not None
            seconds = self._met_at if self._met_at is not None else float("inf")
        note = "disarmed during the step" if self._saw_disarm and step.catalog == "RX-B7" else ""
        if not passed and self._blockers:
            note = f"{note}, " if note else ""
            note += f"blockers seen: {' '.join(self._blockers)}"
        self.results.append(StepResult(step.name, step.catalog, passed, seconds, step.judged, note))
        self.metrics[f"step{self._index + 1}_passed"] = float(passed)
        self.events.append(
            (obs.t_s, f"  {'PASS' if passed else 'FAIL'}{'' if step.judged else ' (recorded)'}"
                      f" {step.name}: {seconds:.2f} s{f', {note}' if note else ''}")
        )  # fmt: skip
        self._index += 1
        self._start_t = None
        if not obs.armed and step.catalog == "RX-B7" and self._current() is not None:
            self.events.append((obs.t_s, "disarmed in flight and not re-armed: stopping"))
            self._index = len(self.steps)
            self.end_action = "disarm"

    @property
    def done(self) -> bool:
        return self._current() is None
