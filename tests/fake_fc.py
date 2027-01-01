"""A fake INAV FC on a fake serial port, for testing the link offline.

It answers MSP_FC_VARIANT with "INAV" and MSP_SIMULATOR with a reply whose
attitude echoes the request's, as INAV does without HITL_USE_IMU. It also
answers MSP_BOXIDS, MSP2_INAV_STATUS, MSP_NAV_STATUS and MSP_SENSOR_STATUS from
settable fields, and keeps a waypoint mission the way INAV 10 does
(MSP_SET_WP, MSP_WP, MSP_WP_GETINFO; ``navigation.c`` ``setWaypoint``).
"""

from __future__ import annotations

import struct

from bridge.fc_status import (
    MSP2_INAV_AIR_SPEED,
    MSP2_INAV_ANALOG,
    MSP2_INAV_STATUS,
    MSP_ALTITUDE,
    MSP_BOXIDS,
    MSP_NAV_STATUS,
    MSP_SENSOR_STATUS,
)
from bridge.msp import MspDirection, MspV2Parser, encode_frame
from bridge.msp_simulator import MSP_SIMULATOR, SimulatorInput, decode_simulator_request

MSP_WP_GETINFO, MSP_WP, MSP_SET_WP = 20, 118, 209
MSP2_INAV_FW_APPROACH = 0x204A
APPROACH_GE99 = bytes.fromhex("8813000000000000002800000000")  # fwapproach 0 5000 0 0 40 0 0


class FakeFc:
    def __init__(
        self,
        drop_every: int = 0,
        osd: bytes = b"",
        commands: tuple[int, int, int, int] = (0, 0, 0, -500),
        armed: bool = False,
        silent_after: int = 0,
    ) -> None:
        self._parser = MspV2Parser()
        self._out = bytearray()
        self._drop_every = drop_every
        self.approaches = [APPROACH_GE99] + [bytes(14)] * 16
        self._mm_idx = 0  # fc_msp.c: missions since boot or since a waypoint 0
        self._osd = osd
        self._commands = commands
        self._info = 0x80 | (0x40 if armed else 0)
        self._silent_after = silent_after
        self.sim_frames = 0
        self.stopped = False
        self.closed = False
        self.box_ids = bytes([0, 1, 10, 3])  # ARM, ANGLE, NAV RTH, NAV ALTHOLD
        self.mode_mask = 0b0010  # bit i = box_ids[i] active
        self.arming_flags = 1 << 4  # HITL
        self.nav = bytes(9)
        self.status_requests = 0
        self.sensor_requests = 0
        self.analog_requests = 0
        self.air_speed_cms = 3150
        self.analog = bytes([(1 << 2) | (3 << 4)]) + (1050).to_bytes(2, "little") + bytes(23)
        self.sensors = bytes([1, 1, 1, 0, 1, 1, 0, 1, 0])  # healthy, gyro ... pitot OK
        self.last_request: SimulatorInput | None = None
        self.waypoints: list[bytes] = []  # 21-byte MSP_WP records, from number 1
        self.mission_valid = False
        self.wp_mode = False  # INAV refuses uploads in NAV WP
        self.corrupt_readback = False

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def write(self, data: bytes, /) -> int:
        for frame in self._parser.feed(data):
            if frame.cmd == 2:
                self._reply(2, b"INAV")
            elif frame.cmd == MSP_SIMULATOR:
                self._simulator(frame.payload)
            elif frame.cmd == MSP_BOXIDS:
                self._reply(MSP_BOXIDS, self.box_ids)
            elif frame.cmd == MSP2_INAV_STATUS:
                self.status_requests += 1
                head = struct.pack("<HHHHBI", 1000, 0, 0x4F, 12, 0, self.arming_flags)
                self._reply(MSP2_INAV_STATUS, head + self.mode_mask.to_bytes(12, "little") + b"\0")
            elif frame.cmd == MSP_NAV_STATUS:
                self.status_requests += 1
                self._reply(MSP_NAV_STATUS, self.nav)
            elif frame.cmd == MSP_SENSOR_STATUS:
                self.sensor_requests += 1
                self._reply(MSP_SENSOR_STATUS, self.sensors)
            elif frame.cmd == MSP2_INAV_AIR_SPEED:
                self._reply(MSP2_INAV_AIR_SPEED, self.air_speed_cms.to_bytes(4, "little"))
            elif frame.cmd == MSP_ALTITUDE:
                self._reply(MSP_ALTITUDE, struct.pack("<ihi", -250, 0, 9310))
            elif frame.cmd == MSP2_INAV_ANALOG:
                self.analog_requests += 1
                self._reply(MSP2_INAV_ANALOG, self.analog)
            elif frame.cmd == MSP_SET_WP:
                self._set_wp(frame.payload)
                if frame.payload[0] == 0:
                    self._mm_idx = 0
                elif frame.payload[20] == 0xA5:
                    self._mm_idx += 1
                if 8 + self._mm_idx < 17:
                    self.approaches[8 + self._mm_idx] = bytes(14)
                else:  # resetFwAutolandApproach: out of range clears them all
                    self.approaches = [bytes(14)] * 17
                self._reply(MSP_SET_WP, b"")
            elif frame.cmd == MSP2_INAV_FW_APPROACH:
                i = frame.payload[0]
                self._reply(MSP2_INAV_FW_APPROACH, bytes([i]) + self.approaches[i])
            elif frame.cmd == MSP_WP_GETINFO:
                self._reply(
                    MSP_WP_GETINFO, bytes([0, 15, int(self.mission_valid), len(self.waypoints)])
                )
            elif frame.cmd == MSP_WP:
                n = frame.payload[0]
                rec = (
                    self.waypoints[n - 1]
                    if 1 <= n <= len(self.waypoints)
                    else bytes([n]) + bytes(20)
                )
                if self.corrupt_readback and n == 2:
                    rec = rec[:9] + bytes([rec[9] ^ 1]) + rec[10:]  # 1e-7 deg of longitude
                self._reply(MSP_WP, rec)
        return len(data)

    def read(self, size: int = 1, /) -> bytes:
        chunk = bytes(self._out[:size])
        del self._out[:size]
        return chunk

    def close(self) -> None:
        self.closed = True

    def _simulator(self, payload: bytes) -> None:
        if payload[1:3] == b"\x00\x00":
            self.stopped = True
            self._reply(MSP_SIMULATOR, struct.pack("<hhhhBihhh", 0, 0, 0, -500, 0x80, 0, 0, 0, 0))
            return
        self.sim_frames += 1
        if self._drop_every and self.sim_frames % self._drop_every == 0:
            return
        if self._silent_after and self.sim_frames > self._silent_after:
            return
        req = decode_simulator_request(payload)
        self.last_request = req
        reply = struct.pack(
            "<hhhhBihhh",
            *self._commands,
            self._info,
            0,
            req.roll_ddeg,
            req.pitch_ddeg,
            req.yaw_ddeg,
        )
        self._reply(MSP_SIMULATOR, reply + self._osd)

    def _set_wp(self, payload: bytes) -> None:
        """INAV 10 ``setWaypoint``: 1 starts a new mission, then only the next one."""
        n, flag = payload[0], payload[20]
        if self.wp_mode or not 1 <= n <= 15:
            return
        if n == 1:
            self.waypoints, self.mission_valid = [], False
        if n == len(self.waypoints) + 1:
            self.waypoints.append(bytes(payload[:21]))
            self.mission_valid = flag == 0xA5

    def _reply(self, cmd: int, payload: bytes) -> None:
        self._out += encode_frame(MspDirection.REPLY, cmd, payload)
