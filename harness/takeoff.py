"""Fly the standard run sequence: runway takeoff, handover, establish (TC-002).

Joins three things that each work alone:

- the bridge loop (``bridge.run``), which flies the FC in X-Plane,
- the ESP32-S3 receiver (``harness.rx_link``), the only way the harness
  touches the FC's sticks and switches (SYS-SCN-005),
- the run sequence (``harness.runway``), which decides what to hold on the
  transmitter each tick from X-Plane truth and the FC's reported state.

Before the run: the FC has the INAV-FIT baseline with the ESP32-S3 receiver
(``pixi run apply-config --rx esp32``), X-Plane has a flight loaded that
starts on the runway, and nothing else holds either COM port. Step 1 sends
X-Plane's ``reset_flight`` (``harness.xplane_reset``), so every run starts
from that spot, whatever the last one ended with.

Every run writes ``runs/takeoff-<timestamp>/``: ``frames.csv`` (one row per
tick: truth, sensors sent, FC reply and status, sequence phase and RC
channels) and ``summary.json`` (verdict, reason, metrics, events, the
receiver's counters). Exit code 0 COMPLETE, 3 INVALID, 1 aborted or error.

Run: ``pixi run takeoff --port COM11 --rx-port COM10``
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Protocol

from bridge.controls import ControlRatios
from bridge.faults import (
    IMU_KINDS,
    KINDS,
    FaultingEncoder,
    FaultInjector,
    FaultSpec,
    parse_fault,
)
from bridge.fc_status import (
    MSP2_INAV_STATUS,
    MSP_BOXIDS,
    FcStatus,
    NavStatus,
    decode_box_ids,
    decode_inav_status,
)
from bridge.msp import MspFrame
from bridge.msp_simulator import SimulatorReply
from bridge.run import BridgeConfig, run_bridge, save_run
from bridge.sensors import SensorConfig, SensorEncoder
from bridge.serial_link import Transport, identify_fc, open_serial_link, reboot_fc
from bridge.surfaces import ActuatorFaults, load_surface_map, parse_actuator_fault
from bridge.xplane_truth import TruthReader, TruthSample, xplane_version
from bridge.xplane_udp import XPLANE_PORT, encode_cmnd
from harness.autotune import (
    AXES,
    Autotune,
    AutotuneConfig,
    ff_of,
    read_gains,
    set_ff,
    write_gains,
)
from harness.ceiling import CEILING_MODES, Ceiling, CeilingConfig
from harness.geofence import FENCE_MODES, FENCE_SWITCHES, Geofence, GeofenceConfig, read_fence
from harness.link_loss import SOARING_BOX, LinkLoss, LinkLossConfig
from harness.mission import (
    Mission,
    first_wp_distance_m,
    has_landing_approach,
    landing_approaches,
    load_mission,
    upload,
)
from harness.mission_flight import MissionConfig, MissionFlight
from harness.mode_tests import ModeScript, arm_cycles, flight_steps, ground_steps
from harness.provenance import harness_commit, last_applied_config
from harness.rc_faults import check_rate
from harness.rc_map import NavMode, RcCommand
from harness.rc_outage import OutageConfig, RcOutage
from harness.runway import (
    Observation,
    Phase,
    RunwayConfig,
    RunwaySequence,
    Verdict,
    disarm_command,
)
from harness.rx_link import RxLink, RxLinkError
from harness.slowflight import GlideSweep, SlowFlight
from harness.surface_probe import DEFAULT_MAP
from harness.xplane_reset import (
    GE99_05,
    GE99_05_XP11,
    RESET_COMMAND,
    XP11_RESET,
    parse_start,
    place_aircraft,
    reset_flight,
    start_error,
)
from harness.xplane_weather import Udp11, WebApi, WindResult, set_wind

AFTER_FAULT_S = 5.0  # a return home is watched this long after GPS and the like come back
MAX_SAFE_WP_M = 100.0  # INAV nav_wp_max_safe_distance default: farther blocks arming

__all__ = ["RunwayPilot", "ensure_disarmed", "main", "observation"]


def observation(
    t_s: float,
    truth: TruthSample,
    reply: SimulatorReply,
    ratios: ControlRatios,
    fc_status: FcStatus | None,
    nav_status: NavStatus | None = None,
) -> Observation:
    r = truth.rpos
    return Observation(
        t_s=t_s,
        lat_deg=r.lat_deg,
        lon_deg=r.lon_deg,
        agl_m=r.agl_m,
        tas_ms=truth.tas_ms,
        groundspeed_ms=truth.groundspeed_ms,
        heading_deg=r.heading_deg,
        roll_deg=r.roll_deg,
        pitch_deg=r.pitch_deg,
        armed=reply.armed,
        yoke_roll=ratios.roll,
        yoke_pitch=ratios.pitch,
        yoke_yaw=ratios.yaw,
        arming_flags=fc_status.arming_flags if fc_status else None,
        active_modes=fc_status.active_boxes if fc_status and fc_status.boxes_known else None,
        hitl=fc_status.hitl if fc_status else None,
        elevation_m=r.elevation_m,
        vs_ms=r.vel_up_ms,
        vel_north_ms=-r.vel_south_ms,
        vel_east_ms=r.vel_east_ms,
        nav_state=nav_status.state if nav_status else -1,
        nav_wp_number=nav_status.wp_number if nav_status else -1,
        nav_error=nav_status.error if nav_status else -1,
    )


class RunwayPilot:
    """The bridge's ``TickObserver``: one sequence step and one RC update per tick."""

    def __init__(
        self,
        sequence: RunwaySequence,
        rx: RxLink,
        log: bool = True,
        faults: FaultInjector | None = None,
        actuators: ActuatorFaults | None = None,
    ) -> None:
        self.sequence = sequence
        self.rx = rx
        self.log = log
        self.faults = faults
        self.actuators = actuators
        self._t0_ns = time.perf_counter_ns()
        self._events_shown = 0
        self._link_on = True  # the transmitter is on when the sequence starts

    @property
    def done(self) -> bool:
        return self.sequence.done

    def _now_s(self) -> float:
        return (time.perf_counter_ns() - self._t0_ns) / 1e9

    def on_tick(
        self,
        truth: TruthSample,
        reply: SimulatorReply,
        ratios: ControlRatios,
        fc_status: FcStatus | None,
        nav_status: NavStatus | None,
    ) -> Mapping[str, int | float | str]:
        now = self._now_s()
        for event in self.rx.poll():
            self._print(f"[{now:7.2f} s] ESP32: {event.line}")
            if event.kind == "W":  # watchdog: the transmitter is off until TX ON
                self.sequence.abort(now, "ESP32 watchdog turned the transmitter off")
        obs = observation(now, truth, reply, ratios, fc_status, nav_status)
        cmd: RcCommand = self.sequence.step(obs)
        channels = cmd.channels()
        program = self.sequence.program
        transform = getattr(program, "transform_channels", None)
        if transform is not None and self.sequence.phase is Phase.TEST:  # RX-G channel faults
            channels = transform(channels, now * 1000.0)
        self.rx.hold(channels)
        want = self.sequence.link_on
        if want != self._link_on:  # an RC link fault starts or ends (TC-101)
            self.rx.command("TX ON" if want else "TX OFF")
            self._link_on = want
        pending: list[str] = getattr(program, "rx_commands", [])
        while pending:  # timed outages and the like (TC-102 to TC-106)
            self.rx.command(pending.pop(0))
        # Timed from T0. Sensor faults run on into the landing (D-044); jams end with step 8.
        for timed, landing in ((self.faults, True), (self.actuators, False)):
            if timed is not None:
                for msg in timed.set_time(self.sequence.since_t0(now, landing)):
                    self.sequence.events.append((now, msg))
        for t, msg in self.sequence.events[self._events_shown :]:
            self._print(f"[{t:7.2f} s] {msg}")
        self._events_shown = len(self.sequence.events)
        return {
            "phase": self.sequence.phase.value,
            "rc_link": int(self._link_on),
            "rc_fault": int(bool(getattr(program, "rc_fault", False))),
            "program_stage": str(getattr(program, "stage", "")),
            "faults": self.faults.label if self.faults is not None else "",
            "actuator_fault": self.actuators.label if self.actuators is not None else "",
            **{f"rc_ch{i + 1}": v for i, v in enumerate(channels[:12])},
        }

    def _print(self, text: str) -> None:
        if self.log:
            print(text, flush=True)


