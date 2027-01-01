"""Offline tests of the arming checks and the flight-mode program (TC-107, TC-108).

``InavModel`` is a small model of the INAV 10 rules the steps rely on
(``fc_core.c``, ``rc_controls.c``, ``navigation.c``), so the scripts can be run
end to end without a board. It is a test double, not a claim about INAV:
the bench run is what checks the rules.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from harness.link_loss import FAILSAFE_BOX
from harness.mode_grade import grade
from harness.mode_tests import (
    BLOCKER_BIT,
    MANUAL_BOX,
    ModeScript,
    arm_cycles,
    flight_steps,
    ground_steps,
)
from harness.rc_map import FlightMode, NavMode, RcCommand
from harness.runway import (
    ARMING_BLOCKERS,
    Observation,
    Phase,
    RunwayConfig,
    RunwaySequence,
    Verdict,
)

BIT = {name: bit for bit, name in ARMING_BLOCKERS.items()}
NAV_PRIORITY = (NavMode.RTH, NavMode.WP, NavMode.POSHOLD, NavMode.CRUISE, NavMode.ALTHOLD)


@dataclass
class InavModel:
    """Arming blockers, arming, switch disarm and mode selection, much simplified."""

    flying: bool = False
    armed: bool = False
    failsafe: bool = False
    has_mission: bool = False
    rearm_works: bool = True
    _arm_off_since: float | None = None
    _disarmed_at: float | None = None
    _fs_clear_pending: bool = False

    def update(self, cmd: RcCommand, link: bool, t: float) -> Observation:
        navs = {n for n in (cmd.nav, *cmd.extra_nav) if n is not None}
        flags = 0
        if not cmd.throttle <= 1100:
            flags |= 1 << BIT["THR"]
        if navs - {NavMode.ALTHOLD} and not self.armed:
            flags |= 1 << BIT["NAV"]
        if cmd.failsafe:
            flags |= 1 << BIT["BOXFS"]
        if not link:
            flags |= 1 << BIT["RX"]
        if cmd.arm and (flags or self._armsw) and not self.armed:
            self._armsw = True
            flags |= 1 << BIT["ARMSW"]
        elif not cmd.arm:
            self._armsw = False
        # failsafe from the switch or the link; clears once the stick moves
        if self.armed and (cmd.failsafe or not link):
            self.failsafe, self._fs_clear_pending = True, True
        elif self.failsafe and abs(cmd.roll - 1500) > 50:
            self.failsafe = False
        # arm and disarm
        if cmd.arm and not self.armed:
            # emergency in-flight rearm (switch disarm < 5 s ago) skips the blockers
            rearm = self._disarmed_at is not None and t - self._disarmed_at < 5.0
            if (not self.flying and not flags) or (self.flying and rearm and self.rearm_works):
                self.armed = True
        if not cmd.arm and self.armed and link and not self.failsafe:
            self._arm_off_since = t if self._arm_off_since is None else self._arm_off_since
            if t - self._arm_off_since > 0.25:
                self.armed, self._disarmed_at = False, t
        else:
            self._arm_off_since = None
        modes = {0} if self.armed else set()
        if self.failsafe:
            modes |= {FAILSAFE_BOX, NavMode.RTH.value}
        else:
            for n in NAV_PRIORITY:
                if n in navs and (n is not NavMode.WP or self.has_mission):
                    modes.add(n.value)
                    break
            if not modes - {0}:
                modes.add({FlightMode.ANGLE: 1, FlightMode.MANUAL: MANUAL_BOX}.get(cmd.mode, 99))
        return Observation(
            t_s=t, lat_deg=34.91, lon_deg=-83.46, agl_m=60.0 if self.flying else 0.0,
            tas_ms=30.0 if self.flying else 0.0, groundspeed_ms=30.0 if self.flying else 0.0,
            heading_deg=40.0, roll_deg=0.0, pitch_deg=0.0, armed=self.armed, yoke_roll=0.0,
            yoke_pitch=0.0, yoke_yaw=0.0, arming_flags=flags, active_modes=frozenset(modes),
            hitl=True,
        )  # fmt: skip

    _armsw: bool = False


def run(script: ModeScript, model: InavModel, seconds: float = 400.0) -> None:
    cmd, t = RcCommand(arm=model.armed, throttle=1500 if model.flying else 1000), 0.0
    while t < seconds and not script.done:
        o = model.update(cmd, script.link_on, t)
        cmd = script.step(o, t) or cmd
        t = round(t + 0.02, 2)


def test_ground_checks_pass_against_the_inav_rules() -> None:
    script = ModeScript(ground_steps())
    run(script, InavModel())
    failed = [r.name for r in script.results if not r.passed]
    assert failed == [] and len(script.results) == len(ground_steps())
    g = grade([vars(r) for r in script.results], len(ground_steps()))
    assert g.passed


def test_ground_checks_catch_an_fc_that_arms_with_the_throttle_high() -> None:
    class Careless(InavModel):
        def update(self, cmd: RcCommand, link: bool, t: float) -> Observation:
            o = super().update(cmd, link, t)
            if cmd.arm and cmd.throttle > 1100:
                self.armed = True
                return Observation(**{**{f: getattr(o, f) for f in o.__dataclass_fields__},
                                      "armed": True})  # fmt: skip
            return o

    script = ModeScript(ground_steps())
    run(script, Careless())
    assert "arming refused with the throttle high" in [r.name for r in script.results
                                                       if not r.passed]  # fmt: skip


def test_flight_steps_pass_against_the_inav_rules() -> None:
    script = ModeScript(flight_steps())
    run(script, InavModel(flying=True, armed=True))
    failed = [(r.name, r.seconds) for r in script.results if not r.passed and r.judged]
    assert failed == []
    assert len(script.results) == len(flight_steps())
    rearm = next(r for r in script.results if r.catalog == "RX-B7" and not r.judged)
    assert rearm.passed and "disarmed" in rearm.note
    assert rearm.seconds >= 2.0  # the ARM switch comes back 2 s into the step


def test_no_rearm_stops_the_script_and_ends_with_disarm() -> None:
    script = ModeScript(flight_steps())
    run(script, InavModel(flying=True, armed=True, rearm_works=False))
    assert script.done and script.end_action == "disarm"
    assert len(script.results) < len(flight_steps())
    assert not script.results[-1].passed  # armed before the drop is not a rearm
    assert not grade([vars(r) for r in script.results], len(flight_steps())).passed


def test_two_nav_switches_set_both_channels() -> None:
    ch = RcCommand(nav=NavMode.RTH, extra_nav=(NavMode.POSHOLD,)).channels()
    assert ch[6] == 2000 and ch[8] == 2000 and ch[7] == 1000


def test_sequence_runs_ground_checks_then_ends() -> None:
    model = InavModel()
    seq = RunwaySequence(RunwayConfig(), ground=ModeScript(ground_steps()))
    cmd, t = RcCommand(), 0.0
    while not seq.done and t < 200:
        o = model.update(cmd, seq.link_on, t)
        cmd = seq.step(o)
        t = round(t + 0.02, 2)
    phases = [msg.split("-> ")[1] for _, msg in seq.events if msg.startswith("phase")]
    assert phases[:1] == ["ground"] and "arm" not in phases
    assert seq.verdict is Verdict.COMPLETE and seq.phase is Phase.DONE


def test_switch_chatter_is_judged_after_it_stops() -> None:
    step = next(s for s in flight_steps() if s.catalog == "RX-C5")
    base = InavModel(flying=True, armed=True).update(RcCommand(arm=True, throttle=1500), True, 0.0)
    cruise, poshold = NavMode.CRUISE.value, NavMode.POSHOLD.value

    def passes(mode_at: dict[float, int], disarm_at: float = 99.0) -> bool:
        script, t = ModeScript([step]), 0.0
        while not script.done:
            mode = next(m for since, m in sorted(mode_at.items(), reverse=True) if t >= since)
            script.step(replace(base, t_s=t, active_modes=frozenset({0, mode}),
                                armed=t < disarm_at), t)  # fmt: skip
            t = round(t + 0.02, 2)
        return script.results[0].passed

    assert passes({0.0: poshold, 3.2: cruise})
    assert not passes({0.0: cruise, 0.1: poshold})  # stuck in POSHOLD after the first flip
    assert not passes({0.0: cruise, 6.0: poshold})  # drops out of CRUISE later
    assert not passes({0.0: cruise}, disarm_at=2.0)


def test_flight_steps_never_make_the_emergency_landing_gesture() -> None:
    """INAV starts an emergency landing once NAV POSHOLD goes on five times in quick
    succession; the first chatter step did that (25 Dec 2026)."""
    from harness.mode_tests import flight_steps

    for step in flight_steps():
        on = [
            NavMode.POSHOLD in (cmd.nav, *cmd.extra_nav)
            for cmd in (step.command(i / 50) for i in range(int(step.hold_s * 50)))
        ]
        assert sum(b and not a for a, b in zip([False, *on], on, strict=False)) <= 1, step.name


def test_every_arming_attempt_passes_against_the_inav_rules() -> None:
    script = ModeScript(arm_cycles(15))
    run(script, InavModel())
    assert len(script.results) == 30 and all(r.passed for r in script.results)


def test_a_refused_attempt_fails_and_names_the_blocker() -> None:
    class Refuses(InavModel):
        """Every second flip of the ARM switch meets a blocker that was not there before."""

        flips, was_on = 0, False

        def update(self, cmd: RcCommand, link: bool, t: float) -> Observation:
            self.flips += cmd.arm and not self.was_on
            self.was_on = cmd.arm
            if cmd.arm and self.flips % 2 == 0:
                o = super().update(RcCommand(), link, t)
                flags = 1 << BLOCKER_BIT["NAV"] | 1 << BLOCKER_BIT["ARMSW"]
                return replace(o, arming_flags=flags)
            return super().update(cmd, link, t)

    script = ModeScript(arm_cycles(4))
    run(script, Refuses())
    failed = [r for r in script.results if not r.passed]
    assert [r.name for r in failed] == ["attempt 2: arms", "attempt 4: arms"]
    assert all("NAV" in r.note and "ARMSW" in r.note for r in failed)
