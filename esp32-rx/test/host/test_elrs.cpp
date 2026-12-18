// The ExpressLRS link and receiver model, against ELRS 4.1.0 behaviour.
#include <cstring>
#include <functional>
#include <string>
#include <vector>

#include "check.h"
#include "crsf.h"
#include "elrs.h"
#include "emulator.h"

using rxcore::ElrsLink;
using rxcore::RxState;
using rxcore::SwitchMode;
using rxcore::TlmRatio;
namespace conv = rxcore::elrsconv;

namespace {

crsf::RawChannels handsetUs(std::initializer_list<std::pair<int, uint16_t>> set = {}) {
  crsf::Channels us{};
  us.fill(1000);
  us[0] = us[1] = us[3] = 1500;
  for (const auto& kv : set) us[static_cast<size_t>(kv.first - 1)] = kv.second;
  crsf::RawChannels raw{};
  for (size_t i = 0; i < crsf::kNumChannels; ++i) raw[i] = crsf::usToRaw(us[i]);
  return raw;
}

struct Run {
  std::vector<uint64_t> frames;  // times of RC frames to the FC
  std::vector<crsf::RawChannels> values;
  std::vector<uint64_t> linkStats;
  std::vector<uint8_t> linkStatsLq;
  std::vector<std::pair<uint64_t, RxState>> states;
};

// Drives the link slot by slot from `t` for `ms`, polling as the firmware does.
void drive(ElrsLink& link, uint64_t& t, uint64_t ms, const crsf::RawChannels& handset, bool txOn,
           Run& run, const std::function<bool(uint64_t)>& lost = nullptr) {
  const uint64_t end = t + ms * 1000;
  RxState last = link.state();
  while (t < end) {
    link.poll(t);
    const auto r = link.slot(t, handset, txOn, lost ? lost(t) : false);
    if (r.frameOut) {
      run.frames.push_back(t);
      run.values.push_back(r.raw);
    }
    crsf::LinkStats s;
    if (link.linkStatsDue(t, s)) {
      run.linkStats.push_back(t);
      run.linkStatsLq.push_back(s.uplinkLq);
    }
    if (link.state() != last) {
      last = link.state();
      run.states.emplace_back(t, last);
    }
    t += link.rate().intervalUs;
  }
}

uint64_t maxGap(const std::vector<uint64_t>& times) {
  uint64_t gap = 0;
  for (size_t i = 1; i < times.size(); ++i) gap = std::max(gap, times[i] - times[i - 1]);
  return gap;
}

// A link brought up and run for a second, so it is connected with full channels.
ElrsLink connected(const char* rate, uint64_t& t, const crsf::RawChannels& h, Run& run) {
  ElrsLink link;
  link.setRate(rate);
  drive(link, t, 1000, h, true, run);
  return link;
}

}  // namespace

TEST(elrs_conversions_match_hand_worked_values) {
  // Sticks: 10 bits on air, standard points come back exactly.
  CHECK_EQ(conv::crsfToUint10(992), 512);
  CHECK_EQ(conv::uint10ToCrsf(512), 992);
  CHECK_EQ(conv::uint10ToCrsf(conv::crsfToUint10(172)), 172);
  CHECK_EQ(conv::uint10ToCrsf(conv::crsfToUint10(1811)), 1811);
  // Hybrid 3-bit switch: 1000 us -> 0 -> 191; 2000 us -> 5 -> 1792; centre -> 7 -> 992;
  // 1300 us (raw 671) -> position 1 -> 631, which INAV reads as 1275 us.
  CHECK_EQ(conv::crsfToSwitch3b(191), 0);
  CHECK_EQ(conv::crsfToSwitch3b(1792), 5);
  CHECK_EQ(conv::crsfToSwitch3b(992), 7);
  CHECK_EQ(crsf::usToRaw(1300), 671);
  CHECK_EQ(conv::crsfToSwitch3b(671), 1);
  CHECK_EQ(conv::switch3bToCrsf(1), 631);
  CHECK_EQ(crsf::rawToUs(631), 1275);
  // Arm bit: strictly above 992 (1500 us).
  CHECK_EQ(conv::crsfToBit(992), 0);
  CHECK_EQ(conv::crsfToBit(crsf::usToRaw(1501)), 1);
  // AUX8 16 positions: 1700 us (raw 1312) -> 11 -> 1365.
  CHECK_EQ(crsf::usToRaw(1700), 1312);
  CHECK_EQ(conv::crsfToN(1312, 16), 11);
  CHECK_EQ(conv::nToCrsf(11, 15), 1365);
  // Wide 64 positions: full scale maps to 1000/2000 us.
  CHECK_EQ(conv::nToCrsf(conv::crsfToN(1792, 64), 63), 1792);
  CHECK_EQ(conv::nToCrsf(conv::crsfToN(191, 64), 63), 191);
}