class Requester(Protocol):
    def request(self, cmd: int, payload: bytes = b"") -> MspFrame | None: ...


def ensure_disarmed(link: Requester, rx: RxLink, timeout_s: float = 8.0) -> bool:
    """Disarm the FC over RC after the bridge loop, however that ended.

    An aborted loop stops before the sequence's own disarm. Left armed, the FC
    flies the next run's aircraft away in failsafe RTH (18 Dec 2026). Returns
    True only when the FC itself reports disarmed.
    """

    def armed() -> bool | None:
        frame = link.request(MSP2_INAV_STATUS)
        try:
            return decode_inav_status(frame.payload, ()).armed if frame is not None else None
        except ValueError:
            return None

    if armed() is False:
        return True
    print("FC may still be armed: disarming it over RC.", flush=True)
    try:
        rx.command("CLEAR")  # link faults off
        rx.command("TX ON")
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            rx.poll()
            rx.hold(disarm_command().channels())
            if armed() is False:
                print("FC disarmed.", flush=True)
                return True
            time.sleep(0.02)
    except (RxLinkError, OSError) as exc:
        print(f"ESP32-S3: {exc}", file=sys.stderr)
    print("FC STILL ARMED: unplug its USB before the next run.", file=sys.stderr)
    return False


def open_rx(port: str) -> Transport:
    """Open the ESP32-S3's USB CDC port without toggling DTR/RTS (which can reset it)."""
    import serial  # imported here so the offline core does not need pyserial

    port_ = serial.Serial()
    port_.port = port
    port_.baudrate = 115200  # ignored by native USB CDC
    port_.timeout = 0
    port_.write_timeout = 0.5
    port_.dtr = False
    port_.rts = False
    port_.open()
    transport: Transport = port_
    return transport


def setup_rx(rx: RxLink, elrs_rate: str, elrs_tlm: str = "STD") -> dict[str, str]:
    """Safe defaults with the transmitter off; returns the board's PING fields."""
    info = rx.ping()
    for cmd in ("TX OFF", "PROFILE ELRS", f"ELRS {elrs_rate}", f"TLM {elrs_tlm}", "CLEAR",
                "WDOG 500"):  # fmt: skip
        rx.command(cmd)
    rx.command("CH " + " ".join(str(v) for v in RcCommand().channels()))
    return info


