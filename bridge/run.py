"""The bridge: fly INAV in X-Plane over MSP_SIMULATOR at a fixed rate.

Each tick (50 Hz by default, D-013):

1. take the newest X-Plane truth sample (UDP RPOS + RREF),
2. encode it as a sensor frame and send it to the FC (MSP_SIMULATOR v3),
3. wait for the FC's reply, at most until the next tick,
4. write the FC's stabilized outputs to X-Plane's controls (UDP DREF),
5. log the frame against the one host clock.

A few times a second it also asks the FC for its flight modes, arming
flags and nav state (``bridge.fc_status``), so the log holds the FC's own
view next to the truth and the sensor values sent (SYS-GRD-002).

An optional ``TickObserver`` sees every tick with a reply (truth, the FC's
reply and status) and may add log columns or end the run: the harness's
run sequence uses it to fly the takeoff (``harness.takeoff``). The bridge
itself never touches the RC link.

A run in which the FC answered too few frames in any 1 s is marked as having
a slow loop, and the harness makes it INVALID (SYS-BRG-003).

Watchdogs stop the run if X-Plane truth or the FC reply goes missing for
longer than a timeout (SYS-SCN-004). On any exit the controls go back to
X-Plane. The FC is left in HITL mode (disarm it from the transmitter):
the HITL stop frame hangs it after full sensor frames (PR-001).
Supports SYS-BRG-001 to SYS-BRG-004.

Run: ``pixi run bridge --port COM11 --seconds 120``
"""

from __future__ import annotations

import argparse
import csv
import json
import socket
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from bridge.clock import wait_until
from bridge.controls import (
    PARKING_BRAKE,
    ControlRatios,
    control_packets,
    ratios_from_reply,
    release_packets,
)
from bridge.fc_status import (
    MSP2_INAV_AIR_SPEED,
    MSP2_INAV_ANALOG,
    MSP2_INAV_STATUS,
    MSP_ALTITUDE,
    MSP_BOXIDS,
    MSP_NAV_STATUS,
    MSP_SENSOR_STATUS,
    BatteryStatus,
    FcStatus,
    NavStatus,
    SensorStatus,
    arming_blockers,
    decode_air_speed,
    decode_altitude,
    decode_analog,
    decode_box_ids,
    decode_inav_status,
    decode_nav_status,
    decode_sensor_status,
)
from bridge.link_stats import Summary, fewest_in_window, summarize
from bridge.msp import MspDirection, MspFrame
from bridge.msp_simulator import (
    MSP_SIMULATOR,
    SimulatorInput,
    SimulatorReply,
    decode_simulator_reply,
    encode_simulator_request,
)
from bridge.sensors import SensorConfig, SensorEncoder, VelNedMode
from bridge.serial_link import MspSerialLink, identify_fc, open_serial_link, stop_hitl
from bridge.surfaces import ActuatorFaults
from bridge.xplane_truth import DatagramSocket, TruthReader, TruthSample
from bridge.xplane_udp import XPLANE_PORT, encode_dref

__all__ = [
    "BridgeConfig",
    "BridgeResult",
    "FrameEncoder",
    "TickObserver",
    "main",
    "run_bridge",
    "save_run",
]

Row = dict[str, int | float | str]


class FrameEncoder(Protocol):
    """``SensorEncoder``, or one wrapped with sensor faults (``bridge.faults``)."""

    @property
    def config(self) -> SensorConfig: ...

    def encode(self, truth: TruthSample) -> SimulatorInput: ...


class TickObserver(Protocol):
    """Sees each tick the FC answered, after its controls went to X-Plane."""

    @property
    def done(self) -> bool:
        """True ends the run after this tick."""
        ...

    def on_tick(
        self,
        truth: TruthSample,
        reply: SimulatorReply,
        ratios: ControlRatios,
        fc_status: FcStatus | None,
        nav_status: NavStatus | None,
    ) -> Mapping[str, int | float | str]:
        """Return extra columns for this tick's log row."""
        ...


# Sensor-frame fields logged per tick, in wire units (bridge.msp_simulator).
SENT_FIELDS = tuple(
    [
        "gps_fix",
        "gps_sats",
        "lat_e7",
        "lon_e7",
        "alt_cm",
        "ground_speed_cms",
        "ground_course_ddeg",
        "vel_north_cms",
        "vel_east_cms",
        "vel_down_cms",
        "acc_x_mg",
        "acc_y_mg",
        "acc_z_mg",
        "gyro_x",
        "gyro_y",
        "gyro_z",
        "baro_pa",
        "mag_x",
        "mag_y",
        "mag_z",
        "airspeed_cms",
    ]
)


