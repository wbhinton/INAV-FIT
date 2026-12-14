"""Phase 0 loop-timing spike: can Python hold MSP_SIMULATOR at 50-100 Hz?

Sends v3 simulator frames to the FC at each test rate and measures, against
one monotonic clock, how late each send was versus its schedule, the round
trip to the matching reply, and how many replies never came. The result
decides between a Python and a Rust bridge (decision D-001) and gives the
first numbers for SYS-BRG-001, SYS-BRG-002 and SYS-BRG-003.

Replies are matched by echo: without HITL_USE_IMU the FC copies the attitude
we send into the attitude it returns, so each frame carries its sequence
number in the yaw field.

Safety: the FC enters HITL mode (no settings change) and always gets the
stop frame (flags 0) at the end, which leaves HITL mode and disarms.

Run: ``pixi run spike-timing --port COM11``
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from bridge.link_stats import Summary, summarize
from bridge.msp import MspDirection
from bridge.msp_simulator import (
    MSP_SIMULATOR,
    SimFlag,
    SimulatorInput,
    decode_simulator_reply,
    encode_simulator_request,
    encode_simulator_stop,
)
from bridge.serial_link import MspSerialLink, open_serial_link

__all__ = ["RateResult", "assess", "main", "run_rate"]

MSP_FC_VARIANT = 2
MSP_FC_VERSION = 3
MSP_BUILD_INFO = 5

YAW_MODULO = 3600  # attitude yaw is 0..3599 decidegrees
SPIN_NS = 1_500_000  # busy-wait the last 1.5 ms before each send
FLAGS = SimFlag.ENABLE | SimFlag.MUTE_BEEPER


@dataclass
class RateResult:
    """Everything measured at one rate."""

    rate_hz: float
    duration_s: float
    sent: int = 0
    replied: int = 0
    missing: int = 0
    stale: int = 0
    error_replies: int = 0
    overruns: int = 0
    achieved_hz: float = 0.0
    reply_bytes: int = 0
    send_lateness_us: Summary | None = None
    rtt_us: Summary | None = None
    crc_errors: int = 0
    discarded_bytes: int = 0
    verdict: str = ""
    reasons: list[str] = field(default_factory=list)


def _wait_until(target_ns: int) -> None:
    remaining = target_ns - time.perf_counter_ns()
    if remaining > SPIN_NS:
        time.sleep((remaining - SPIN_NS) / 1e9)
    while time.perf_counter_ns() < target_ns:
        pass


def _frame(seq: int) -> bytes:
    return encode_simulator_request(
        SimulatorInput(flags=FLAGS, yaw_ddeg=seq % YAW_MODULO, acc_z_mg=1000, baro_pa=101_325)
    )


def run_rate(
    link: MspSerialLink,
    rate_hz: float,
    duration_s: float,
    log_rows: list[dict[str, int | str]] | None = None,
) -> RateResult:
    """Run the send/reply loop at one rate and return its measurements."""
    result = RateResult(rate_hz, duration_s)
    period_ns = int(1e9 / rate_hz)
    frames = int(duration_s * rate_hz)
    crc0, disc0 = link.parser.crc_errors, link.parser.discarded_bytes
    lateness: list[int] = []
    rtts: list[int] = []
    start = time.perf_counter_ns() + 20_000_000
    for seq in range(frames):
        scheduled = start + seq * period_ns
        _wait_until(scheduled)
        payload = _frame(seq)
        t_send = link.send(MSP_SIMULATOR, payload)
        late = t_send - scheduled
        lateness.append(late)
        if late > period_ns:
            result.overruns += 1
        result.sent += 1
        want = seq % YAW_MODULO
        t_reply: int | None = None
        while (timed := link.receive(scheduled + period_ns)) is not None:
            frame = timed.frame
            if frame.cmd != MSP_SIMULATOR:
                continue
            if frame.direction is MspDirection.ERROR:
                result.error_replies += 1
                continue
            reply = decode_simulator_reply(frame.payload)
            if reply.yaw_ddeg != want:
                result.stale += 1
                continue
            t_reply = timed.t_ns
            result.reply_bytes = len(frame.payload)
            break
        if t_reply is None:
            result.missing += 1
        else:
            result.replied += 1
            rtts.append(t_reply - t_send)
        if log_rows is not None:
            log_rows.append(
                {
                    "rate_hz": str(rate_hz),
                    "seq": seq,
                    "t_sched_ns": scheduled,
                    "t_send_ns": t_send,
                    "t_reply_ns": t_reply if t_reply is not None else "",
                }
            )
    elapsed = (time.perf_counter_ns() - start) / 1e9
    result.achieved_hz = result.replied / elapsed if elapsed > 0 else 0.0
    result.send_lateness_us = summarize(lateness)
    result.rtt_us = summarize(rtts) if rtts else None
    result.crc_errors = link.parser.crc_errors - crc0
    result.discarded_bytes = link.parser.discarded_bytes - disc0
    assess(result)
    return result


def assess(result: RateResult) -> RateResult:
    """Judge one rate against the spike's working criteria.

    HOLDS: every frame answered before the next one is due, p99 send
    lateness under 20 % of the period, no overruns. Send lateness is the
    Python-side measure; the round trip is mostly the FC's serial task
    schedule, so it only has to fit inside one period. These are spike
    criteria for D-001, not the final SYS-BRG thresholds.
    """
    period_us = 1e6 / result.rate_hz
    reasons: list[str] = []
    if result.missing:
        reasons.append(f"{result.missing} of {result.sent} frames got no reply")
    if result.overruns:
        reasons.append(f"{result.overruns} sends more than a period late")
    lat = result.send_lateness_us
    if lat is not None and lat.p99 > 0.2 * period_us:
        reasons.append(f"p99 send lateness {lat.p99:.0f} us > 20 % of period")
    if result.rtt_us is None:
        reasons.append("no replies")
    elif result.rtt_us.max > period_us:
        reasons.append(f"max round trip {result.rtt_us.max:.0f} us > one period")
    result.reasons = reasons
    result.verdict = "HOLDS" if not reasons else "MISSES"
    return result


def _identify(link: MspSerialLink) -> dict[str, str]:
    variant = link.request(MSP_FC_VARIANT)
    if variant is None:
        raise RuntimeError(
            "FC did not answer MSP. Is INAV Configurator still connected, or the port wrong?"
        )
    info = {"variant": variant.payload.decode("ascii", "replace")}
    version = link.request(MSP_FC_VERSION)
    if version is not None and len(version.payload) >= 3:
        info["version"] = ".".join(str(b) for b in version.payload[:3])
    build = link.request(MSP_BUILD_INFO)
    if build is not None:
        info["build"] = build.payload.decode("ascii", "replace")
    return info


def _print_table(results: Sequence[RateResult]) -> None:
    head = (
        f"{'rate':>6} {'sent':>6} {'missing':>7} {'stale':>5} {'achieved':>9} "
        f"{'late p99':>9} {'late max':>9} {'rtt p50':>8} {'rtt p99':>8} {'rtt max':>8}  verdict"
    )
    print(head)
    for r in results:
        lat, rtt = r.send_lateness_us, r.rtt_us
        print(
            f"{r.rate_hz:>6.0f} {r.sent:>6} {r.missing:>7} {r.stale:>5} {r.achieved_hz:>9.1f} "
            f"{lat.p99 if lat else 0:>9.0f} {lat.max if lat else 0:>9.0f} "
            f"{rtt.p50 if rtt else 0:>8.0f} {rtt.p99 if rtt else 0:>8.0f} "
            f"{rtt.max if rtt else 0:>8.0f}  {r.verdict}"
        )
        for reason in r.reasons:
            print(f"{'':>8}- {reason}")
    print("Times in microseconds.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", required=True, help="FC COM port, e.g. COM11")
    parser.add_argument("--rates", type=float, nargs="+", default=[50.0, 75.0, 100.0])
    parser.add_argument("--duration", type=float, default=60.0, help="seconds per rate")
    parser.add_argument("--warmup", type=float, default=2.0, help="seconds at the first rate")
    parser.add_argument("--note", default="", help="test condition, e.g. 'FC only'")
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir: Path = args.out / f"timing-spike-{stamp}"
    results: list[RateResult] = []
    rows: list[dict[str, int | str]] = []
    try:
        link = open_serial_link(args.port)
    except Exception as exc:  # serial.SerialException, kept import-free here
        print(f"Cannot open {args.port}: {exc}", file=sys.stderr)
        print("Close INAV Configurator (it holds the port) and try again.", file=sys.stderr)
        return 2
    with link:
        fc = _identify(link)
        print(f"FC: {fc}")
        try:
            run_rate(link, args.rates[0], args.warmup)
            for rate in args.rates:
                print(f"Running {rate:.0f} Hz for {args.duration:.0f} s ...", flush=True)
                results.append(run_rate(link, rate, args.duration, rows))
        finally:
            link.send(MSP_SIMULATOR, encode_simulator_stop())
            time.sleep(0.1)
            print("Sent the HITL stop frame.")

    _print_table(results)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "frames.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["rate_hz"])
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "note": args.note,
        "port": args.port,
        "fc": fc,
        "host": {"platform": platform.platform(), "python": sys.version},
        "flags": int(FLAGS),
        "results": [asdict(r) for r in results],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Logs: {out_dir}")
    return 0 if results and all(r.verdict == "HOLDS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