def parse_wind(text: str) -> tuple[float, float]:
    """``SPEED,FROM`` (m/s, degrees true), or ``0`` for calm."""
    speed, _, from_deg = text.partition(",")
    wind = float(speed), float(from_deg) % 360.0 if from_deg else 0.0
    if not 0.0 <= wind[0] <= 30.0 or (wind[0] > 0.0 and not from_deg):
        raise ValueError(f"bad wind {text!r}: SPEED,FROM or 0")
    return wind


def parse_stick(text: str) -> tuple[float, float, float]:
    """``START+DURATION:US``: the roll stick held at US, seconds after T0."""
    when, _, us = text.partition(":")
    start, _, duration = when.partition("+")
    stick = float(start), float(duration), float(us)
    if stick[0] < 0.0 or stick[1] <= 0.0 or not 1000.0 <= stick[2] <= 2000.0:
        raise ValueError(f"bad stick {text!r}: START+DURATION:US, 1000 to 2000 us")
    return stick


def mission_config(
    start: str,
    faults: Sequence[FaultSpec],
    stick: tuple[float, float, float] | None = None,
    timeout_s: float = 300.0,
) -> MissionConfig:
    """The mission program's limits for this fault schedule."""
    if not faults:
        return MissionConfig(start=start, stick=stick, mission_timeout_s=timeout_s)
    # Only a GPS loss that never ends changes how the flight ends (TC-206). With
    # another endless fault the mission and the landing go as usual (TC-304).
    endless = any(f.endless and KINDS[f.kind].startswith("F-GPS") for f in faults)
    last = max(f.start_s + (0.0 if f.endless and not endless else f.duration_s) for f in faults)
    return MissionConfig(
        start=start, earliest_rth_end_s=last + AFTER_FAULT_S, fault_endless=endless, stick=stick,
        mission_timeout_s=timeout_s,
    )  # fmt: skip


def keep_link(rx: RxLink) -> None:
    """Hold the safe defaults while nothing else talks to the ESP32-S3 (its watchdog: 0.5 s)."""
    rx.hold(RcCommand().channels())
    rx.poll()


