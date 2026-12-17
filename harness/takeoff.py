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

Run: ``pixi run takeoff --port COM11 --rx-port COM3``
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path

from bridge.controls import ControlRatios
from bridge.fc_status import MSP_BOXIDS, FcStatus, NavStatus, decode_box_ids
from bridge.msp_simulator import SimulatorReply
from bridge.run import BridgeConfig, run_bridge, save_run
from bridge.sensors import SensorConfig, SensorEncoder
from bridge.serial_link import Transport, identify_fc, open_serial_link
from bridge.xplane_truth import TruthReader, TruthSample
from bridge.xplane_udp import XPLANE_PORT
from harness.link_loss import LinkLoss, LinkLossConfig
from harness.rc_map import NavMode, RcCommand
from harness.runway import Observation, RunwayConfig, RunwaySequence, Verdict
from harness.rx_link import RxLink, RxLinkError
from harness.slowflight import GlideSweep, SlowFlight
from harness.xplane_reset import reset_flight

__all__ = ["RunwayPilot", "main", "observation"]


def observation(
    t_s: float,
    truth: TruthSample,
    reply: SimulatorReply,
    ratios: ControlRatios,
    fc_status: FcStatus | None,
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
    )


class RunwayPilot:
    """The bridge's ``TickObserver``: one sequence step and one RC update per tick."""

    def __init__(self, sequence: RunwaySequence, rx: RxLink, log: bool = True) -> None:
        self.sequence = sequence
        self.rx = rx
        self.log = log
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
        cmd: RcCommand = self.sequence.step(observation(now, truth, reply, ratios, fc_status))
        channels = cmd.channels()
        self.rx.hold(channels)
        want = self.sequence.link_on
        if want != self._link_on:  # an RC link fault starts or ends (TC-101)
            self.rx.command("TX ON" if want else "TX OFF")
            self._link_on = want
        for t, msg in self.sequence.events[self._events_shown :]:
            self._print(f"[{t:7.2f} s] {msg}")
        self._events_shown = len(self.sequence.events)
        return {
            "phase": self.sequence.phase.value,
            "rc_link": int(self._link_on),
            **{f"rc_ch{i + 1}": v for i, v in enumerate(channels[:12])},
        }

    def _print(self, text: str) -> None:
        if self.log:
            print(text, flush=True)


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


def setup_rx(rx: RxLink, elrs_rate: str) -> dict[str, str]:
    """Safe defaults with the transmitter off; returns the board's PING fields."""
    info = rx.ping()
    for cmd in ("TX OFF", "PROFILE ELRS", f"ELRS {elrs_rate}", "CLEAR", "WDOG 500"):
        rx.command(cmd)
    rx.command("CH " + " ".join(str(v) for v in RcCommand().channels()))
    return info


