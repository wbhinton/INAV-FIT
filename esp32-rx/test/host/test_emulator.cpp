// The emulator end to end with a fake clock: schedule, commands, faults,
// watchdog and telemetry relay.
#include <string>
#include <vector>

#include "check.h"
#include "crsf.h"
#include "emulator.h"

namespace {

struct FakeSink : rxcore::Sink {
  std::vector<std::vector<uint8_t>> fc;  // one entry per write
  std::vector<std::string> host;

  void toFc(const uint8_t* data, size_t len) override { fc.emplace_back(data, data + len); }
  void toHost(const char* line) override { host.emplace_back(line); }

  int framesOfType(uint8_t type) const {
    int n = 0;
    for (const auto& f : fc) n += f.size() > 2 && f[2] == type ? 1 : 0;
    return n;
  }
  std::string last() const { return host.empty() ? "" : host.back(); }
  bool saw(const std::string& prefix) const {
    for (const auto& line : host) {
      if (line.rfind(prefix, 0) == 0) return true;
    }
    return false;
  }
  void reset() {
    fc.clear();
    host.clear();
  }
};

struct Rig {
  rxcore::Emulator emu;
  FakeSink sink;
  uint64_t now = 1'000'000;

  explicit Rig(bool ideal = true) {
    emu.begin(now, sink, "poweron");
    if (ideal) cmd("PROFILE IDEAL");
  }
  std::string cmd(const char* line) {
    emu.onHostLine(line, now, sink);
    return sink.last();
  }
  // Advance the clock in 100 us steps, ticking each step; heartbeat every `hb_ms` (0: none).
  void run(uint64_t ms, uint64_t hb_ms = 100) {
    const uint64_t end = now + ms * 1000;
    uint64_t nextHb = now + hb_ms * 1000;
    while (now < end) {
      now += 100;
      if (hb_ms > 0 && now >= nextHb) {
        emu.onHostLine("HB", now, sink);
        nextHb += hb_ms * 1000;
      }
      emu.tick(now, sink);
    }
  }
  int rcFrames() const { return sink.framesOfType(crsf::kTypeRcChannelsPacked); }
  int linkStatsFrames() const { return sink.framesOfType(crsf::kTypeLinkStatistics); }
};

}  // namespace

TEST(boot_says_hello_and_stays_silent) {
  Rig r;
  CHECK(r.sink.saw("HELLO esp32-rx 0.3.1 proto=2 reset=poweron"));
  r.run(1000);
  CHECK(r.sink.fc.empty());  // nothing reaches the FC until TX ON (RX-A4)
  CHECK(!r.emu.transmitting());
}

TEST(default_channels_are_safe) {
  Rig r;
  const auto& ch = r.emu.channels();
  CHECK_EQ(ch[0], 1500);
  CHECK_EQ(ch[1], 1500);
  CHECK_EQ(ch[2], 1000);  // throttle low
  CHECK_EQ(ch[3], 1500);
  for (size_t i = 4; i < 16; ++i) CHECK_EQ(ch[i], 1000);  // ARM and every mode off
}

TEST(ping_reports_version_and_time) {
  Rig r;
  CHECK_EQ(r.cmd("PING"), std::string("OK PING esp32-rx 0.3.1 proto=2 t=1000000 reset=poweron"));
}

TEST(tx_on_sends_at_150_hz_by_default) {
  Rig r;
  CHECK(r.cmd("TX ON").rfind("OK TX ON", 0) == 0);
  r.run(1000);
  // First frame at once, then one every 6666 us: 151 frames in the first second (+/- 1).
  CHECK(r.rcFrames() >= 150 && r.rcFrames() <= 151);
  CHECK(r.linkStatsFrames() >= 10 && r.linkStatsFrames() <= 11);
  CHECK_EQ(r.sink.fc.front().size(), crsf::kRcFrameSize);
}

TEST(rate_command_changes_frame_rate) {
  Rig r;
  r.cmd("RATE 50");
  r.cmd("TX ON");
  r.run(1000);
  CHECK(r.rcFrames() >= 50 && r.rcFrames() <= 51);
  CHECK(r.cmd("RATE 0").rfind("ERR RATE", 0) == 0);
  CHECK(r.cmd("RATE 1001").rfind("ERR RATE", 0) == 0);
}