def build_parser() -> argparse.ArgumentParser:
    """The command line; suite files are checked against it offline."""
    defaults = RunwayConfig()
    parser = argparse.ArgumentParser(description="Runway takeoff and handover (TC-002).")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rx-port", required=True, help="ESP32-S3 COM port, e.g. COM10")
    parser.add_argument("--xplane-host", default="127.0.0.1")
    parser.add_argument(
        "--start-mode",
        choices=[m.name.lower() for m in NavMode if m is not NavMode.WP],
        default=defaults.start_mode.name.lower(),
    )
    parser.add_argument("--test-seconds", type=float, default=defaults.test_s)
    parser.add_argument("--rotate", type=float, default=defaults.rotate_tas_ms, help="TAS m/s")
    parser.add_argument("--throttle", type=float, default=defaults.takeoff_throttle_us, help="us")
    parser.add_argument(
        "--max-tas", type=float, default=defaults.airspeed_band_ms[1],
        help="top of the airspeed band for T0, m/s: the Surfwing is faster in X-Plane 11",
    )  # fmt: skip
    parser.add_argument(
        "--max-swerve", type=float, default=defaults.max_heading_error_deg,
        help="deg off the runway heading that ends a takeoff roll; the Surfwing swerves left"
        " under power, 29 deg at liftoff in X-Plane 12 and a little more in X-Plane 11",
    )  # fmt: skip
    parser.add_argument("--climb-pitch", type=float, default=defaults.climb_pitch_deg)
    parser.add_argument("--handover-agl", type=float, default=defaults.handover_agl_m)
    parser.add_argument("--elrs-rate", default="150", help="ESP32-S3 ELRS packet rate")
    parser.add_argument("--max-seconds", type=float, default=600.0, help="hard limit")
    parser.add_argument(
        "--no-reset", action="store_true", help="skip X-Plane's reset_flight before the run"
    )
    parser.add_argument(
        "--start",
        type=parse_start,
        default=GE99_05,
        help="where the aircraft must stand: LAT,LON,HEADING (true), or any for no check;"
        " default GE99 runway 05 (D-035)",
    )
    parser.add_argument(
        "--elrs-tlm", default="STD", help="ESP32-S3 ELRS telemetry ratio: STD, OFF, RACE or 2-128"
    )
    parser.add_argument(
        "--program",
        choices=(
            "hold",
            "slowflight",
            "glide",
            "link-loss",
            "outage",
            "mission",
            "modes",
            "autotune",
            "geofence",
            "ceiling",
        ),
        default="hold",
        help="step 8: hold the start mode for --test-seconds, E0 slow flight, E0b glide sweep,"
        " TC-101 (RC link cut in cruise; use with --end land), timed RC outages in cruise"
        " (TC-102 to TC-106), fly the --mission in NAV WP (TC-001), or step through every"
        " flight mode and switch case (TC-108), swing the sticks in AUTO TUNE (TC-114), or fly"
        " straight at a geozone border (TC-115), or go just above its ceiling (TC-117)",
    )
    parser.add_argument(
        "--tune-axes",
        choices=(*AXES, "both"),
        default="both",
        help="autotune: the sticks to swing (TC-114)",
    )
    parser.add_argument(
        "--ceiling-mode",
        choices=tuple(CEILING_MODES),
        default="angle",
        help="ceiling: what is switched on above the ceiling (TC-117)",
    )
    parser.add_argument(
        "--fence-mode",
        choices=tuple(FENCE_MODES),
        default="althold",
        help="geofence: what is switched on at the border (TC-115)",
    )
    parser.add_argument(
        "--fence-switch",
        choices=FENCE_SWITCHES,
        default="none",
        help="geofence: flip this 100 m outside, NAV RTH on or the nav mode off (TC-116)",
    )
    parser.add_argument(
        "--fence-hold",
        action="store_true",
        help="geofence: the zone holds position; end that with the roll stick (TC-119)",
    )
    parser.add_argument(
        "--ground-checks",
        action="store_true",
        help="TC-107: arming checks on the runway (throttle high, ARM switch, nav mode,"
        " FAILSAFE switch, no RC link, normal arm), then end the run without flying",
    )
    parser.add_argument("--arm-cycles", type=int, default=0, metavar="N",
                        help="TC-118: with --ground-checks, arm N times only")  # fmt: skip
    outage_defaults = OutageConfig()
    parser.add_argument("--outage-ms", type=int, default=outage_defaults.outage_ms,
                        help="outage: length of each outage")  # fmt: skip
    parser.add_argument("--outage-count", type=int, default=outage_defaults.count,
                        help="outage: how many (more than 1: a flapping link)")  # fmt: skip
    parser.add_argument("--outage-gap-ms", type=int, default=outage_defaults.gap_ms,
                        help="outage: link on between outages")  # fmt: skip
    parser.add_argument(
        "--link-fault",
        default="",
        help="outage: hold this link fault for --outage-ms instead of an outage: an ESP32-S3"
        " command ('DROP 300 42', 'BURST 20 200 7', 'CORRUPT 500 3') or a channel fault"
        " (set:3:2159, glitch:1:2000:500, noise:60:11, swap:1:2; harness/rc_faults.py)",
    )
    parser.add_argument(
        "--expect",
        choices=("auto", "none", "failsafe", "either"),
        default="auto",
        help="outage: whether INAV should fail safe (auto: from the outage length)",
    )
    parser.add_argument("--mission", type=Path, help="mission file to upload before arming")
    parser.add_argument(
        "--mission-start",
        choices=("now", "aligned", "turning"),
        default="now",
        help="start NAV WP at T0 (now), once the loiter heads for waypoint 1 (aligned, TC-001),"
        " or at T0 with waypoint 1 well off the heading, else INVALID (turning, TC-005)",
    )
    parser.add_argument(
        "--mission-timeout",
        type=float,
        default=300.0,
        help="mission: give up this long after its start; a mission with laps needs more (TC-009)",
    )
    parser.add_argument(
        "--mission-stick",
        type=parse_stick,
        metavar="START+DURATION:US",
        help="hold the roll stick at US in the mission, seconds after T0, e.g. 45+10:1650: a"
        " pilot touching the sticks (INAV issue 12410)",
    )
    parser.add_argument(
        "--fault",
        action="append",
        default=[],
        type=parse_fault,
        help="sensor fault KIND@START+DURATION[:ARGS], seconds after T0, e.g. pitot-fail@20+30"
        " (repeatable; kinds in bridge/faults.py); DURATION end: to the end of the run",
    )
    parser.add_argument(
        "--wind",
        type=parse_wind,
        metavar="SPEED,FROM",
        help="wind the test needs, m/s and the true direction it blows from, or 0 for calm: set"
        " in X-Plane after the reset, calm near the ground (D-047); INVALID at T0 without it",
    )
    parser.add_argument(
        "--wind-to-ground",
        action="store_true",
        help="let the --wind blow down to the runway instead of ending above it (D-048): only"
        " for winds along the runway",
    )
    parser.add_argument(
        "--actuator-fault",
        action="append",
        default=[],
        type=parse_actuator_fault,
        help="jam a control surface: jam@START+DURATION:SURFACE,DEG, seconds after T0;"
        " SURFACE indexes --surface-map (TC-501, bridge/surfaces.py)",
    )
    parser.add_argument(
        "--surface-map",
        type=Path,
        default=DEFAULT_MAP,
        help="control surfaces measured by pixi run surface-probe",
    )
    parser.add_argument(
        "--battery-v",
        type=float,
        default=0.0,
        help="simulate a battery at this voltage, e.g. 12.6 for 3S (needs the battery-sim"
        " variant: feature VBAT); bat-sag faults ramp it down",
    )
    parser.add_argument(
        "--use-imu",
        action="store_true",
        help="HITL_USE_IMU: INAV runs its own AHRS from gyro and accel (needed for IMU faults)",
    )
    parser.add_argument(
        "--reboot-fc",
        action="store_true",
        help="restart the FC and start the simulator the moment its USB port is back (TC-007);"
        " only with --ground-checks",
    )
    parser.add_argument(
        "--soaring",
        action="store_true",
        help="link-loss: INVALID unless SOARING is active at the cut (TC-113; needs the"
        " soaring-motor-stop variant)",
    )
    link_defaults = LinkLossConfig()
    parser.add_argument(
        "--outbound-heading",
        type=float,
        default=link_defaults.outbound_heading_deg,
        help="link-loss: deg",
    )
    parser.add_argument("--cruise-seconds", type=float, default=link_defaults.cruise_s,
                        help="link-loss: NAV CRUISE time before the cut")  # fmt: skip
    parser.add_argument(
        "--end",
        choices=("disarm", "land"),
        default="disarm",
        help="step 9: disarm, or NAV RTH and let INAV land (needs the autoland variant)",
    )
    parser.add_argument("--land-timeout", type=float, default=defaults.land_timeout_s)
    parser.add_argument("--note", default="")
    parser.add_argument("--out", type=Path, default=Path("runs"))
    return parser