TEST(elrs_rate_names_are_unique_and_known) {
  for (size_t i = 0; i < rxcore::airRateCount(); ++i) {
    for (size_t j = i + 1; j < rxcore::airRateCount(); ++j) {
      CHECK(std::strcmp(rxcore::airRateAt(i).name, rxcore::airRateAt(j).name) != 0);
    }
  }
  CHECK(rxcore::findAirRate("250") != nullptr);
  CHECK_EQ(rxcore::findAirRate("250")->enumRate, 27);
  CHECK(rxcore::findAirRate("333F")->fullRes);
  CHECK(rxcore::findAirRate("nope") == nullptr);
}

TEST(elrs_link_comes_up_sync_tentative_connected_then_frames) {
  ElrsLink link;
  link.setRate("150");
  uint64_t t = 0;
  Run run;
  drive(link, t, 1000, handsetUs(), true, run);
  CHECK(run.states.size() >= 2);
  CHECK(run.states[0].second == RxState::Tentative);
  CHECK(run.states[1].second == RxState::Connected);
  // The first frame waits for a full Hybrid round robin (CH6-12) after connecting.
  CHECK(!run.frames.empty());
  CHECK(run.frames.front() > run.states[1].first);
  CHECK(run.frames.front() < 150000);  // well under 150 ms at 150 Hz
}

TEST(elrs_frames_only_on_rc_packets_telemetry_leaves_gaps) {
  uint64_t t = 0;
  Run warm;
  ElrsLink link = connected("150", t, handsetUs(), warm);
  Run run;
  drive(link, t, 2000, handsetUs(), true, run);
  // 300 slots at 150 Hz; 1:32 telemetry takes ~9; a SYNC at most one more.
  CHECK(run.frames.size() >= 289 && run.frames.size() <= 292);
  CHECK_EQ(maxGap(run.frames), 2u * 6666u);  // a telemetry slot leaves a one-slot hole
}

TEST(elrs_tlm_ratio_1_2_halves_the_frame_rate) {
  ElrsLink link;
  link.setRate("50");
  link.setTlm(TlmRatio::Fixed, 2);
  uint64_t t = 0;
  Run warm;
  drive(link, t, 1000, handsetUs(), true, warm);
  Run run;
  drive(link, t, 2000, handsetUs(), true, run);
  CHECK(run.frames.size() >= 49 && run.frames.size() <= 50);  // 25 Hz
  CHECK_EQ(maxGap(run.frames), 40000u);
}

TEST(elrs_race_tlm_turns_telemetry_off_when_armed) {
  ElrsLink link;
  link.setRate("150");
  link.setTlm(TlmRatio::Race);
  CHECK_EQ(link.tlmDenom(false), 32);
  CHECK_EQ(link.tlmDenom(true), 1);
}