TEST(channels_set_by_ch_and_set_reach_the_frame) {
  Rig r;
  CHECK_EQ(r.cmd("CH 1100 1200 1300 1400 1800"), std::string("OK CH 5"));
  CHECK_EQ(r.cmd("SET 12 2000"), std::string("OK SET 12 2000"));
  r.cmd("TX ON");
  r.run(10);
  const auto& f = r.sink.fc.front();
  const auto raw = crsf::unpackChannels(f.data() + 3);
  CHECK_EQ(crsf::rawToUs(raw[0]), 1100);
  CHECK_EQ(crsf::rawToUs(raw[4]), 1800);
  CHECK_EQ(crsf::rawToUs(raw[5]), 1000);  // unchanged
  CHECK_EQ(crsf::rawToUs(raw[11]), 2000);
}

TEST(bad_channel_commands_change_nothing) {
  Rig r;
  CHECK(r.cmd("CH 1500 880").rfind("ERR CH", 0) == 0);
  CHECK(r.cmd("CH 1500 abc").rfind("ERR CH", 0) == 0);
  CHECK(r.cmd("SET 17 1500").rfind("ERR SET", 0) == 0);
  CHECK(r.cmd("SET 1 2160").rfind("ERR SET", 0) == 0);
  CHECK_EQ(r.emu.channels()[0], 1500);  // the valid first value of the bad CH was not applied
  CHECK_EQ(r.emu.channels()[1], 1500);
}

TEST(out_of_range_but_encodable_values_are_allowed) {
  // RX-G3 needs values outside INAV's rx_min_usec..rx_max_usec (885..2115 by default).
  Rig r;
  CHECK_EQ(r.cmd("CH 881 2159"), std::string("OK CH 2"));
}

TEST(unknown_and_malformed_commands) {
  Rig r;
  CHECK(r.cmd("FLY").rfind("ERR FLY", 0) == 0);
  CHECK(r.cmd("TX MAYBE").rfind("ERR TX", 0) == 0);
  CHECK(r.cmd("TX").rfind("ERR TX", 0) == 0);
  const size_t before = r.sink.host.size();
  r.emu.onHostLine("   ", r.now, r.sink);  // blank line: ignored
  CHECK_EQ(r.sink.host.size(), before);
}

TEST(over_long_line_is_refused) {
  Rig r;
  const std::string line(rxcore::kMaxLineLength + 1, 'A');
  CHECK(r.cmd(line.c_str()).rfind("ERR LINE", 0) == 0);
}

TEST(trailing_carriage_return_is_ignored) {
  Rig r;
  CHECK(r.cmd("PING\r").rfind("OK PING", 0) == 0);
}

TEST(watchdog_stops_tx_when_host_goes_quiet) {
  Rig r;
  r.cmd("TX ON");
  r.run(400, 0);  // no heartbeat for 400 ms: still sending
  CHECK(r.emu.transmitting());
  r.run(200, 0);  // past 500 ms
  CHECK(!r.emu.transmitting());
  CHECK(r.sink.saw("W "));
  const int frames = r.rcFrames();
  r.run(500);
  CHECK_EQ(r.rcFrames(), frames);  // stays off until the harness says TX ON again
}

TEST(heartbeat_keeps_tx_on) {
  Rig r;
  r.cmd("TX ON");
  r.run(5000, 100);
  CHECK(r.emu.transmitting());
  CHECK(!r.sink.saw("W "));
}

TEST(watchdog_can_be_disabled) {
  Rig r;
  r.cmd("WDOG 0");
  r.cmd("TX ON");
  r.run(3000, 0);
  CHECK(r.emu.transmitting());
}

TEST(timed_outage_silences_everything_then_resumes) {
  Rig r;
  r.cmd("TX ON");
  r.run(100);
  r.sink.reset();
  CHECK(r.cmd("OUTAGE 300").rfind("OK OUTAGE 300", 0) == 0);
  r.run(299);
  CHECK(r.sink.fc.empty());  // no RC frames and no link statistics
  r.run(200);
  CHECK(r.sink.saw("E "));
  CHECK(r.rcFrames() > 0);
  CHECK(r.linkStatsFrames() > 0);
  CHECK(r.emu.counters().outage >= 44 && r.emu.counters().outage <= 46);  // 300 ms at 150 Hz
}

TEST(open_outage_lasts_until_clear) {
  Rig r;
  r.cmd("TX ON");
  r.cmd("OUTAGE 0");
  r.sink.reset();
  r.run(2000);
  CHECK(r.sink.fc.empty());
  r.cmd("CLEAR");
  r.run(100);
  CHECK(r.rcFrames() > 0);
}

