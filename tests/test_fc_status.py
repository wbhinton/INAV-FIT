import struct

import pytest

from bridge.fc_status import decode_box_ids, decode_inav_status, decode_nav_status


def status_payload(arming: int, mask: int, mask_bytes: int = 12) -> bytes:
    head = struct.pack("<HHHHBI", 1000, 0, 0x4F, 12, 0x10, arming)
    return head + mask.to_bytes(mask_bytes, "little") + bytes([0])


def test_status_names_modes_by_active_box_position() -> None:
    # Active-box list ARM, ANGLE, NAV ALTHOLD, NAV RTH; all set (nav brings ANGLE).
    st = decode_inav_status(status_payload((1 << 2) | (1 << 4), 0b1111), (0, 1, 3, 10))
    assert st.active_boxes == {0, 1, 3, 10}
    assert st.modes() == "ANGLE+NAV ALTHOLD+NAV RTH"  # ARM left out
    assert st.armed and st.hitl
    assert st.cycle_time_us == 1000 and st.cpu_load_pct == 12


def test_status_bit_past_32_reaches_later_bytes() -> None:
    ids = tuple(range(40))
    st = decode_inav_status(status_payload(0, 1 << 36), ids)
    assert st.active_boxes == {36}
    assert st.modes() == "ACRO+NAV LAUNCH"


def test_status_without_box_ids_keeps_raw_mask() -> None:
    st = decode_inav_status(status_payload(0, 0b110), ())
    assert st.mode_mask == 0b110
    assert st.modes() == "-"
    assert not st.armed


def test_status_too_short_is_rejected() -> None:
    with pytest.raises(ValueError):
        decode_inav_status(bytes(10))


def test_nav_status_fields_and_text() -> None:
    nav = decode_nav_status(struct.pack("<BBBBBHH", 2, 15, 0, 0, 8, 1234, 27000))
    assert (nav.mode, nav.state, nav.error) == (2, 15, 8)
    assert nav.desired_heading_cdeg == 27000
    assert nav.describe() == "RTH/RTH_CLIMB err WAIT_FOR_RTH_ALT"
    assert decode_nav_status(bytes(9)).describe() == "NONE/NONE"


def test_nav_status_too_short_is_rejected() -> None:
    with pytest.raises(ValueError):
        decode_nav_status(bytes(8))


def test_box_ids_are_one_byte_each() -> None:
    assert decode_box_ids(bytes([0, 51, 61, 1])) == (0, 51, 61, 1)


def test_no_stabilised_mode_reads_as_acro() -> None:
    st = decode_inav_status(status_payload(1 << 2, 0b0001), (0, 1, 3, 10))  # ARM only
    assert st.modes() == "ACRO"
