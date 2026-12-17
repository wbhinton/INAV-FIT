// RC link faults, decided once per RC frame slot (SYS-FLT-001, SYS-FLT-003).
//
// Every random fault draws from its own seeded xorshift32 generator, so the
// same seed and frame rate give the same pattern of lost frames, and the
// harness can repeat a run (the ESP32-S3 also logs every decision).
#pragma once

#include <cstdint>

namespace rxcore {

// xorshift32 (Marsaglia 2003, shifts 13, 17, 5). A seed of 0 would stick at
// 0, so it is replaced by a fixed non-zero value.
class XorShift32 {
 public:
  explicit XorShift32(uint32_t seed = 1) { reseed(seed); }
  void reseed(uint32_t seed) { state_ = seed != 0 ? seed : 0x9E3779B9u; }
  uint32_t next() {
    state_ ^= state_ << 13;
    state_ ^= state_ >> 17;
    state_ ^= state_ << 5;
    return state_;
  }
  // True with probability permille / 1000.
  bool chance(uint16_t permille) { return next() % 1000u < permille; }

 private:
  uint32_t state_ = 1;
};

// What happens to one RC frame slot.
enum class FrameAction : char {
  Send = 'S',     // sent intact
  Drop = 'D',     // not sent (random or burst loss)
  Corrupt = 'C',  // sent with a wrong CRC
  Outage = 'O',   // not sent: link outage, link statistics stop too
};

class FaultEngine {
 public:
  void clear();

  // Silence the link from now_us for duration_ms; 0 means until clear().
  void startOutage(uint64_t now_us, uint32_t duration_ms);
  // Lose each frame independently with probability permille / 1000.
  void setDrop(uint16_t permille, uint32_t seed);
  // Gilbert model: each slot, a good link turns bad with enterPermille / 1000
  // and a bad link turns good with exitPermille / 1000; every frame in a bad
  // slot is lost. Mean burst length is 1000 / exitPermille frames.
  void setBurst(uint16_t enterPermille, uint16_t exitPermille, uint32_t seed);
  // Corrupt the CRC of each frame with probability permille / 1000.
  void setCorrupt(uint16_t permille, uint32_t seed);

  // True while an outage is running at now_us.
  bool outageActive(uint64_t now_us) const;
  // True once, on the first call after a timed outage has run out.
  bool outageEnded(uint64_t now_us);

  // Decide the fate of the next RC frame slot.
  FrameAction decide(uint64_t now_us);

  uint16_t dropPermille() const { return dropPermille_; }
  uint16_t corruptPermille() const { return corruptPermille_; }
  uint16_t burstEnterPermille() const { return burstEnter_; }
  uint16_t burstExitPermille() const { return burstExit_; }
  bool burstBad() const { return burstBad_; }

 private:
  bool outage_ = false;
  uint64_t outageEndUs_ = 0;  // 0: until clear()
  uint16_t dropPermille_ = 0;
  uint16_t corruptPermille_ = 0;
  uint16_t burstEnter_ = 0;
  uint16_t burstExit_ = 0;
  bool burstBad_ = false;
  XorShift32 dropRng_;
  XorShift32 corruptRng_;
  XorShift32 burstRng_;
};

}  // namespace rxcore