TEST(drop_all_keeps_link_stats) {
  Rig r;
  r.cmd("DROP 1000 1");
  r.cmd("TX ON");
  r.run(1000);
  CHECK_EQ(r.rcFrames(), 0);
  CHECK(r.linkStatsFrames() >= 10);
  CHECK_EQ(r.emu.counters().dropped, r.emu.counters().slots);
}

TEST(corrupt_frames_fail_crc) {
  Rig r;
  r.cmd("CORRUPT 1000 1");
  r.cmd("TX ON");
  r.run(100);
  int bad = 0;
  for (const auto& f : r.sink.fc) {
    if (f[2] == crsf::kTypeRcChannelsPacked && crsf::crc8(f.data() + 2, 23) != f[25]) ++bad;
  }
  CHECK(bad > 0);
  CHECK_EQ(bad, r.rcFrames());
}

TEST(log_reports_each_slot_with_its_fate) {
  Rig r;
  r.cmd("LOG ON");
  r.cmd("DROP 1000 1");
  r.cmd("TX ON");
  r.run(20);
  CHECK(r.sink.saw("F "));
  bool sawDrop = false;
  for (const auto& line : r.sink.host) {
    if (line.rfind("F ", 0) == 0 && line.back() == 'D') sawDrop = true;
  }
  CHECK(sawDrop);
}

TEST(late_loop_skips_missed_slots) {
  Rig r;
  r.cmd("TX ON");
  r.emu.tick(r.now, r.sink);
  r.now += 50'000;  // the loop stalls for 50 ms: 7 slots at 150 Hz fall due
  r.emu.tick(r.now, r.sink);
  CHECK_EQ(r.emu.counters().late, 6u);  // one is sent on waking, the other 6 are skipped
  CHECK_EQ(r.rcFrames(), 2);  // one before, one after: no burst of catch-up frames
}

TEST(link_stats_values_and_rate) {
  Rig r;
  CHECK_EQ(r.cmd("LS -90 35 -3"), std::string("OK LS -90 35 -3"));
  r.cmd("LSRATE 0");
  r.cmd("TX ON");
  r.run(500);
  CHECK_EQ(r.linkStatsFrames(), 0);
  r.cmd("LSRATE 20");
  r.run(1000);
  CHECK(r.linkStatsFrames() >= 20 && r.linkStatsFrames() <= 21);
  for (const auto& f : r.sink.fc) {
    if (f[2] != crsf::kTypeLinkStatistics) continue;
    CHECK_EQ(f[3], 90);  // RSSI ant 1, positive dBm
    CHECK_EQ(f[5], 35);  // LQ
    CHECK_EQ(static_cast<int8_t>(f[6]), -3);
    break;
  }
}

TEST(raw_sends_bytes_unchanged) {
  Rig r;
  CHECK(r.cmd("RAW c8037a00ff").rfind("OK RAW 5", 0) == 0);
  CHECK_EQ(r.sink.fc.size(), 1u);
  const std::vector<uint8_t> expected = {0xC8, 0x03, 0x7A, 0x00, 0xFF};
  CHECK(r.sink.fc[0] == expected);
  CHECK(r.cmd("RAW c8f").rfind("ERR RAW", 0) == 0);
  CHECK(r.cmd("RAW zz").rfind("ERR RAW", 0) == 0);
}

TEST(telemetry_from_fc_is_relayed_as_hex) {
  Rig r;
  uint8_t frame[crsf::kLinkStatsFrameSize];  // any valid frame will do
  crsf::encodeLinkStats(crsf::LinkStats{}, frame);
  r.emu.onFcByte(0x42, r.now, r.sink);  // noise first
  for (uint8_t b : frame) r.emu.onFcByte(b, r.now, r.sink);
  const std::string line = r.sink.last();
  CHECK(line.rfind("T 1000000 C80C14", 0) == 0);
  CHECK_EQ(line.size(), std::string("T 1000000 ").size() + 2 * sizeof frame);
  CHECK_EQ(r.emu.counters().telemetry, 1u);
}

TEST(status_reports_counters) {
  Rig r;
  r.cmd("TX ON");
  r.run(100);
  const std::string s = r.cmd("STATUS");
  CHECK(s.rfind("OK STATUS profile=IDEAL ", 0) == 0);
  CHECK(s.find(" sent=") != std::string::npos);
  CHECK(s.find(" tlm_crc_err=0") != std::string::npos);
}

TEST(tx_off_stops_frames) {
  Rig r;
  r.cmd("TX ON");
  r.run(100);
  r.cmd("TX OFF");
  const int frames = r.rcFrames();
  r.run(500);
  CHECK_EQ(r.rcFrames(), frames);
}