TEST(elrs_hybrid_output_values) {
  const auto h = handsetUs({{5, 2000}, {6, 2000}, {7, 1300}, {8, 1500}, {12, 1700}, {13, 2000}});
  uint64_t t = 0;
  Run run;
  connected("250", t, h, run);
  CHECK(!run.values.empty());
  const auto& ch = run.values.back();
  CHECK_EQ(ch[0], 992);    // stick centre
  CHECK_EQ(ch[4], 1792);   // CH5 arm bit: 2000 us
  CHECK_EQ(ch[5], 1792);   // CH6 6-position: top
  CHECK_EQ(ch[6], 631);    // CH7 1300 us -> 1275 us at the FC
  CHECK_EQ(ch[7], 992);    // CH8 centre code
  CHECK_EQ(ch[8], 191);    // CH9 1000 us
  CHECK_EQ(ch[11], 1365);  // CH12 16-position
  CHECK_EQ(ch[12], 0xFFFF);  // CH13 is never sent: "unset" ...
  CHECK_EQ(ch[12] & 0x7FF, 2047);  // ... packs as 2047 in the frame (INAV: 2159 us)
  CHECK_EQ(ch[13], 1792);  // CH14 copy of the arm bit
  CHECK_EQ(ch[14], 1811);  // CH15 LQ 100 %
  // CH16 RSSI: -50 dBm default is the top of the scale.
  CHECK_EQ(ch[15], 1811);
}

TEST(elrs_wide_output_values) {
  const auto h = handsetUs({{6, 2000}, {9, 1500}, {12, 1000}});
  ElrsLink link;
  link.setRate("250");
  CHECK(link.setSwitchMode(SwitchMode::Wide));
  uint64_t t = 0;
  Run run;
  drive(link, t, 1000, h, true, run);
  CHECK(!run.values.empty());
  const auto& ch = run.values.back();
  CHECK_EQ(ch[5], 1792);
  CHECK_EQ(ch[8], conv::nToCrsf(conv::crsfToN(992, 64), 63));  // 64 positions, not 6
  CHECK_EQ(ch[11], 191);
}

TEST(elrs_full_res_8ch_sends_ch1_8_and_arm_copy) {
  const auto h = handsetUs({{5, 2000}, {8, 1234}, {9, 2000}});
  uint64_t t = 0;
  Run run;
  ElrsLink link = connected("100F", t, h, run);
  CHECK(link.switchMode() == SwitchMode::Ch16);  // Hybrid maps to 16ch on a Full rate
  CHECK(link.setSwitchMode(SwitchMode::Ch8));
  Run run8;
  drive(link, t, 500, h, true, run8);
  CHECK(!run8.values.empty());
  const auto& ch = run8.values.back();
  CHECK_EQ(ch[7], static_cast<uint16_t>(h[7] & ~1u));  // 10 bits: the LSB is lost
  CHECK_EQ(ch[8] & 0x7FF, 2047);                      // CH9 not sent in 8ch: unset
  CHECK_EQ(ch[13], 1792);                             // arm copy
}

TEST(elrs_full_res_16ch_sends_everything_no_lq_overwrite) {
  const auto h = handsetUs({{15, 1200}, {16, 1800}});
  uint64_t t = 0;
  Run run;
  ElrsLink link = connected("333F", t, h, run);
  CHECK(link.switchMode() == SwitchMode::Ch16);
  CHECK(!run.values.empty());
  const auto& ch = run.values.back();
  CHECK_EQ(ch[14], static_cast<uint16_t>(h[14] & ~1u));
  CHECK_EQ(ch[15], static_cast<uint16_t>(h[15] & ~1u));
}

TEST(elrs_out_of_range_values_need_full_resolution) {
  // TC-112: 2159 us on a stick and a switch, outside INAV's rx_max_usec (2115).
  const auto h = handsetUs({{3, 2159}, {7, 2159}});
  uint64_t t = 0;
  Run low;
  connected("150", t, h, low);
  CHECK(!low.values.empty());
  CHECK_EQ(low.values.back()[2], 1811);  // 2012 us: valid, the fault is gone
  CHECK_EQ(low.values.back()[6], 1792);  // 2000 us: the switch is simply on
  t = 0;
  Run full;
  connected("100F", t, h, full);
  CHECK(!full.values.empty());
  CHECK_EQ(full.values.back()[2], static_cast<uint16_t>(h[2] & ~1u));
  CHECK_EQ(full.values.back()[6], static_cast<uint16_t>(h[6] & ~1u));
}

