"""A fake INAV FC on a fake serial port, for testing the link offline.

It answers MSP_FC_VARIANT with "INAV" and MSP_SIMULATOR with a reply whose
attitude echoes the request's, as INAV does without HITL_USE_IMU. It also
answers MSP_BOXIDS, MSP2_INAV_STATUS and MSP_NAV_STATUS from settable fields.
"""

from __future__ import annotations

import struct

from bridge.fc_status import MSP2_INAV_STATUS, MSP_BOXIDS, MSP_NAV_STATUS
from bridge.msp import MspDirection, MspV2Parser, encode_frame
from bridge.msp_simulator import MSP_SIMULATOR, decode_simulator_request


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

    def _reply(self, cmd: int, payload: bytes) -> None:
        self._out += encode_frame(MspDirection.REPLY, cmd, payload)
