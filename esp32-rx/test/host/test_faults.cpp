// Fault engine: seeded, repeatable decisions per RC frame slot.
#include <string>

#include "check.h"
#include "faults.h"

using rxcore::FaultEngine;
using rxcore::FrameAction;
using rxcore::XorShift32;

namespace {

std::string pattern(FaultEngine& f, int slots, uint64_t start_us = 0, uint64_t step_us = 1000) {
  std::string out;
  for (int i = 0; i < slots; ++i) {
    out += static_cast<char>(f.decide(start_us + static_cast<uint64_t>(i) * step_us));
  }
  return out;
}

int count(const std::string& s, char c) {
  int n = 0;
  for (char x : s) n += x == c ? 1 : 0;
  return n;
}

}  // namespace

TEST(xorshift32_known_sequence) {
  XorShift32 rng(1);
  CHECK_EQ(rng.next(), 270369u);  // worked by hand: 1 -> 8193 -> 8193 -> 270369
  XorShift32 zero(0);
  CHECK(zero.next() != 0u);  // seed 0 is replaced, so the generator never sticks
}

TEST(no_faults_sends_everything) {
  FaultEngine f;
  CHECK_EQ(pattern(f, 100), std::string(100, 'S'));
}

TEST(drop_extremes) {
  FaultEngine f;
  f.setDrop(1000, 7);
  CHECK_EQ(pattern(f, 50), std::string(50, 'D'));
  f.setDrop(0, 7);
  CHECK_EQ(pattern(f, 50), std::string(50, 'S'));
}

TEST(drop_rate_is_close_to_setting) {
  FaultEngine f;
  f.setDrop(300, 12345);
  const std::string p = pattern(f, 20000);
  const int dropped = count(p, 'D');
  CHECK(dropped > 5700 && dropped < 6300);  // 30 % +/- 1.5 %
}

TEST(same_seed_same_pattern_different_seed_differs) {
  FaultEngine a;
  FaultEngine b;
  FaultEngine c;
  a.setDrop(500, 42);
  b.setDrop(500, 42);
  c.setDrop(500, 43);
  const std::string pa = pattern(a, 500);
  CHECK_EQ(pa, pattern(b, 500));
  CHECK(pa != pattern(c, 500));
}

TEST(corrupt_marks_frames) {
  FaultEngine f;
  f.setCorrupt(1000, 3);
  CHECK_EQ(pattern(f, 20), std::string(20, 'C'));
}

TEST(drop_wins_over_corrupt) {
  FaultEngine f;
  f.setDrop(1000, 1);
  f.setCorrupt(1000, 2);
  CHECK_EQ(pattern(f, 20), std::string(20, 'D'));
}

TEST(corrupt_pattern_independent_of_drop) {
  // Each generator is drawn once per slot, so adding DROP does not reshuffle CORRUPT.
  FaultEngine a;
  FaultEngine b;
  a.setCorrupt(400, 9);
  b.setCorrupt(400, 9);
  b.setDrop(200, 5);
  const std::string pa = pattern(a, 1000);
  const std::string pb = pattern(b, 1000);
  int mismatched = 0;
  for (size_t i = 0; i < pa.size(); ++i) {
    if (pb[i] != 'D' && pb[i] != pa[i]) ++mismatched;
  }
  CHECK_EQ(mismatched, 0);
}

TEST(burst_alternates_with_certain_transitions) {
  FaultEngine f;
  f.setBurst(1000, 1000, 1);
  CHECK_EQ(pattern(f, 6), std::string("DSDSDS"));
}

TEST(burst_mean_length_matches_exit_probability) {
  FaultEngine f;
  f.setBurst(20, 250, 77);  // mean burst 1000/250 = 4 frames
  const std::string p = pattern(f, 50000);
  int bursts = 0;
  for (size_t i = 0; i < p.size(); ++i) {
    if (p[i] == 'D' && (i == 0 || p[i - 1] != 'D')) ++bursts;
  }
  const double mean = static_cast<double>(count(p, 'D')) / bursts;
  CHECK(mean > 3.6 && mean < 4.4);
}

TEST(timed_outage_runs_then_ends_once) {
  FaultEngine f;
  f.startOutage(1'000'000, 200);  // 200 ms from t = 1 s
  CHECK(f.outageActive(1'000'000));
  CHECK(f.decide(1'199'999) == FrameAction::Outage);
  CHECK(!f.outageEnded(1'199'999));
  CHECK(!f.outageActive(1'200'000));
  CHECK(f.outageEnded(1'200'000));
  CHECK(!f.outageEnded(1'300'000));
  CHECK(f.decide(1'200'000) == FrameAction::Send);
}

TEST(open_outage_lasts_until_clear) {
  FaultEngine f;
  f.startOutage(0, 0);
  CHECK(f.decide(3'600'000'000ull) == FrameAction::Outage);
  CHECK(!f.outageEnded(3'600'000'000ull));
  f.clear();
  CHECK(f.decide(3'600'000'001ull) == FrameAction::Send);
}

TEST(clear_removes_every_fault) {
  FaultEngine f;
  f.setDrop(1000, 1);
  f.setCorrupt(1000, 1);
  f.setBurst(1000, 0, 1);
  f.startOutage(0, 0);
  f.clear();
  CHECK_EQ(pattern(f, 20, 10), std::string(20, 'S'));
}