TEST(elrs_switch_mode_must_suit_the_rate) {
  ElrsLink link;
  link.setRate("250");
  CHECK(!link.setSwitchMode(SwitchMode::Ch8));
  CHECK(link.setSwitchMode(SwitchMode::Wide));
  link.setRate("333F");
  CHECK(link.switchMode() == SwitchMode::Ch8);  // Wide maps to 8ch
  CHECK(!link.setSwitchMode(SwitchMode::Hybrid));
  CHECK(link.setSwitchMode(SwitchMode::Ch12));
  link.setRate("150");
  CHECK(link.switchMode() == SwitchMode::Hybrid);
}

TEST(elrs_short_outage_stays_connected_and_resumes_at_once) {
  uint64_t t = 0;
  Run warm;
  ElrsLink link = connected("150", t, handsetUs(), warm);
  const uint64_t start = t;
  const uint64_t stop = start + 1000000;  // 1 s outage, under the 3.5 s disconnect timeout
  Run run;
  drive(link, t, 2000, handsetUs(), true, run, [stop](uint64_t now) { return now < stop; });
  CHECK(run.states.empty());  // never left CONNECTED
  // No RC frames during the outage, the first one on the first packet after it.
  for (uint64_t f : run.frames) CHECK(f >= stop);
  CHECK(!run.frames.empty() && run.frames.front() - stop < 2 * 6666);
  // Link statistics keep coming during the outage, with LQ falling.
  int during = 0;
  uint8_t lowest = 100;
  for (size_t i = 0; i < run.linkStats.size(); ++i) {
    if (run.linkStats[i] < stop) {
      ++during;
      lowest = std::min(lowest, run.linkStatsLq[i]);
    }
  }
  CHECK(during >= 9);
  CHECK(lowest < 50);
}

TEST(elrs_long_outage_disconnects_then_resyncs) {
  uint64_t t = 0;
  Run warm;
  ElrsLink link = connected("150", t, handsetUs(), warm);
  const uint64_t stop = t + 5000000;  // 5 s, past the 3.5 s disconnect timeout
  Run run;
  drive(link, t, 6000, handsetUs(), true, run, [stop](uint64_t now) { return now < stop; });
  CHECK(run.states.size() >= 3);
  CHECK(run.states[0].second == RxState::Disconnected);
  // DisconnectTimeoutMs for 150 Hz counts from the last packet, up to one slot
  // before the outage began.
  const uint64_t lostAt = run.states[0].first - (stop - 5000000);
  CHECK(lostAt > 3500000 - 6666 && lostAt < 3500000 + 2 * 6666);
  // No link statistics while disconnected.
  for (uint64_t s : run.linkStats) CHECK(s < run.states[0].first || s >= stop);
  // After the outage: fast SYNC (the transmitter lost telemetry), then frames.
  CHECK(run.states[1].second == RxState::Tentative);
  CHECK(run.states[2].second == RxState::Connected);
  CHECK(!run.frames.empty());
  const uint64_t firstAfter = run.frames.back() >= stop ? run.frames.front() : 0;
  CHECK(firstAfter >= stop && firstAfter - stop < 200000);
}

TEST(elrs_tlm_off_reconnect_waits_for_the_slow_sync) {
  ElrsLink link;
  link.setRate("150");
  link.setTlm(TlmRatio::Off);
  uint64_t t = 0;
  Run warm;
  drive(link, t, 1000, handsetUs(), true, warm);
  const uint64_t stop = t + 4000000;
  Run run;
  drive(link, t, 12000, handsetUs(), true, run, [stop](uint64_t now) { return now < stop; });
  CHECK(!run.frames.empty());
  // With telemetry off the transmitter never notices the outage and keeps the
  // 5 s SYNC interval, so frames resume only at the next SYNC.
  CHECK(run.frames.front() - stop > 500000);
  CHECK(run.frames.front() - stop < 5200000);
}