@dataclass(frozen=True, slots=True)
class BridgeConfig:
    rate_hz: float = 50.0
    duration_s: float = 60.0
    truth_timeout_s: float = 0.5
    fc_timeout_s: float = 0.5
    # Slow loop (SYS-BRG-003): under this share of the frames answered in any 1 s,
    # 40 of 50 at the default rate.
    min_answered: float = 0.8
    status_every_s: float = 5.0
    # FC status polls per second; 4 uses a small part of the spare MSP budget
    # (D-013). Every ``nav_poll_every``-th poll is MSP_NAV_STATUS, the rest
    # MSP2_INAV_STATUS (modes and arming flags): 2 alternates them. RC fault
    # programs poll at 20 Hz with 4: modes every 0.05-0.1 s.
    fc_poll_hz: float = 4.0
    nav_poll_every: int = 2
    # Sensor-fault runs: half the nav slots read MSP_SENSOR_STATUS instead,
    # battery runs MSP2_INAV_ANALOG and pitot runs MSP2_INAV_AIR_SPEED,
    # barometer runs MSP_ALTITUDE (they take turns).
    sensor_status_poll: bool = False
    analog_poll: bool = False
    airspeed_poll: bool = False
    altitude_poll: bool = False
    # Default False: end without the HITL stop frame, leaving the FC in HITL
    # mode. After full sensor frames the stop frame hangs the FC until a USB
    # replug (problem report PR-001).
    stop_hitl: bool = False


@dataclass
class BridgeResult:
    ticks: int = 0
    replies: int = 0
    missing: int = 0
    late_replies: int = 0
    error_replies: int = 0
    no_truth_ticks: int = 0
    repeated_truth_ticks: int = 0
    armed_ticks: int = 0
    abort_reason: str = ""
    # Fewest frames the FC answered in any 1 s; None if the run was shorter.
    fewest_answered_1s: int | None = None
    slow_loop: str = ""  # why the run is INVALID for a slow loop (SYS-BRG-003), or ""
    rtt_us: Summary | None = None
    truth_age_us: Summary | None = None
    events: list[str] = field(default_factory=list)


