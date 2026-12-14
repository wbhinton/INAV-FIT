"""The bridge: fly INAV in X-Plane over MSP_SIMULATOR at a fixed rate.

Each tick (50 Hz by default, D-013):

1. take the newest X-Plane truth sample (UDP RPOS + RREF),
2. encode it as a sensor frame and send it to the FC (MSP_SIMULATOR v3),
3. wait for the FC's reply, at most until the next tick,
4. write the FC's stabilized outputs to X-Plane's controls (UDP DREF),
5. log the frame against the one host clock.

Watchdogs stop the run if X-Plane truth or the FC reply goes missing for
longer than a timeout (SYS-SCN-004). On any exit the controls go back to
X-Plane. The FC is left in HITL mode (disarm it from the transmitter):
the HITL stop frame hangs it after full sensor frames (PR-001). Supports SYS-BRG-001, SYS-BRG-002 and SYS-BRG-004.

Run: ``pixi run bridge --port COM11 --seconds 120``
"""

from __future__ import annotations

import argparse
import csv
import json
import socket
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from bridge.clock import wait_until
from bridge.controls import (
    PARKING_BRAKE,
    control_packets,
    ratios_from_reply,
    release_packets,
)
from bridge.link_stats import Summary, summarize
from bridge.msp import MspDirection
from bridge.msp_simulator import (
    MSP_SIMULATOR,
    decode_simulator_reply,
    encode_simulator_request,
)
from bridge.sensors import SensorConfig, SensorEncoder, VelNedMode
from bridge.serial_link import MspSerialLink, identify_fc, open_serial_link, stop_hitl
from bridge.xplane_truth import DatagramSocket, TruthReader, TruthSample
from bridge.xplane_udp import XPLANE_PORT, encode_dref

__all__ = ["BridgeConfig", "BridgeResult", "main", "run_bridge"]

Row = dict[str, int | float | str]


@dataclass(frozen=True, slots=True)
class BridgeConfig:
    rate_hz: float = 50.0
    duration_s: float = 60.0
    truth_timeout_s: float = 0.5
    fc_timeout_s: float = 0.5
    status_every_s: float = 5.0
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
    rtt_us: Summary | None = None
    truth_age_us: Summary | None = None
    events: list[str] = field(default_factory=list)


def run_bridge(
    link: MspSerialLink,
    reader: TruthReader,
    xplane: DatagramSocket,
    xplane_addr: tuple[str, int],
    encoder: SensorEncoder,
    config: BridgeConfig,
    rows: list[Row] | None = None,
    log: bool = True,
) -> BridgeResult:
    """Run the loop for ``config.duration_s``; always releases controls and stops HITL."""
    result = BridgeResult()
    period_ns = round(1e9 / config.rate_hz)
    truth_timeout_ns = round(config.truth_timeout_s * 1e9)
    max_missing = max(1, round(config.fc_timeout_s * config.rate_hz))
    status_ticks = max(1, round(config.status_every_s * config.rate_hz))
    # Without USE_IMU the FC copies the attitude we send into its reply,
    # which tells a reply to this frame from a late reply to an earlier one.
    check_echo = not encoder.config.use_imu
    rtts: list[int] = []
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
            ratios = ratios_from_reply(reply)
            for packet in control_packets(ratios):
                xplane.sendto(packet, xplane_addr)

            if reply.armed != armed:
                armed = reply.armed
                event("FC ARMED" if armed else "FC disarmed")
                if armed:  # as XITL: release the parking brake on arming
                    xplane.sendto(encode_dref(PARKING_BRAKE, 0.0), xplane_addr)
            result.armed_ticks += reply.armed
            r = latest.rpos
            if tick % status_ticks == 0:
                event(
                    f"{'armed' if armed else 'disarmed'} | AGL {r.agl_m:6.1f} m | "
                    f"TAS {latest.tas_ms:5.1f} m/s | roll {r.roll_deg:6.1f} pitch "
                    f"{r.pitch_deg:5.1f} hdg {r.heading_deg:5.1f} | thr {ratios.throttle:.2f} | "
                    f"missing {result.missing}"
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
                    }
                )
    finally:
        for packet in release_packets():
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

    result.rtt_us = summarize(rtts) if rtts else None
    result.truth_age_us = summarize(ages) if ages else None
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fly INAV in X-Plane 12 over MSP_SIMULATOR.")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--rate", type=float, default=50.0)
    parser.add_argument("--xplane-host", default="127.0.0.1")
    parser.add_argument("--vel-ned", choices=[m.value for m in VelNedMode], default="zero")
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
        reader.subscribe()
        if reader.read(2.0) is None:
            print("No data from X-Plane. Is a flight loaded?", file=sys.stderr)
            return 2
        print(f"Bridge running at {args.rate:.0f} Hz for {args.seconds:.0f} s. Arm with your TX.")
        result = run_bridge(link, reader, sock, xplane_addr, SensorEncoder(sensor_cfg),
                            bridge_cfg, rows)  # fmt: skip

    rtt, age = result.rtt_us, result.truth_age_us
    print(
        f"ticks {result.ticks} replies {result.replies} missing {result.missing} "
        f"late {result.late_replies} repeated-truth {result.repeated_truth_ticks} "
        f"armed {result.armed_ticks / args.rate:.1f} s"
    )
    if rtt and age:
        print(f"FC round trip ms p50 {rtt.p50 / 1000:.1f} max {rtt.max / 1000:.1f}; "
              f"truth age ms p50 {age.p50 / 1000:.1f} max {age.max / 1000:.1f}")  # fmt: skip
    out_dir: Path = args.out / f"bridge-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    if rows:
        with (out_dir / "frames.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    summary = {
        "note": args.note,
        "fc": fc,
        "sensor_config": {k: str(v) for k, v in asdict(sensor_cfg).items()},
        "bridge_config": asdict(bridge_cfg),
        "result": asdict(result),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Logs: {out_dir}")
    return 1 if result.abort_reason else 0


if __name__ == "__main__":
    sys.exit(main())