TEST(elrs_dvda_one_frame_per_group_if_any_copy_arrives) {
  ElrsLink link;
  link.setRate("D250");
  uint64_t t = 0;
  Run warm;
  drive(link, t, 1000, handsetUs(), true, warm);
  Run clean;
  drive(link, t, 1000, handsetUs(), true, clean);
  CHECK(clean.frames.size() >= 245 && clean.frames.size() <= 250);  // 250 Hz out of 1000 Hz air
  // Lose every other air packet: each group of 4 still gets copies through.
  Run lossy;
  bool flip = false;
  drive(link, t, 1000, handsetUs(), true, lossy, [&flip](uint64_t) { return flip = !flip; });
  CHECK(lossy.frames.size() >= 245);
}

TEST(elrs_link_stats_rate_rf_mode_and_lq) {
  uint64_t t = 0;
  Run warm;
  ElrsLink link = connected("250", t, handsetUs(), warm);
  Run run;
  uint32_t n = 0;
  drive(link, t, 3000, handsetUs(), true, run, [&n](uint64_t) { return (++n % 2) == 0; });
  CHECK(run.linkStats.size() >= 28 && run.linkStats.size() <= 30);  // ~10 Hz
  const uint8_t lq = run.linkStatsLq.back();
  CHECK(lq >= 45 && lq <= 55);  // half the packets lost
  crsf::LinkStats s;
  t += 200000;
  link.linkStatsDue(t, s);
  CHECK_EQ(s.rfMode, 27);  // RATE_LORA_2G4_250HZ
}

TEST(elrs_tx_off_means_silence_until_disconnect) {
  uint64_t t = 0;
  Run warm;
  ElrsLink link = connected("F1000", t, handsetUs(), warm);
  Run run;
  const uint64_t off = t;
  drive(link, t, 3000, handsetUs(), false, run);
  CHECK(run.frames.empty());
  CHECK(!run.states.empty() && run.states[0].second == RxState::Disconnected);
  // 2.5 s after the last packet, which may be a slot or two before TX off.
  CHECK(run.states[0].first - off > 2500000 - 3000 && run.states[0].first - off < 2510000);
}

TEST(emulator_defaults_to_elrs_and_reports_state_changes) {
  struct Sink : rxcore::Sink {
    std::vector<std::string> host;
    int rc = 0;
    void toFc(const uint8_t* d, size_t) override { rc += d[2] == crsf::kTypeRcChannelsPacked ? 1 : 0; }
    void toHost(const char* line) override { host.emplace_back(line); }
  } sink;
  rxcore::Emulator emu;
  uint64_t t = 0;
  emu.begin(t, sink);
  CHECK(emu.profile() == rxcore::Profile::Elrs);
  emu.onHostLine("ELRS 250", t, sink);
  CHECK(sink.host.back().rfind("OK ELRS 250 label=\"250Hz\" interval_us=4000", 0) == 0);
  emu.onHostLine("TX ON", t, sink);
  for (; t < 1000000; t += 50) {
    if (t % 100000 == 0) emu.onHostLine("HB", t, sink);
    emu.tick(t, sink);
  }
  bool tentative = false;
  bool connected = false;
  for (const auto& line : sink.host) {
    tentative = tentative || line.find(" TENTATIVE") != std::string::npos;
    connected = connected || line.find(" CONNECTED") != std::string::npos;
  }
  CHECK(tentative && connected);
  // 250 slots, less 4 telemetry slots, less start-up. Until the transmitter first
  // hears telemetry (slot 64, 256 ms) it sends SYNC every 6 ms, about every
  // other slot, and those slots carry no RC data: about 206 frames in all.
  CHECK(sink.rc > 195 && sink.rc < 215);
  emu.onHostLine("SWITCH 8CH", t, sink);
  CHECK(sink.host.back().rfind("ERR SWITCH 8CH does not suit 250", 0) == 0);
  emu.onHostLine("TLM 3", t, sink);
  CHECK(sink.host.back().rfind("ERR TLM", 0) == 0);
  emu.onHostLine("STATUS", t, sink);
  CHECK(sink.host.back().rfind("OK STATUS profile=ELRS elrs=250 switch=HYBRID tlm=1:64 rx=CONNECTED", 0) == 0);
}