def main(argv: Sequence[str] | None = None) -> int:
    defaults = RunwayConfig()
    parser = argparse.ArgumentParser(description="Runway takeoff and handover (TC-002).")
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rx-port", required=True, help="ESP32-S3 COM port, e.g. COM3")
    parser.add_argument("--xplane-host", default="127.0.0.1")
    parser.add_argument(
        "--start-mode",
        choices=[m.name.lower() for m in NavMode if m is not NavMode.WP],
        default=defaults.start_mode.name.lower(),
    )
    parser.add_argument("--test-seconds", type=float, default=defaults.test_s)
    parser.add_argument("--rotate", type=float, default=defaults.rotate_tas_ms, help="TAS m/s")
    parser.add_argument("--throttle", type=float, default=defaults.takeoff_throttle_us, help="us")
    parser.add_argument("--climb-pitch", type=float, default=defaults.climb_pitch_deg)
    parser.add_argument("--handover-agl", type=float, default=defaults.handover_agl_m)
    parser.add_argument("--elrs-rate", default="150", help="ESP32-S3 ELRS packet rate")
    parser.add_argument("--max-seconds", type=float, default=600.0, help="hard limit")
    parser.add_argument(
        "--no-reset", action="store_true", help="skip X-Plane's reset_flight before the run"
    )
    parser.add_argument(
        "--program",
        choices=("hold", "slowflight", "glide", "link-loss"),
        default="hold",
        help="step 8: hold the start mode for --test-seconds, E0 slow flight, E0b glide sweep,"
        " or TC-101 (RC link cut in cruise; use with --end land)",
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
    args = parser.parse_args(argv)

    config = replace(
        defaults,
        start_mode=NavMode[args.start_mode.upper()],
        test_s=args.test_seconds,
        rotate_tas_ms=args.rotate,
        takeoff_throttle_us=args.throttle,
        climb_pitch_deg=args.climb_pitch,
        handover_agl_m=args.handover_agl,
        end_action=args.end,
        land_timeout_s=args.land_timeout,
    )
    bridge_cfg = BridgeConfig(duration_s=args.max_seconds)
    if args.program == "link-loss":  # FC modes every 0.2 s, not 0.5 s: failsafe timing
        bridge_cfg = replace(bridge_cfg, fc_poll_hz=10.0)
    sensor_cfg = SensorConfig()
    xplane_addr = (args.xplane_host, XPLANE_PORT)

    # Step 1, before either serial port is open: the reset takes 10-25 s, and
    # nothing may sit unread meanwhile (the ESP32-S3 stopped answering after it).
    if not args.no_reset:
        reset_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        reset_sock.bind(("0.0.0.0", 0))
        with TruthReader(reset_sock, xplane_addr) as reset_reader:
            reset = reset_flight(reset_reader, lambda p: reset_sock.sendto(p, xplane_addr))
        if not reset.ok:
            print(f"X-Plane reset failed: {reset.reason}", file=sys.stderr)
            return 1
        print(f"X-Plane reset: aircraft at rest on the runway after {reset.seconds:.1f} s")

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
            )
        )
        if args.program == "link-loss"
        else None
    )
    sequence = RunwaySequence(config, program=slow or glide or link_loss)
    rx_info: dict[str, str] = {}
    rx_status: dict[str, str] = {}
    result = None
    fc: dict[str, str] = {}
    box_ids: tuple[int, ...] = ()
    rows: list[dict[str, int | float | str]] = []
    try:
        rx_info = setup_rx(rx, args.elrs_rate)
        print(f"ESP32-S3: esp32-rx {rx_info.get('firmware')}, transmitter off, safe defaults")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", 0))
        with open_serial_link(args.port) as link, TruthReader(sock, xplane_addr) as reader:
            fc = identify_fc(link)
            print(f"FC: {fc}")
            boxes = link.request(MSP_BOXIDS)
            box_ids = decode_box_ids(boxes.payload) if boxes is not None else ()
            if not box_ids:
                print("FC did not list its modes; cannot check them.", file=sys.stderr)
                return 1
            reader.subscribe()
            if reader.read(2.0) is None:
                print("No data from X-Plane. Is a flight loaded?", file=sys.stderr)
                return 1
            rx.command("TX ON")
            if rx.wait_for_event("S", "CONNECTED", timeout_s=3.0) is None:
                print("ESP32-S3 receiver model did not connect.", file=sys.stderr)
                return 1
            print("RC link up. Starting the run sequence.")
            pilot = RunwayPilot(sequence, rx)
            result = run_bridge(link, reader, sock, xplane_addr, SensorEncoder(sensor_cfg),
                                bridge_cfg, rows, box_ids=box_ids, observer=pilot)  # fmt: skip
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
    summary = {
        "note": args.note,
        "fc": fc,
        "box_ids": list(box_ids),
        "verdict": sequence.verdict.value,
        "reason": sequence.reason,
        "metrics": sequence.metrics,
        "program": args.program,
        "link_loss_config": (
            {k: str(v) for k, v in asdict(link_loss.config).items()} if link_loss else None
        ),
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
    if result is None or result.abort_reason:
        return 1
    return 0 if sequence.verdict is Verdict.COMPLETE else 3


if __name__ == "__main__":
    sys.exit(main())