def run_bridge(
    link: MspSerialLink,
    reader: TruthReader,
    xplane: DatagramSocket,
    xplane_addr: tuple[str, int],
    encoder: FrameEncoder,
    config: BridgeConfig,
    rows: list[Row] | None = None,
    log: bool = True,
    box_ids: Sequence[int] = (),
    observer: TickObserver | None = None,
    actuators: ActuatorFaults | None = None,
) -> BridgeResult:
    """Run the loop for ``config.duration_s``; always releases controls and stops HITL."""
    result = BridgeResult()
    period_ns = round(1e9 / config.rate_hz)
    truth_timeout_ns = round(config.truth_timeout_s * 1e9)
    max_missing = max(1, round(config.fc_timeout_s * config.rate_hz))
    status_ticks = max(1, round(config.status_every_s * config.rate_hz))
    poll_ticks = max(1, round(config.rate_hz / config.fc_poll_hz))
    fc_status: FcStatus | None = None
    nav_status: NavStatus | None = None
    sensor_status: SensorStatus | None = None
    battery: BatteryStatus | None = None
    fc_airspeed_cms = -1
    fc_altitude: tuple[int, int] | None = None
    extra_polls = [cmd for cmd, on in ((MSP_SENSOR_STATUS, config.sensor_status_poll),
                                       (MSP2_INAV_ANALOG, config.analog_poll),
                                       (MSP2_INAV_AIR_SPEED, config.airspeed_poll),
                                       (MSP_ALTITUDE, config.altitude_poll))
                   if on]  # fmt: skip
    # Without USE_IMU the FC copies the attitude we send into its reply,
    # which tells a reply to this frame from a late reply to an earlier one.
    check_echo = not encoder.config.use_imu
    rtts: list[int] = []
    answered: list[int] = []  # send times of the frames the FC answered
    ages: list[int] = []
    latest: TruthSample | None = None
    last_used_ns = -1
    consecutive_missing = 0
    armed = False
    start = time.perf_counter_ns() + 20_000_000
    t0 = start

    def event(msg: str) -> None:
        stamp = f"[{(time.perf_counter_ns() - t0) / 1e9:7.2f} s] {msg}"
        result.events.append(stamp)
        if log:
            print(stamp, flush=True)

    def take_status(frame: MspFrame) -> None:
        nonlocal fc_status, nav_status, sensor_status, battery, fc_airspeed_cms, fc_altitude
        if frame.direction is not MspDirection.REPLY:
            return
        try:
            if frame.cmd == MSP2_INAV_ANALOG:
                bat = decode_analog(frame.payload)
                if battery is None or bat.state != battery.state:
                    event(f"FC battery: {bat.state_name} at {bat.voltage_cv / 100:.2f} V")
                battery = bat
                return
            if frame.cmd == MSP2_INAV_AIR_SPEED:
                fc_airspeed_cms = decode_air_speed(frame.payload)
                return
            if frame.cmd == MSP_ALTITUDE:
                fc_altitude = decode_altitude(frame.payload)
                return
            if frame.cmd == MSP_SENSOR_STATUS:
                hw = decode_sensor_status(frame.payload)
                if sensor_status is None or hw != sensor_status:
                    event(f"FC sensors: healthy {hw.healthy} gps {hw.gps} pitot {hw.pitot}")
                sensor_status = hw
                return
            if frame.cmd == MSP2_INAV_STATUS:
                new = decode_inav_status(frame.payload, box_ids)
                if fc_status is None or new.modes() != fc_status.modes():
                    event(f"FC modes: {new.modes()}")
                blockers = arming_blockers(new.arming_flags)
                before = arming_blockers(fc_status.arming_flags) if fc_status else []
                if not new.armed and blockers != before:
                    event(
                        f"FC arming: {'blocked by ' + ', '.join(blockers) if blockers else 'ready'}"
                    )
                fc_status = new
            elif frame.cmd == MSP_NAV_STATUS:
                nav = decode_nav_status(frame.payload)
                if nav_status is None or nav.describe() != nav_status.describe():
                    event(f"FC nav: {nav.describe()}")
                nav_status = nav
        except ValueError:
            pass

    try:
        for tick in range(round(config.duration_s * config.rate_hz)):
            scheduled = start + tick * period_ns
            wait_until(scheduled)
            result.ticks += 1

            fresh = reader.drain()
            if fresh is not None:
                latest = fresh
            now = time.perf_counter_ns()
            if latest is None or now - latest.host_ns > truth_timeout_ns:
                if latest is not None or now - start > truth_timeout_ns:
                    result.abort_reason = "no X-Plane truth for longer than the timeout"
                    event(f"ABORT: {result.abort_reason}")
                    break
                result.no_truth_ticks += 1
                continue
            if latest.host_ns == last_used_ns:
                result.repeated_truth_ticks += 1
            last_used_ns = latest.host_ns
            try:
                frame = encoder.encode(latest)
            except ValueError:
                result.no_truth_ticks += 1  # RREF values not here yet
                continue

            t_send = link.send(MSP_SIMULATOR, encode_simulator_request(frame))
            ages.append(t_send - latest.host_ns)
            reply = None
            t_reply = 0
            while (timed := link.receive(scheduled + period_ns)) is not None:
                if timed.frame.cmd != MSP_SIMULATOR:
                    take_status(timed.frame)
                    continue
                if timed.frame.direction is MspDirection.ERROR:
                    result.error_replies += 1
                    continue
                candidate = decode_simulator_reply(timed.frame.payload)
                if check_echo and (candidate.roll_ddeg, candidate.pitch_ddeg) != (
                    frame.roll_ddeg,
                    frame.pitch_ddeg,
                ):
                    result.late_replies += 1  # answer to an earlier frame
                    continue
                reply, t_reply = candidate, timed.t_ns
                break

            if reply is None:
                result.missing += 1
                consecutive_missing += 1
                if consecutive_missing >= max_missing:
                    result.abort_reason = f"FC did not reply for {consecutive_missing} frames"
                    event(f"ABORT: {result.abort_reason}")
                    break
                continue
            consecutive_missing = 0
            result.replies += 1
            rtts.append(t_reply - t_send)
            answered.append(t_send)
            ratios = ratios_from_reply(reply)
            packets = actuators.packets(ratios) if actuators else control_packets(ratios)
            for packet in packets:
                xplane.sendto(packet, xplane_addr)
            if tick % poll_ticks == 0:  # reply is read during a later tick
                poll = tick // poll_ticks
                nav = poll % config.nav_poll_every == config.nav_poll_every - 1
                # Every other nav slot reads sensor health and/or the battery.
                slot = poll // config.nav_poll_every
                if nav and extra_polls and slot % 2 == 1:
                    link.send(extra_polls[(slot // 2) % len(extra_polls)])
                else:
                    link.send(MSP_NAV_STATUS if nav else MSP2_INAV_STATUS)

            if reply.armed != armed:
                armed = reply.armed
                event("FC ARMED" if armed else "FC disarmed")
                if armed:  # as XITL: release the parking brake on arming
                    xplane.sendto(encode_dref(PARKING_BRAKE, 0.0), xplane_addr)
            result.armed_ticks += reply.armed
            extra = (
                observer.on_tick(latest, reply, ratios, fc_status, nav_status) if observer else {}
            )
            r = latest.rpos
            if tick % status_ticks == 0:
                event(
                    f"{'armed' if armed else 'disarmed'} | AGL {r.agl_m:6.1f} m | "
                    f"TAS {latest.tas_ms:5.1f} m/s | roll {r.roll_deg:6.1f} pitch "
                    f"{r.pitch_deg:5.1f} hdg {r.heading_deg:5.1f} | thr {ratios.throttle:.2f} | "
                    f"missing {result.missing} | "
                    f"{fc_status.modes() if fc_status else '?'} "
                    f"{nav_status.describe() if nav_status else ''}"
                )
            if rows is not None:
                rows.append(
                    {
                        "tick": tick,
                        "t_sched_ns": scheduled,
                        "t_truth_ns": latest.host_ns,
                        "t_send_ns": t_send,
                        "t_reply_ns": t_reply,
                        "sim_time_s": latest.sim_time_s,
                        "lat_deg": r.lat_deg,
                        "lon_deg": r.lon_deg,
                        "elevation_m": r.elevation_m,
                        "agl_m": r.agl_m,
                        "tas_ms": latest.tas_ms,
                        "roll_deg": r.roll_deg,
                        "pitch_deg": r.pitch_deg,
                        "heading_deg": r.heading_deg,
                        "flags": int(frame.flags),
                        "fc_roll_cmd": reply.roll_cmd,
                        "fc_pitch_cmd": reply.pitch_cmd,
                        "fc_yaw_cmd": reply.yaw_cmd,
                        "fc_throttle_cmd": reply.throttle_cmd,
                        "fc_roll_ddeg": reply.roll_ddeg,
                        "fc_pitch_ddeg": reply.pitch_ddeg,
                        "fc_yaw_ddeg": reply.yaw_ddeg,
                        "fc_armed": int(reply.armed),
                        "yoke_roll": ratios.roll,
                        "yoke_pitch": ratios.pitch,
                        "yoke_yaw": ratios.yaw,
                        "throttle": ratios.throttle,
                        "fc_modes": fc_status.modes() if fc_status else "",
                        "fc_arming_flags": fc_status.arming_flags if fc_status else -1,
                        "nav_mode": nav_status.mode if nav_status else -1,
                        "nav_state": nav_status.state if nav_status else -1,
                        "nav_error": nav_status.error if nav_status else -1,
                        "nav_wp_number": nav_status.wp_number if nav_status else -1,
                        "hw_healthy": sensor_status.healthy if sensor_status else -1,
                        "hw_gps": sensor_status.gps if sensor_status else -1,
                        "hw_pitot": sensor_status.pitot if sensor_status else -1,
                        "fc_airspeed_cms": fc_airspeed_cms,
                        # Empty until polled: heights may be negative.
                        "fc_alt_cm": fc_altitude[0] if fc_altitude else "",
                        "fc_baro_alt_cm": fc_altitude[1] if fc_altitude else "",
                        "bat_state": battery.state if battery else -1,
                        "bat_cv": battery.voltage_cv if battery else -1,
                        "nav_desired_heading_cdeg": (
                            nav_status.desired_heading_cdeg if nav_status else -1
                        ),
                        **{f"sent_{k}": getattr(frame, k) for k in SENT_FIELDS},
                        **{
                            f"surface{i}_deg": reader.extra_value(d)
                            for i, d in (actuators.readback if actuators else {}).items()
                        },
                        **extra,
                    }
                )
            if observer is not None and observer.done:
                event("run sequence finished")
                break
    finally:
        loop_end = time.perf_counter_ns()
        for packet in (actuators.release_packets() if actuators else []) + release_packets():
            xplane.sendto(packet, xplane_addr)
        if config.stop_hitl:
            replied = stop_hitl(link)
            event(
                "controls released to X-Plane; HITL stop frame sent"
                + ("" if replied else " (FC did not answer it)")
            )
        else:
            link.drain_input()
            event("controls released to X-Plane; FC left in HITL mode (no stop frame)")

    fewest = fewest_in_window(answered, loop_end, 1_000_000_000)
    result.fewest_answered_1s = fewest
    if fewest is not None and fewest < config.min_answered * config.rate_hz:
        result.slow_loop = (
            f"slow loop: only {fewest} of {config.rate_hz:.0f} frames answered in 1 s"
            f" (at least {config.min_answered * config.rate_hz:.0f} needed)"
        )
        event(result.slow_loop)
    result.rtt_us = summarize(rtts) if rtts else None
    result.truth_age_us = summarize(ages) if ages else None
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fly INAV in X-Plane 12 over MSP_SIMULATOR.")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--rate", type=float, default=50.0)
    parser.add_argument("--xplane-host", default="127.0.0.1")
    parser.add_argument("--vel-ned", choices=[m.value for m in VelNedMode], default="true")
    parser.add_argument("--use-imu", action="store_true", help="INAV computes its own attitude")
    parser.add_argument("--no-mag", action="store_true", help="send zero magnetometer")
    parser.add_argument(
        "--stop-hitl",
        action="store_true",
        help="end with the HITL stop frame (hangs the FC, see PR-001)",
    )
    parser.add_argument("--note", default="")
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    sensor_cfg = SensorConfig(
        use_imu=args.use_imu, vel_ned=VelNedMode(args.vel_ned), mag=not args.no_mag
    )
    bridge_cfg = BridgeConfig(rate_hz=args.rate, duration_s=args.seconds, stop_hitl=args.stop_hitl)
    xplane_addr = (args.xplane_host, XPLANE_PORT)
    try:
        link = open_serial_link(args.port)
    except Exception as exc:  # serial.SerialException
        print(f"Cannot open {args.port}: {exc}", file=sys.stderr)
        print("Disconnect XITL and close INAV Configurator; both hold the port.", file=sys.stderr)
        return 2
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    rows: list[Row] = []
    with link, TruthReader(sock, xplane_addr) as reader:
        fc = identify_fc(link)
        print(f"FC: {fc}")
        boxes = link.request(MSP_BOXIDS)
        box_ids = decode_box_ids(boxes.payload) if boxes is not None else ()
        if not box_ids:
            print("FC did not list its modes; mode names will be missing.")
        reader.subscribe()
        if reader.read(2.0) is None:
            print("No data from X-Plane. Is a flight loaded?", file=sys.stderr)
            return 2
        print(f"Bridge running at {args.rate:.0f} Hz for {args.seconds:.0f} s. Arm with your TX.")
        result = run_bridge(link, reader, sock, xplane_addr, SensorEncoder(sensor_cfg),
                            bridge_cfg, rows, box_ids=box_ids)  # fmt: skip

    rtt, age = result.rtt_us, result.truth_age_us
    print(
        f"ticks {result.ticks} replies {result.replies} missing {result.missing} "
        f"late {result.late_replies} repeated-truth {result.repeated_truth_ticks} "
        f"armed {result.armed_ticks / args.rate:.1f} s "
        f"fewest answered in 1 s {result.fewest_answered_1s}"
    )
    if rtt and age:
        print(f"FC round trip ms p50 {rtt.p50 / 1000:.1f} max {rtt.max / 1000:.1f}; "
              f"truth age ms p50 {age.p50 / 1000:.1f} max {age.max / 1000:.1f}")  # fmt: skip
    summary = {
        "note": args.note,
        "fc": fc,
        "box_ids": list(box_ids),
        "sensor_config": {k: str(v) for k, v in asdict(sensor_cfg).items()},
        "bridge_config": asdict(bridge_cfg),
        "result": asdict(result),
    }
    print(f"Logs: {save_run(args.out, 'bridge', rows, summary)}")
    return 1 if result.abort_reason else 0


def save_run(out: Path, prefix: str, rows: Sequence[Row], summary: Mapping[str, object]) -> Path:
    """Write ``frames.csv`` and ``summary.json`` to ``out/<prefix>-<timestamp>/``."""
    out_dir = out / f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    if rows:
        fieldnames = list(dict.fromkeys(k for row in rows for k in row))
        with (out_dir / "frames.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return out_dir


if __name__ == "__main__":
    sys.exit(main())