XPLANE_12 = 120000  # first build number of X-Plane 12


def _prepare_xplane(
    args: argparse.Namespace, xplane_addr: tuple[str, int], version: int
) -> tuple[TruthSample, WindResult | None] | None:
    """Step 1: reset the flight, set the wind, and say where the aircraft stands then.
    None, with the reason printed, if X-Plane did not do it."""
    if not args.no_reset:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reset_sock:
            reset_sock.bind(("0.0.0.0", 0))
            with TruthReader(reset_sock, xplane_addr) as reset_reader:
                reset = reset_flight(
                    reset_reader,
                    lambda p: reset_sock.sendto(p, xplane_addr),
                    request=encode_cmnd(RESET_COMMAND) if version >= XPLANE_12 else XP11_RESET,
                )
        if not reset.ok:
            print(f"X-Plane reset failed: {reset.reason}", file=sys.stderr)
            return None
        print(f"X-Plane reset: aircraft at rest on the runway after {reset.seconds:.1f} s")
    standing = _read_truth(xplane_addr)
    if standing is None:
        return None
    if args.wind is None:
        return standing, None
    ground_m = standing.rpos.elevation_m - standing.rpos.agl_m
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", 0))
        api = WebApi(args.xplane_host) if version >= XPLANE_12 else Udp11(sock, xplane_addr)
        wind_set = set_wind(api, args.wind[0], args.wind[1], ground_m,
                            to_ground=args.wind_to_ground)  # fmt: skip
    if not wind_set.ok:
        print(f"X-Plane wind not set: {wind_set.reason}", file=sys.stderr)
        return None
    low = "the same" if args.wind_to_ground else "calm"
    print(f"X-Plane wind: {args.wind[0]:.1f} m/s from {args.wind[1]:.0f} above"
          f" {wind_set.altitudes_msl_m[1]:.0f} m MSL, {low} below"
          f" {wind_set.altitudes_msl_m[0]:.0f} m, set in {wind_set.seconds:.1f} s"
          f" ({wind_set.writes} writes)")  # fmt: skip
    standing = _read_truth(xplane_addr)
    return None if standing is None else (standing, wind_set)


def _read_truth(xplane_addr: tuple[str, int]) -> TruthSample | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", 0))
        with TruthReader(sock, xplane_addr) as reader:
            reader.subscribe()
            sample = reader.read(2.0)
    if sample is None:
        print("No data from X-Plane. Is a flight loaded?", file=sys.stderr)
    return sample


def main(argv: Sequence[str] | None = None) -> int:
    defaults = RunwayConfig()
    link_defaults = LinkLossConfig()
    outage_defaults = OutageConfig()
    parser = build_parser()
    args = parser.parse_args(argv)

    config = replace(
        defaults,
        start_mode=NavMode[args.start_mode.upper()],
        test_s=args.test_seconds,
        rotate_tas_ms=args.rotate,
        takeoff_throttle_us=args.throttle,
        max_heading_error_deg=args.max_swerve,
        airspeed_band_ms=(defaults.airspeed_band_ms[0], args.max_tas),
        climb_pitch_deg=args.climb_pitch,
        handover_agl_m=args.handover_agl,
        end_action=args.end,
        land_timeout_s=args.land_timeout,
        wind=args.wind,
    )
    faults: list[FaultSpec] = args.fault
    if any(f.endless for f in faults) and (args.program != "mission" or args.end != "land"):
        parser.error("a fault that lasts to the end needs --program mission --end land")
    mission: Mission | None = None
    if args.program == "mission" and args.mission is None:
        parser.error("--program mission needs --mission FILE")
    if args.mission is not None:
        mission = load_mission(args.mission)
    if args.mission_start != "now" and args.program != "mission":
        parser.error("--mission-start goes with --program mission")
    if args.mission_stick and (args.program != "mission" or args.mission_start == "aligned"):
        parser.error("--mission-stick is timed from T0 and goes with --program mission")
    if args.mission_start == "aligned" and (args.fault or args.actuator_fault):
        parser.error("faults are timed from T0: --mission-start aligned would move the mission")
    if args.reboot_fc and not args.ground_checks:
        parser.error("--reboot-fc goes with --ground-checks")
    if args.arm_cycles and (not args.ground_checks or not 1 <= args.arm_cycles <= 50):
        parser.error("--arm-cycles takes 1 to 50 and goes with --ground-checks")
    if args.soaring and args.program != "link-loss":
        parser.error("--soaring goes with --program link-loss")
    actuators: ActuatorFaults | None = None
    if args.actuator_fault:
        if not args.surface_map.exists():
            parser.error(f"{args.surface_map} not found: run pixi run surface-probe first")
        try:
            actuators = ActuatorFaults(load_surface_map(args.surface_map), args.actuator_fault)
        except ValueError as exc:
            parser.error(str(exc))
    if not 0.0 <= args.battery_v <= 25.5:
        parser.error("--battery-v must be 0 (off) to 25.5 V")
    if any(f.kind == "bat-sag" for f in faults) and not args.battery_v:
        parser.error("bat-sag faults need --battery-v")
    if any(f.kind in IMU_KINDS for f in faults) and not args.use_imu:
        parser.error("IMU faults (gyro-drift, acc-bias) need --use-imu")
    bridge_cfg = BridgeConfig(duration_s=args.max_seconds)
    mode_poll_s = 0.5  # longest gap between MSP2_INAV_STATUS replies
    if args.program in ("link-loss", "outage") or args.arm_cycles:
        # Failsafe timing: modes at 15 Hz, never more than 0.1 s apart.
        bridge_cfg = replace(bridge_cfg, fc_poll_hz=20.0, nav_poll_every=4)
        mode_poll_s = 0.1
    elif faults or mission is not None or args.actuator_fault or args.program == "modes":
        # Modes every 0.2 s; nav status, and with faults sensor health, every 0.4 s.
        bridge_cfg = replace(bridge_cfg, fc_poll_hz=10.0, sensor_status_poll=bool(faults))
        mode_poll_s = 0.2
    # Not for pitot-fail: it would halve the sensor-health polls TC-302 is timed by.
    if any(f.kind in ("pitot-drain", "pitot-freeze") for f in faults):
        bridge_cfg = replace(bridge_cfg, airspeed_poll=True)
    if any(f.kind == "baro-freeze" for f in faults):
        bridge_cfg = replace(bridge_cfg, altitude_poll=True)
    if args.battery_v:
        bridge_cfg = replace(bridge_cfg, analog_poll=True)
    sensor_cfg = SensorConfig(use_imu=args.use_imu, battery_dv=round(args.battery_v * 10))
    injector = FaultInjector(schedule=tuple(faults)) if faults else None
    xplane_addr = (args.xplane_host, XPLANE_PORT)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("0.0.0.0", 0))
            version = xplane_version(sock, xplane_addr)
    except OSError as exc:
        print(f"No answer from X-Plane: {exc}. Is a flight loaded?", file=sys.stderr)
        return 1
    print(f"X-Plane build {version}")
    if version < XPLANE_12 and args.start is GE99_05:  # the default
        args.start = GE99_05_XP11

    # Step 1, before either serial port is open: the reset takes 10-25 s, and
    # nothing may sit unread meanwhile (the ESP32-S3 stopped answering after it).
    wind_set: WindResult | None = None

    def attempt() -> TruthSample | None:
        nonlocal wind_set
        placed = _prepare_xplane(args, xplane_addr, version)
        if placed is None:
            return None
        sample, wind_set = placed
        return sample

    if (not args.no_reset or args.wind is not None) and place_aircraft(
        attempt, args.start, tries=1 if args.no_reset else 3
    ) is None:
        return 1

    try:
        rx = RxLink(open_rx(args.rx_port))
    except Exception as exc:  # serial.SerialException
        print(f"Cannot open the ESP32-S3 on {args.rx_port}: {exc}", file=sys.stderr)
        return 1
    slow = SlowFlight() if args.program == "slowflight" else None
    glide = GlideSweep() if args.program == "glide" else None
    link_loss = (
        LinkLoss(
            replace(
                link_defaults,
                outbound_heading_deg=args.outbound_heading,
                cruise_s=args.cruise_seconds,
                require_box=SOARING_BOX if args.soaring else None,
            )
        )
        if args.program == "link-loss"
        else None
    )
    outage: RcOutage | None = None
    if args.program == "outage":
        try:
            outage = RcOutage(
                replace(
                    outage_defaults,
                    outbound_heading_deg=args.outbound_heading,
                    outage_ms=args.outage_ms,
                    count=args.outage_count,
                    gap_ms=args.outage_gap_ms,
                    fault=args.link_fault,
                    expect=args.expect,
                )
            )
            if outage.channel_fault is not None:
                check_rate(outage.channel_fault, args.elrs_rate)
        except ValueError as exc:
            parser.error(str(exc))
    elif args.link_fault or args.expect != "auto":
        parser.error("--link-fault and --expect go with --program outage")
    flight: MissionFlight | None = None
    if args.program == "mission" and mission is not None:
        first = mission.geo()[0]
        flight = MissionFlight(
            mission_config(args.mission_start, faults, args.mission_stick, args.mission_timeout),
            (first.lat_deg, first.lon_deg),
        )
    tuning: Autotune | None = None
    if args.program == "autotune":
        axes = AXES if args.tune_axes == "both" else (args.tune_axes,)
        tuning = Autotune(AutotuneConfig(axes=axes))
    tune_log: dict[str, object] = {}
    ceiling = Ceiling(CeilingConfig(mode=args.ceiling_mode)) if args.program == "ceiling" else None
    fencing = (
        Geofence(
            GeofenceConfig(mode=args.fence_mode, switch=args.fence_switch, hold=args.fence_hold)
        )
        if args.program == "geofence"
        else None
    )
    modes = ModeScript(flight_steps()) if args.program == "modes" else None
    ground_script = arm_cycles(args.arm_cycles) if args.arm_cycles else ground_steps()
    ground = ModeScript(ground_script) if args.ground_checks else None
    if ground is not None and args.program != "hold":
        parser.error("--ground-checks ends the run on the runway: leave out --program")
    sequence = RunwaySequence(
        config,
        program=slow
        or glide
        or link_loss
        or outage
        or flight
        or modes
        or tuning
        or fencing
        or ceiling,
        ground=ground,
    )
    mission_problems: list[str] = []
    rx_info: dict[str, str] = {}
    rx_status: dict[str, str] = {}
    result = None
    disarmed: bool | None = None  # unknown until the bridge loop has ended
    fc: dict[str, str] = {}
    box_ids: tuple[int, ...] = ()
    rows: list[dict[str, int | float | str]] = []
    try:
        rx_info = setup_rx(rx, args.elrs_rate, args.elrs_tlm)
        print(f"ESP32-S3: esp32-rx {rx_info.get('firmware')}, transmitter off, safe defaults,"
              f" ELRS {args.elrs_rate}, telemetry {args.elrs_tlm}")  # fmt: skip
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", 0))
        readback = list(actuators.readback.values()) if actuators else []
        if args.reboot_fc:
            rx.command("TX ON")  # first, so that nothing but the simulator is waited for
            if rx.wait_for_event("S", "CONNECTED", timeout_s=3.0) is None:
                print("ESP32-S3 receiver model did not connect.", file=sys.stderr)
                return 1
            fc_link, took = reboot_fc(args.port, lambda: keep_link(rx))
            print(f"FC restarted: it answered again after {took:.2f} s")
        else:
            fc_link = open_serial_link(args.port)
        with (
            fc_link as link,
            TruthReader(sock, xplane_addr, extra=readback) as reader,
        ):
            fc = identify_fc(link)
            print(f"FC: {fc}")
            boxes = link.request(MSP_BOXIDS)
            box_ids = decode_box_ids(boxes.payload) if boxes is not None else ()
            if not box_ids:
                print("FC did not list its modes; cannot check them.", file=sys.stderr)
                return 1
            reader.subscribe()
            start = reader.read(2.0)
            if start is None:
                print("No data from X-Plane. Is a flight loaded?", file=sys.stderr)
                return 1
            wrong = start_error(start, args.start) if args.start is not None else ""
            if wrong:
                print(f"Wrong start: {wrong}. Load the flight on GE99 runway 05 in X-Plane"
                      " (not a ramp), or pass --start.", file=sys.stderr)  # fmt: skip
                return 1
            status = link.request(MSP2_INAV_STATUS)
            if status is None or decode_inav_status(status.payload, ()).armed:
                ensure_disarmed(link, rx)
                print("The FC was armed (or silent) before the run; not flying. Run it again.",
                      file=sys.stderr)  # fmt: skip
                return 1
            if args.end == "land" and not has_landing_approach(landing_approaches(link)):
                print("The FC has no landing approach (fwapproach): INAV would circle down."
                      " Apply the autoland variant, or reboot the FC if it was wiped (PR-004).",
                      file=sys.stderr)  # fmt: skip
                return 1
            if mission is not None:  # step 2, disarmed (SYS-SCN-002)
                away = first_wp_distance_m(mission, start.rpos.lat_deg, start.rpos.lon_deg)
                if away > MAX_SAFE_WP_M:
                    print(f"Mission {mission.name}: first waypoint {away:.0f} m away;"
                          f" INAV will not arm over {MAX_SAFE_WP_M:.0f} m.",
                          file=sys.stderr)  # fmt: skip
                    return 1
                mission_problems = upload(link, mission)
                if mission_problems:
                    for problem in mission_problems:
                        print(f"Mission upload: {problem}", file=sys.stderr)
                    return 1
                print(f"Mission {mission.name}: {len(mission.waypoints)} waypoints uploaded and"
                      f" read back; first {away:.0f} m away")  # fmt: skip
            if not args.reboot_fc:
                rx.command("TX ON")
                if rx.wait_for_event("S", "CONNECTED", timeout_s=3.0) is None:
                    print("ESP32-S3 receiver model did not connect.", file=sys.stderr)
                    return 1
            print("RC link up. Starting the run sequence.")
            if ceiling is not None:
                ceiling.fence = read_fence(link, ceiling=True)
                ceiling.home_elevation_m = start.rpos.elevation_m
                print(f"The FC's fence: {ceiling.fence}")
            if fencing is not None:
                fencing.fence = read_fence(link, hold=args.fence_hold)
                print(f"The FC's fence: {fencing.fence}")
            gains = read_gains(link) if tuning is not None else b""
            if tuning is not None:
                write_gains(link, set_ff(gains))
                tune_log = {"axes": tuning.config.axes, "ff_before": ff_of(set_ff(gains))}
            pilot = RunwayPilot(sequence, rx, faults=injector, actuators=actuators)
            encoder = SensorEncoder(sensor_cfg)
            try:
                result = run_bridge(link, reader, sock, xplane_addr,
                                    FaultingEncoder(encoder, injector) if injector else encoder,
                                    bridge_cfg, rows, box_ids=box_ids, observer=pilot,
                                    actuators=actuators)  # fmt: skip
            finally:
                disarmed = ensure_disarmed(link, rx)
                if tuning is not None:
                    tune_log["ff_after"] = ff_of(read_gains(link))
                    write_gains(link, gains)
                    print(f"AUTO TUNE, FF: {tune_log['ff_before']} -> {tune_log['ff_after']};"
                          " the old gains are back")  # fmt: skip
    except (RxLinkError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sequence.abort(0.0, f"error: {exc}")
    finally:
        try:
            rx.command("TX OFF")
            rx_status = rx.status()
        except (RxLinkError, OSError) as exc:
            print(f"ESP32-S3 did not confirm TX OFF: {exc}", file=sys.stderr)
        rx.close()

    last_t = sequence.events[-1][0] if sequence.events else 0.0
    if result is not None and result.abort_reason:
        sequence.abort(last_t, f"bridge aborted: {result.abort_reason}")
    elif sequence.verdict is Verdict.RUNNING:
        sequence.abort(last_t, f"run time limit ({args.max_seconds:.0f} s) reached")
    if result is not None and result.slow_loop:
        sequence.invalidate(result.slow_loop)
    print(f"Verdict: {sequence.verdict.value} {sequence.reason}".rstrip())
    for name, value in sequence.metrics.items():
        print(f"  {name}: {value:.2f}")
    if slow is not None:
        print("  throttle_us  tas_ms  pitch_deg  vs_ms  alt_error_m")
        for pt in slow.points:
            print(f"  {pt.throttle_us:11.0f} {pt.tas_ms:7.1f} {pt.pitch_deg:10.1f}"
                  f" {pt.vs_ms:6.1f} {pt.alt_error_m:12.1f}")  # fmt: skip
    if glide is not None:
        print("  pitch_cmd  tas_ms  pitch_deg  vs_ms  glide_ratio")
        for gp in glide.points:
            print(f"  {gp.pitch_cmd_deg:9.0f} {gp.tas_ms:7.1f} {gp.pitch_deg:10.1f}"
                  f" {gp.vs_ms:6.1f} {gp.glide_ratio:12.1f}")  # fmt: skip
    script = ground or modes
    sequence.metrics["mode_poll_s"] = mode_poll_s
    applied = last_applied_config()
    zoned = ceiling or fencing
    fence = zoned.fence if zoned is not None else None
    summary = {
        "note": args.note,
        "harness_commit": harness_commit(),
        "fc_config": applied.name if applied else "?",
        "fc": fc,
        "box_ids": list(box_ids),
        "verdict": sequence.verdict.value,
        "reason": sequence.reason,
        "disarmed": disarmed,
        "metrics": sequence.metrics,
        "program": args.program,
        "elrs": {"rate": args.elrs_rate, "tlm": args.elrs_tlm},
        "link_loss_config": (
            {k: str(v) for k, v in asdict(link_loss.config).items()} if link_loss else None
        ),
        "outage_config": asdict(outage.config) if outage else None,
        "mission_config": asdict(flight.config) if flight else None,
        "mode_results": [asdict(r) for r in script.results] if script else [],
        "autotune": tune_log or None,
        "fence": asdict(fence) if fence is not None else None,
        "ceiling_mode": args.ceiling_mode if ceiling else None,
        "home_elevation_m": ceiling.home_elevation_m if ceiling else None,
        "fence_mode": args.fence_mode if fencing else None,
        "fence_switch": args.fence_switch if fencing else "none",
        "fence_hold": bool(fencing and args.fence_hold),
        "mode_steps": len(script.steps) if script else 0,
        "mission": (
            {
                "file": str(args.mission),
                "name": mission.name,
                "upload_problems": mission_problems,
                "waypoints": [
                    {
                        "number": w.number,
                        "action": w.action,
                        "lat": w.lat_deg,
                        "lon": w.lon_deg,
                        "alt_m": w.alt_cm / 100.0,
                        "relative": w.alt_relative,
                        "geo": w.is_geo,
                        "p1": w.p1,
                        "p2": w.p2,
                    }
                    for w in mission.waypoints
                ],
            }
            if mission is not None
            else None
        ),
        "xplane_version": version,
        "wind_set": asdict(wind_set) if wind_set else None,
        "faults": [asdict(f) for f in faults],
        "actuator_faults": [asdict(f) for f in args.actuator_fault],
        "surface_map": str(args.surface_map) if actuators else None,
        "bridge_config": asdict(bridge_cfg),
        "speed_points": [asdict(pt) for pt in slow.points] if slow is not None else [],
        "glide_points": [asdict(gp) for gp in glide.points] if glide is not None else [],
        "events": [f"{t:.2f} {msg}" for t, msg in sequence.events],
        "runway_config": {k: str(v) for k, v in asdict(config).items()},
        "sensor_config": {k: str(v) for k, v in asdict(sensor_cfg).items()},
        "bridge_result": asdict(result) if result is not None else None,
        "rx": {
            "ping": rx_info,
            "status": rx_status,
            "events": [e.line for e in rx.events],
            "telemetry_frames": rx.counters.telemetry_frames,
            "errors": rx.counters.errors,
        },
    }
    print(f"Logs: {save_run(args.out, 'takeoff', rows, summary)}")
    if result is None or result.abort_reason or not disarmed:
        return 1
    return 0 if sequence.verdict is Verdict.COMPLETE else 3


if __name__ == "__main__":
    sys.exit(main())
